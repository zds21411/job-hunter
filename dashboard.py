"""
Job Hunter - Flask Dashboard
LAN-accessible web UI for daily job hunt review.
"""
import os
import yaml
from pathlib import Path
from datetime import datetime
from markupsafe import Markup, escape

from flask import Flask, render_template_string, request, jsonify, redirect, url_for

from tracker import JobTracker, init_db, migrate_db, get_db
from cover_letter import generate_cover_letter
from scorer import score_job, classify_job, load_config

app = Flask(__name__)
tracker = JobTracker()

# Load config
config_path = Path(__file__).parent / "config.yaml"
with open(config_path) as f:
    config = yaml.safe_load(f)


LAYOUT = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Job Hunter - {{ title }}</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { 
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #1a1a2e; color: #eee; line-height: 1.6;
        }
        a { color: #4fc3f7; text-decoration: none; }
        a:hover { text-decoration: underline; }
        .nav {
            background: #16213e; padding: 12px 24px; display: flex; 
            align-items: center; gap: 24px; border-bottom: 1px solid #0f3460;
        }
        .nav h1 { font-size: 18px; color: #4fc3f7; }
        .nav a { color: #aaa; font-size: 14px; padding: 4px 12px; border-radius: 4px; }
        .nav a:hover, .nav a.active { color: #fff; background: #0f3460; text-decoration: none; }
        .container { max-width: 1200px; margin: 0 auto; padding: 24px; }
        .stats-grid {
            display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
            gap: 16px; margin-bottom: 24px;
        }
        .stat-card {
            background: #16213e; padding: 16px; border-radius: 8px;
            text-align: center; border: 1px solid #0f3460;
        }
        .stat-card .number { font-size: 32px; font-weight: bold; color: #4fc3f7; }
        .stat-card .label { font-size: 12px; color: #888; text-transform: uppercase; }
        .card {
            background: #16213e; border-radius: 8px; padding: 16px;
            margin-bottom: 12px; border: 1px solid #0f3460;
        }
        .card:hover { border-color: #4fc3f7; }
        .job-title { font-size: 16px; font-weight: 600; margin-bottom: 4px; }
        .job-meta { color: #888; font-size: 13px; }
        .job-meta span { margin-right: 12px; }
        .badge {
            display: inline-block; padding: 2px 8px; border-radius: 4px;
            font-size: 11px; font-weight: 600;
        }
        .badge-score { background: #28a745; color: white; }
        .badge-score.medium { background: #ffc107; color: #333; }
        .badge-score.low { background: #6c757d; }
        .badge-remote { background: #17a2b8; color: white; }
        .badge-source { background: #0f3460; color: #4fc3f7; }
        .badge-status { padding: 2px 8px; border-radius: 4px; font-size: 11px; }
        .status-new { background: #17a2b8; color: white; }
        .status-applied { background: #28a745; color: white; }
        .status-interview { background: #ffc107; color: #333; }
        .status-rejected { background: #dc3545; color: white; }
        .status-saved { background: #6f42c1; color: white; }
        .filters {
            display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap;
            align-items: center;
        }
        .filters select, .filters input {
            background: #0f3460; border: 1px solid #1a3a6e; color: #eee;
            padding: 6px 12px; border-radius: 4px; font-size: 13px;
        }
        .btn {
            padding: 6px 14px; border-radius: 4px; border: none;
            cursor: pointer; font-size: 13px; font-weight: 500;
        }
        .btn-primary { background: #4fc3f7; color: #1a1a2e; }
        .btn-success { background: #28a745; color: white; }
        .btn-warning { background: #ffc107; color: #333; }
        .btn-danger { background: #dc3545; color: white; }
        .btn-sm { padding: 3px 8px; font-size: 11px; }
        .actions { display: flex; gap: 6px; margin-top: 8px; }
        table { width: 100%; border-collapse: collapse; }
        th { text-align: left; padding: 8px; color: #888; font-size: 12px; border-bottom: 1px solid #0f3460; }
        td { padding: 8px; border-bottom: 1px solid #0f3460; font-size: 13px; }
        .empty { text-align: center; padding: 48px; color: #666; }
        .cover-letter { 
            white-space: pre-wrap; background: #0f3460; padding: 16px;
            border-radius: 8px; font-family: monospace; font-size: 13px;
            max-height: 400px; overflow-y: auto;
        }
    </style>
</head>
<body>
    <nav class="nav">
        <h1>🎯 Job Hunter</h1>
        <a href="/" class="{{ 'active' if active == 'dashboard' else '' }}">Dashboard</a>
        <a href="/jobs" class="{{ 'active' if active == 'jobs' else '' }}">All Jobs</a>
        <a href="/jobs?status=new" class="{{ 'active' if active == 'new' else '' }}">New</a>
        <a href="/jobs?status=applied" class="{{ 'active' if active == 'applied' else '' }}">Applied</a>
        <a href="/emails" class="{{ 'active' if active == 'emails' else '' }}">Emails</a>
        <a href="/logs" class="{{ 'active' if active == 'logs' else '' }}">Scrape Logs</a>
    </nav>
    <div class="container">
        {{ content }}
    </div>
</body>
</html>"""


def render_page(title, active, content_html):
    """Render a page with the base layout."""
    return render_template_string(
        LAYOUT,
        title=title,
        active=active,
        content=Markup(content_html),
    )


# ─── Routes ──────────────────────────────────────────────────────────────────

@app.route("/")
def dashboard():
    stats = tracker.get_stats()
    top_jobs = tracker.get_jobs(status="new", min_score=50, limit=10)

    jobs_html = ""
    for job in top_jobs:
        score = job.get("match_score", 0)
        if score >= 70:
            score_badge = f'<span class="badge badge-score">{score}</span>'
        elif score >= 50:
            score_badge = f'<span class="badge badge-score medium">{score}</span>'
        else:
            score_badge = f'<span class="badge badge-score low">{score}</span>'

        remote_badge = '<span class="badge badge-remote">Remote</span>' if job.get("remote") else ""
        salary = f'<span>💰 {escape(job["salary_text"])}</span>' if job.get("salary_text") else ""

        jobs_html += f"""
        <div class="card">
            <div class="job-title">
                <a href="{escape(job['url'])}" target="_blank">{escape(job['title'])}</a>
                {score_badge} {remote_badge}
            </div>
            <div class="job-meta">
                <span>🏢 {escape(job['company'])}</span>
                <span>📍 {escape(job.get('location', ''))}</span>
                <span class="badge badge-source">{escape(job['source'])}</span>
                {salary}
            </div>
            <div class="actions">
                <form method="POST" action="/jobs/{job['id']}/status" style="display:inline;">
                    <input type="hidden" name="status" value="applied">
                    <button class="btn btn-success btn-sm">Mark Applied</button>
                </form>
                <form method="POST" action="/jobs/{job['id']}/status" style="display:inline;">
                    <input type="hidden" name="status" value="saved">
                    <button class="btn btn-warning btn-sm">Save</button>
                </form>
                <a href="/jobs/{job['id']}/cover-letter" class="btn btn-primary btn-sm">Generate Cover Letter</a>
                <form method="POST" action="/jobs/{job['id']}/status" style="display:inline;">
                    <input type="hidden" name="status" value="rejected">
                    <button class="btn btn-danger btn-sm">Skip</button>
                </form>
            </div>
        </div>"""

    if not top_jobs:
        jobs_html = '<div class="empty">No new jobs yet. Scrapers will populate this automatically.</div>'

    sources_html = ""
    if stats.get("sources"):
        rows = "".join(f"<tr><td>{escape(s['source'])}</td><td>{s['count']}</td></tr>" for s in stats["sources"])
        sources_html = f"""
        <h3 style="margin:24px 0 12px;">Jobs by Source</h3>
        <table><tr><th>Source</th><th>Count</th></tr>{rows}</table>"""

    content = f"""
    <h2 style="margin-bottom:16px;">Dashboard</h2>
    <div class="stats-grid">
        <div class="stat-card"><div class="number">{stats['total']}</div><div class="label">Total Jobs</div></div>
        <div class="stat-card"><div class="number">{stats['new']}</div><div class="label">New / Unreviewed</div></div>
        <div class="stat-card"><div class="number">{stats['today']}</div><div class="label">Found Today</div></div>
        <div class="stat-card"><div class="number">{stats['applied']}</div><div class="label">Applied</div></div>
        <div class="stat-card"><div class="number">{stats['interview']}</div><div class="label">Interviews</div></div>
        <div class="stat-card"><div class="number">{stats['avg_score']:.0f}</div><div class="label">Avg Score</div></div>
    </div>
    <h3 style="margin-bottom:12px;">Top New Matches</h3>
    {jobs_html}
    {sources_html}
    """
    return render_page("Dashboard", "dashboard", content)


@app.route("/jobs")
def jobs_list():
    status = request.args.get("status", "")
    src = request.args.get("source", "")
    query = request.args.get("q", "")

    if query:
        jobs = tracker.search_jobs(query)
    else:
        jobs = tracker.get_jobs(
            status=status if status else None,
            source=src if src else None,
            limit=100,
        )

    # Filters
    def selected(val, current):
        return "selected" if val == current else ""

    filters_html = f"""
    <div class="filters">
        <select onchange="window.location='/jobs?status='+this.value+'&source={escape(src)}'">
            <option value="">All Statuses</option>
            <option value="new" {selected('new', status)}>New</option>
            <option value="saved" {selected('saved', status)}>Saved</option>
            <option value="applied" {selected('applied', status)}>Applied</option>
            <option value="interview" {selected('interview', status)}>Interview</option>
            <option value="rejected" {selected('rejected', status)}>Rejected</option>
        </select>
        <select onchange="window.location='/jobs?status={escape(status)}&source='+this.value">
            <option value="">All Sources</option>
            <option value="indeed" {selected('indeed', src)}>Indeed</option>
            <option value="linkedin" {selected('linkedin', src)}>LinkedIn</option>
            <option value="glassdoor" {selected('glassdoor', src)}>Glassdoor</option>
            <option value="remoteok" {selected('remoteok', src)}>RemoteOK</option>
            <option value="weworkremotely" {selected('weworkremotely', src)}>WeWorkRemotely</option>
        </select>
        <form method="GET" action="/jobs" style="display:inline;">
            <input type="text" name="q" placeholder="Search..." value="{escape(query)}">
        </form>
    </div>"""

    jobs_html = ""
    for job in jobs:
        score = job.get("match_score", 0)
        if score >= 70:
            score_badge = f'<span class="badge badge-score">{score}</span>'
        elif score >= 50:
            score_badge = f'<span class="badge badge-score medium">{score}</span>'
        else:
            score_badge = f'<span class="badge badge-score low">{score}</span>'

        remote_badge = '<span class="badge badge-remote">Remote</span>' if job.get("remote") else ""
        salary = f'<span>💰 {escape(str(job["salary_text"]))}</span>' if job.get("salary_text") else ""
        scraped = job.get("scraped_at", "")[:10] if job.get("scraped_at") else ""

        jobs_html += f"""
        <div class="card">
            <div class="job-title">
                <a href="{escape(job['url'])}" target="_blank">{escape(job['title'])}</a>
                {score_badge} {remote_badge}
                <span class="badge badge-status status-{job['status']}">{job['status']}</span>
            </div>
            <div class="job-meta">
                <span>🏢 {escape(job['company'])}</span>
                <span>📍 {escape(job.get('location', ''))}</span>
                <span class="badge badge-source">{escape(job['source'])}</span>
                {salary}
                <span>📅 {scraped}</span>
            </div>
            <div class="actions">
                <form method="POST" action="/jobs/{job['id']}/status" style="display:inline;">
                    <input type="hidden" name="status" value="applied">
                    <button class="btn btn-success btn-sm">Applied</button>
                </form>
                <form method="POST" action="/jobs/{job['id']}/status" style="display:inline;">
                    <input type="hidden" name="status" value="interview">
                    <button class="btn btn-warning btn-sm">Interview</button>
                </form>
                <a href="/jobs/{job['id']}/cover-letter" class="btn btn-primary btn-sm">Cover Letter</a>
                <form method="POST" action="/jobs/{job['id']}/status" style="display:inline;">
                    <input type="hidden" name="status" value="rejected">
                    <button class="btn btn-danger btn-sm">Skip</button>
                </form>
            </div>
        </div>"""

    if not jobs:
        jobs_html = '<div class="empty">No jobs found matching your filters.</div>'

    title_suffix = f" ({status})" if status else ""
    content = f"""
    <h2 style="margin-bottom:16px;">Jobs{title_suffix}</h2>
    {filters_html}
    {jobs_html}
    """
    return render_page("Jobs", status or "jobs", content)


@app.route("/jobs/<int:job_id>/status", methods=["POST"])
def update_status(job_id):
    status = request.form.get("status")
    notes = request.form.get("notes")
    tracker.update_status(job_id, status, notes)
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/jobs/<int:job_id>/cover-letter")
def cover_letter_view(job_id):
    job = tracker.get_job(job_id)
    if not job:
        return "Job not found", 404

    if job.get("cover_letter"):
        letter = job["cover_letter"]
    else:
        letter = generate_cover_letter(job)
        tracker.save_cover_letter(job_id, letter)

    content = f"""
    <h2 style="margin-bottom:8px;">Cover Letter</h2>
    <p style="color:#888;margin-bottom:16px;">{escape(job['title'])} @ {escape(job['company'])}</p>
    <div class="cover-letter">{escape(letter)}</div>
    <div style="margin-top:16px;display:flex;gap:8px;">
        <a href="{escape(job['url'])}" target="_blank" class="btn btn-primary">View Job Posting</a>
        <form method="POST" action="/jobs/{job_id}/status" style="display:inline;">
            <input type="hidden" name="status" value="applied">
            <button class="btn btn-success">Mark as Applied</button>
        </form>
        <button class="btn btn-warning" onclick="navigator.clipboard.writeText(document.querySelector('.cover-letter').textContent)">Copy to Clipboard</button>
    </div>
    """
    return render_page("Cover Letter", "jobs", content)


@app.route("/emails")
def emails_view():
    conn = get_db()
    emails = [dict(row) for row in conn.execute(
        "SELECT * FROM emails WHERE dismissed = 0 ORDER BY received_at DESC LIMIT 100"
    ).fetchall()]
    conn.close()

    if emails:
        rows = ""
        for e in emails:
            received = (e.get("received_at") or "")[:16]
            cat = e.get("category", "")
            cat_colors = {
                "interview": "#ffc107", "offer": "#28a745", "rejection": "#dc3545",
                "confirmation": "#17a2b8", "recruiter_outreach": "#6f42c1", "possible_job": "#4fc3f7",
            }
            cat_color = cat_colors.get(cat, "#555")
            rows += f"""<tr>
                <td><span class="badge" style="background:{cat_color};color:{'#333' if cat == 'interview' else '#fff'};">{escape(cat)}</span></td>
                <td>{escape(e.get('subject', ''))}</td>
                <td>{escape(e.get('sender', ''))}</td>
                <td>{received}</td>
                <td>
                    <form method="POST" action="/emails/{e['id']}/dismiss" style="display:inline;">
                        <button class="btn btn-sm btn-danger">Dismiss</button>
                    </form>
                </td>
            </tr>"""
        content = f"""
        <h2 style="margin-bottom:16px;">Email Activity</h2>
        <table>
            <tr><th>Category</th><th>Subject</th><th>From</th><th>Received</th><th></th></tr>
            {rows}
        </table>"""
    else:
        content = """
        <h2 style="margin-bottom:16px;">Email Activity</h2>
        <div class="empty">No job-related emails — or all have been dismissed.</div>"""

    return render_page("Emails", "emails", content)


@app.route("/emails/<int:email_id>/dismiss", methods=["POST"])
def dismiss_email(email_id):
    conn = get_db()
    conn.execute("UPDATE emails SET dismissed = 1 WHERE id = ?", (email_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("emails_view"))


@app.route("/logs")
def logs_view():
    conn = get_db()
    logs = [dict(row) for row in conn.execute(
        "SELECT * FROM scrape_log ORDER BY started_at DESC LIMIT 50"
    ).fetchall()]
    conn.close()

    if logs:
        rows = ""
        for l in logs:
            started = (l.get("started_at") or "")[:16]
            errors = escape((l.get("errors") or "")[:50])
            rows += f"""<tr>
                <td>{escape(l.get('source', ''))}</td>
                <td>{started}</td>
                <td><span class="badge badge-status">{escape(l.get('status', ''))}</span></td>
                <td>{l.get('jobs_found', 0)}</td>
                <td>{l.get('new_jobs', 0)}</td>
                <td style="color:#dc3545;">{errors}</td>
            </tr>"""
        content = f"""
        <h2 style="margin-bottom:16px;">Scrape Logs</h2>
        <table>
            <tr><th>Source</th><th>Started</th><th>Status</th><th>Found</th><th>New</th><th>Errors</th></tr>
            {rows}
        </table>"""
    else:
        content = """
        <h2 style="margin-bottom:16px;">Scrape Logs</h2>
        <div class="empty">No scrape runs yet.</div>"""

    return render_page("Logs", "logs", content)


# ─── API endpoints ───────────────────────────────────────────────────────────

@app.route("/api/stats")
def api_stats():
    return jsonify(tracker.get_stats())


@app.route("/api/jobs")
def api_jobs():
    status = request.args.get("status")
    src = request.args.get("source")
    min_score = request.args.get("min_score", type=int)
    jobs = tracker.get_jobs(status=status, source=src, min_score=min_score)
    return jsonify(jobs)


# ─── Entry point ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    migrate_db()
    dashboard_config = config.get("dashboard", {})
    app.run(
        host=dashboard_config.get("host", "0.0.0.0"),
        port=dashboard_config.get("port", 5000),
        debug=False,
    )
