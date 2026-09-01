"""
Job Hunter - Email monitoring via Microsoft Graph API
Monitors O365 inbox for recruiter responses, interview invites, etc.
"""
import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import requests
import yaml

logger = logging.getLogger(__name__)

TOKEN_CACHE_FILE = Path(__file__).parent / ".token_cache.json"


class EmailMonitor:
    """Monitor O365 inbox via Microsoft Graph API."""

    GRAPH_BASE = "https://graph.microsoft.com/v1.0"
    TOKEN_URL = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"

    # Keywords that suggest a recruiter/job response
    JOB_KEYWORDS = [
        "interview", "schedule", "application", "position", "role",
        "opportunity", "candidate", "hiring", "recruiter", "offer",
        "next steps", "phone screen", "technical interview",
        "we'd like to", "move forward", "shortlisted",
        "unfortunately", "not moving forward", "other candidates",
    ]

    # Senders to watch (patterns)
    RECRUITER_PATTERNS = [
        r"recruit", r"talent", r"hr@", r"hiring", r"careers",
        r"jobs@", r"noreply.*career", r"人事",
    ]

    def __init__(self, config: dict):
        self.config = config
        email_config = config["email"]
        self.tenant_id = email_config.get("tenant_id", "")
        self.client_id = email_config.get("client_id", "")
        self.client_secret = email_config.get("client_secret", "")
        self.email_address = email_config["address"]
        self._access_token = None

    @property
    def configured(self) -> bool:
        """Check if Graph API credentials are configured."""
        return all([self.tenant_id, self.client_id, self.client_secret])

    def _get_token(self) -> str | None:
        """Get access token using client credentials flow."""
        if not self.configured:
            logger.warning("Email monitor not configured - missing Graph API credentials")
            return None

        # Check cache
        if TOKEN_CACHE_FILE.exists():
            cache = json.loads(TOKEN_CACHE_FILE.read_text())
            if datetime.fromisoformat(cache["expires_at"]) > datetime.now():
                return cache["access_token"]

        url = self.TOKEN_URL.format(tenant_id=self.tenant_id)
        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": "https://graph.microsoft.com/.default",
        }

        try:
            resp = requests.post(url, data=data, timeout=30)
            resp.raise_for_status()
            token_data = resp.json()

            # Cache token
            expires_at = datetime.now() + timedelta(seconds=token_data["expires_in"] - 60)
            cache = {
                "access_token": token_data["access_token"],
                "expires_at": expires_at.isoformat(),
            }
            TOKEN_CACHE_FILE.write_text(json.dumps(cache))

            return token_data["access_token"]
        except requests.RequestException as e:
            logger.error(f"Failed to get Graph API token: {e}")
            return None

    def _graph_get(self, endpoint: str, params: dict = None) -> dict | None:
        """Make authenticated Graph API request."""
        token = self._get_token()
        if not token:
            return None

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        try:
            resp = requests.get(
                f"{self.GRAPH_BASE}{endpoint}",
                headers=headers,
                params=params,
                timeout=30,
            )
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as e:
            logger.error(f"Graph API request failed: {endpoint} - {e}")
            return None

    def check_inbox(self, since_hours: int = 24) -> list[dict]:
        """
        Check inbox for job-related emails in the last N hours.
        Returns classified email list.
        """
        if not self.configured:
            return []

        since = (datetime.now() - timedelta(hours=since_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")

        # Get recent emails
        endpoint = f"/users/{self.email_address}/messages"
        params = {
            "$filter": f"receivedDateTime ge {since}",
            "$select": "id,subject,from,receivedDateTime,bodyPreview,isRead",
            "$top": 50,
            "$orderby": "receivedDateTime desc",
        }

        data = self._graph_get(endpoint, params)
        if not data or "value" not in data:
            return []

        results = []
        for msg in data["value"]:
            classified = self._classify_email(msg)
            if classified["category"] != "irrelevant":
                results.append(classified)

        logger.info(f"Found {len(results)} job-related emails in last {since_hours}h")
        return results

    def _classify_email(self, message: dict) -> dict:
        """Classify an email as job-related or not."""
        subject = (message.get("subject") or "").lower()
        sender = (message.get("from", {}).get("emailAddress", {}).get("address") or "").lower()
        sender_name = (message.get("from", {}).get("emailAddress", {}).get("name") or "").lower()
        preview = (message.get("bodyPreview") or "").lower()
        combined = f"{subject} {sender} {sender_name} {preview}"

        # Classify
        category = "irrelevant"
        confidence = 0

        # Check if sender matches recruiter patterns
        is_recruiter = any(re.search(p, f"{sender} {sender_name}") for p in self.RECRUITER_PATTERNS)

        # Count keyword matches
        keyword_hits = sum(1 for kw in self.JOB_KEYWORDS if kw in combined)

        if keyword_hits >= 3 or (is_recruiter and keyword_hits >= 1):
            # Determine sub-category
            # Require active invitation phrasing — not just the word "interview" in boilerplate
            interview_invite = any(kw in combined for kw in [
                "schedule an interview", "schedule a call", "schedule time",
                "invite you to interview", "like to interview", "want to interview",
                "phone screen", "technical interview", "video interview",
                "interview invitation", "interview request",
                "we'd like to", "we would like to", "move forward with you",
                "next steps", "set up a time", "book a time",
            ])
            if interview_invite:
                category = "interview"
                confidence = 90
            elif any(kw in combined for kw in ["offer", "congratulations", "pleased to"]):
                category = "offer"
                confidence = 85
            elif any(kw in combined for kw in ["unfortunately", "not moving forward", "other candidates", "regret"]):
                category = "rejection"
                confidence = 80
            elif any(kw in combined for kw in ["application", "received", "confirm"]):
                category = "confirmation"
                confidence = 70
            else:
                category = "recruiter_outreach"
                confidence = 60
        elif keyword_hits >= 1 and is_recruiter:
            category = "possible_job"
            confidence = 40

        return {
            "message_id": message.get("id"),
            "subject": message.get("subject"),
            "sender": message.get("from", {}).get("emailAddress", {}).get("address"),
            "sender_name": message.get("from", {}).get("emailAddress", {}).get("name"),
            "received_at": message.get("receivedDateTime"),
            "body_preview": message.get("bodyPreview", "")[:500],
            "is_read": message.get("isRead", False),
            "category": category,
            "confidence": confidence,
        }

    def send_alert(self, subject: str, body: str) -> bool:
        """Send an email alert to self."""
        if not self.configured:
            logger.warning("Cannot send alert - Graph API not configured")
            return False

        token = self._get_token()
        if not token:
            return False

        endpoint = f"{self.GRAPH_BASE}/users/{self.email_address}/sendMail"
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        payload = {
            "message": {
                "subject": subject,
                "body": {"contentType": "HTML", "content": body},
                "toRecipients": [
                    {"emailAddress": {"address": self.email_address}}
                ],
            }
        }

        try:
            resp = requests.post(endpoint, headers=headers, json=payload, timeout=30)
            resp.raise_for_status()
            logger.info(f"Alert sent: {subject}")
            return True
        except requests.RequestException as e:
            logger.error(f"Failed to send alert: {e}")
            return False
