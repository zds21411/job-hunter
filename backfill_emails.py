"""
One-time backfill: pull all job-related emails from Aug 20, 2026 onward
and insert them into the remote DB on Strick2016Serv.

Run from local machine:
    cd /home/strickland/job-hunter && .venv/bin/python backfill_emails.py
"""

import base64
import json
import re
import sys

import requests
import winrm

# ── Config ────────────────────────────────────────────────────────────────────
# Credentials loaded from environment variables or config.yaml
import os, yaml as _yaml
_cfg_path = os.path.join(os.path.dirname(__file__), "config.yaml")
with open(_cfg_path) as _f:
    _cfg = _yaml.safe_load(_f)
_email_cfg = _cfg["email"]

TENANT_ID     = _email_cfg["tenant_id"]
CLIENT_ID     = _email_cfg["client_id"]
CLIENT_SECRET = _email_cfg["client_secret"]
EMAIL_ADDRESS = _email_cfg["address"]
SINCE         = "2026-08-20T00:00:00Z"

WINRM_HOST = os.environ.get("WINRM_HOST", "10.0.82.206")
WINRM_USER = os.environ.get("WINRM_USER", "stricklandfam\\strickland")
WINRM_PASS = os.environ.get("WINRM_PASS", "")
REMOTE_DB  = r"C:\JobHunter\job_hunter.db"
REMOTE_PY  = r"C:\Users\Strickland\AppData\Local\Programs\Python\Python314\python.exe"
REMOTE_TMP = r"C:\JobHunter\_backfill_emails.py"
REMOTE_DATA = r"C:\JobHunter\_backfill_data.json"

# ── Classification ────────────────────────────────────────────────────────────
JOB_KEYWORDS = [
    "interview", "schedule", "application", "position", "role",
    "opportunity", "candidate", "hiring", "recruiter", "offer",
    "next steps", "phone screen", "technical interview",
    "we'd like to", "move forward", "shortlisted",
    "unfortunately", "not moving forward", "other candidates",
]
RECRUITER_PATTERNS = [
    r"recruit", r"talent", r"hr@", r"hiring", r"careers",
    r"jobs@", r"noreply.*career",
]


def get_token():
    url = f"https://login.microsoftonline.com/{TENANT_ID}/oauth2/v2.0/token"
    resp = requests.post(url, data={
        "grant_type": "client_credentials",
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "scope": "https://graph.microsoft.com/.default",
    }, timeout=30)
    resp.raise_for_status()
    return resp.json()["access_token"]


def fetch_emails(token):
    headers = {"Authorization": f"Bearer {token}"}
    params = {
        "$filter": f"receivedDateTime ge {SINCE}",
        "$select": "id,subject,from,receivedDateTime,bodyPreview,isRead",
        "$top": 100,
        "$orderby": "receivedDateTime desc",
    }
    url = f"https://graph.microsoft.com/v1.0/users/{EMAIL_ADDRESS}/messages"
    all_msgs = []
    while url:
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        all_msgs.extend(data.get("value", []))
        url = data.get("@odata.nextLink")
        params = None
        print(f"  Fetched {len(all_msgs)} so far...")
    return all_msgs


def classify(msg):
    subject     = (msg.get("subject") or "").lower()
    sender      = (msg.get("from", {}).get("emailAddress", {}).get("address") or "").lower()
    sender_name = (msg.get("from", {}).get("emailAddress", {}).get("name") or "").lower()
    preview     = (msg.get("bodyPreview") or "").lower()
    combined    = f"{subject} {sender} {sender_name} {preview}"

    is_recruiter = any(re.search(p, f"{sender} {sender_name}") for p in RECRUITER_PATTERNS)
    keyword_hits = sum(1 for kw in JOB_KEYWORDS if kw in combined)

    category = "irrelevant"
    if keyword_hits >= 3 or (is_recruiter and keyword_hits >= 1):
        if any(kw in combined for kw in ["interview", "schedule", "phone screen", "technical"]):
            category = "interview"
        elif any(kw in combined for kw in ["offer", "congratulations", "pleased to"]):
            category = "offer"
        elif any(kw in combined for kw in ["unfortunately", "not moving forward", "other candidates", "regret"]):
            category = "rejection"
        elif any(kw in combined for kw in ["application", "received", "confirm"]):
            category = "confirmation"
        else:
            category = "recruiter_outreach"
    elif keyword_hits >= 1 and is_recruiter:
        category = "possible_job"

    return {
        "message_id":   msg.get("id"),
        "subject":      msg.get("subject"),
        "sender":       msg.get("from", {}).get("emailAddress", {}).get("address"),
        "received_at":  msg.get("receivedDateTime"),
        "body_preview": (msg.get("bodyPreview") or "")[:500],
        "category":     category,
    }


# ── WinRM helpers ─────────────────────────────────────────────────────────────

def winrm_ps(session, script):
    r = session.run_ps(script)
    out = r.std_out.decode("utf-8", errors="replace").strip()
    err = r.std_err.decode("utf-8", errors="replace").strip()
    if err:
        print(f"  [stderr] {err[:300]}")
    return out


def upload_file(session, local_content: bytes, remote_path: str):
    """Upload file to remote via base64-chunked PowerShell."""
    b64 = base64.b64encode(local_content).decode("ascii")
    chunk_size = 1400

    # Start fresh
    winrm_ps(session, f"Remove-Item -Force '{remote_path}' -ErrorAction SilentlyContinue")

    for i in range(0, len(b64), chunk_size):
        chunk = b64[i:i + chunk_size]
        ps = f"Add-Content -Path '{remote_path}' -Value '{chunk}' -NoNewline -Encoding ASCII"
        winrm_ps(session, ps)

    # Decode from b64 on the server
    decode_ps = f"""
$b64 = Get-Content '{remote_path}' -Raw
$bytes = [System.Convert]::FromBase64String($b64.Trim())
[System.IO.File]::WriteAllBytes('{remote_path}', $bytes)
"""
    winrm_ps(session, decode_ps)
    print(f"  Uploaded {len(local_content):,} bytes → {remote_path}")


# ── Remote insertion script ───────────────────────────────────────────────────

REMOTE_SCRIPT = r"""
import json, sqlite3, sys

data_path = r'C:\JobHunter\_backfill_data.json'
db_path   = r'C:\JobHunter\job_hunter.db'

with open(data_path, encoding='utf-8') as f:
    emails = json.load(f)

conn = sqlite3.connect(db_path)
inserted = 0
skipped  = 0
for e in emails:
    cur = conn.execute(
        "INSERT OR IGNORE INTO emails (message_id, subject, sender, received_at, body_preview, category) "
        "VALUES (?,?,?,?,?,?)",
        (e['message_id'], e['subject'], e['sender'], e['received_at'], e['body_preview'], e['category'])
    )
    if cur.rowcount:
        inserted += 1
    else:
        skipped += 1

conn.commit()
conn.close()
print(f"inserted={inserted} skipped={skipped}")
"""


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("[1/5] Getting Graph API token...")
    token = get_token()
    print("      OK")

    print(f"[2/5] Fetching emails since {SINCE}...")
    raw_msgs = fetch_emails(token)
    print(f"      Total fetched: {len(raw_msgs)}")

    print("[3/5] Classifying...")
    relevant = [c for m in raw_msgs if (c := classify(m))["category"] != "irrelevant"]
    print(f"      Job-related: {len(relevant)} / {len(raw_msgs)}")

    if not relevant:
        print("No relevant emails found. Nothing to do.")
        return

    print("\n  Emails to insert:")
    for e in relevant:
        print(f"  [{e['category']:20s}] {(e['received_at'] or '')[:10]}  "
              f"{(e['subject'] or '')[:55]}  <{e['sender']}>")

    print(f"\n[4/5] Connecting to {WINRM_HOST} via WinRM...")
    session = winrm.Session(WINRM_HOST, auth=(WINRM_USER, WINRM_PASS), transport="ntlm")

    # Upload data JSON
    data_bytes = json.dumps(relevant, ensure_ascii=False, indent=2).encode("utf-8")
    upload_file(session, data_bytes, REMOTE_DATA)

    # Upload insertion script
    script_bytes = REMOTE_SCRIPT.encode("utf-8")
    upload_file(session, script_bytes, REMOTE_TMP)

    print("[5/5] Running insertion script on server...")
    out = winrm_ps(session, f"& '{REMOTE_PY}' '{REMOTE_TMP}'")
    print(f"  Result: {out}")

    # Cleanup temp files
    winrm_ps(session, f"Remove-Item -Force '{REMOTE_TMP}', '{REMOTE_DATA}' -ErrorAction SilentlyContinue")
    print("  Temp files cleaned up.")
    print("\nBackfill complete.")


if __name__ == "__main__":
    main()
