"""
Job Hunter - Database models and tracker
SQLite-backed job tracking system
"""
import sqlite3
import os
from datetime import datetime
from pathlib import Path


DB_PATH = os.environ.get("JOB_HUNTER_DB", "job_hunter.db")


def get_db():
    """Get database connection with row factory."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Initialize database schema."""
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            external_id TEXT,
            title TEXT NOT NULL,
            company TEXT NOT NULL,
            location TEXT,
            remote BOOLEAN DEFAULT 0,
            url TEXT UNIQUE NOT NULL,
            source TEXT NOT NULL,
            description TEXT,
            salary_min INTEGER,
            salary_max INTEGER,
            salary_text TEXT,
            posted_date TEXT,
            scraped_at TEXT NOT NULL,
            match_score INTEGER DEFAULT 0,
            status TEXT DEFAULT 'new',
            notes TEXT,
            cover_letter TEXT,
            applied_at TEXT,
            response_at TEXT,
            interview_at TEXT,
            rejected_at TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS job_tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER NOT NULL,
            tag TEXT NOT NULL,
            FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS emails (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id TEXT UNIQUE NOT NULL,
            subject TEXT,
            sender TEXT,
            received_at TEXT,
            body_preview TEXT,
            job_id INTEGER,
            category TEXT DEFAULT 'unclassified',
            read_status BOOLEAN DEFAULT 0,
            dismissed BOOLEAN DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS scrape_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            jobs_found INTEGER DEFAULT 0,
            new_jobs INTEGER DEFAULT 0,
            errors TEXT,
            status TEXT DEFAULT 'running'
        );

        CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
        CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs(source);
        CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(match_score DESC);
        CREATE INDEX IF NOT EXISTS idx_jobs_url ON jobs(url);
        CREATE INDEX IF NOT EXISTS idx_emails_category ON emails(category);
        CREATE INDEX IF NOT EXISTS idx_scrape_log_source ON scrape_log(source);
    """)
    conn.commit()
    conn.close()


class JobTracker:
    """CRUD operations for job tracking."""

    def add_job(self, job_data: dict) -> int | None:
        """Add a new job. Returns job ID or None if duplicate."""
        conn = get_db()
        try:
            cursor = conn.execute("""
                INSERT OR IGNORE INTO jobs 
                (external_id, title, company, location, remote, url, source,
                 description, salary_min, salary_max, salary_text, posted_date,
                 scraped_at, match_score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                job_data.get("external_id"),
                job_data["title"],
                job_data["company"],
                job_data.get("location", ""),
                job_data.get("remote", False),
                job_data["url"],
                job_data["source"],
                job_data.get("description", ""),
                job_data.get("salary_min"),
                job_data.get("salary_max"),
                job_data.get("salary_text"),
                job_data.get("posted_date"),
                datetime.now().isoformat(),
                job_data.get("match_score", 0),
            ))
            conn.commit()
            if cursor.rowcount > 0:
                return cursor.lastrowid
            return None
        finally:
            conn.close()

    def update_status(self, job_id: int, status: str, notes: str = None):
        """Update job application status."""
        conn = get_db()
        updates = ["status = ?", "updated_at = datetime('now')"]
        params = [status]

        if notes:
            updates.append("notes = ?")
            params.append(notes)

        # Set timestamp fields based on status
        timestamp_fields = {
            "applied": "applied_at",
            "response": "response_at",
            "interview": "interview_at",
            "rejected": "rejected_at",
        }
        if status in timestamp_fields:
            updates.append(f"{timestamp_fields[status]} = datetime('now')")

        params.append(job_id)
        conn.execute(
            f"UPDATE jobs SET {', '.join(updates)} WHERE id = ?", params
        )
        conn.commit()
        conn.close()

    def get_jobs(self, status=None, source=None, min_score=None, limit=50, offset=0):
        """Get jobs with optional filters."""
        conn = get_db()
        query = "SELECT * FROM jobs WHERE 1=1"
        params = []

        if status:
            query += " AND status = ?"
            params.append(status)
        if source:
            query += " AND source = ?"
            params.append(source)
        if min_score is not None:
            query += " AND match_score >= ?"
            params.append(min_score)

        query += " ORDER BY match_score DESC, scraped_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        rows = conn.execute(query, params).fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def get_job(self, job_id: int):
        """Get single job by ID."""
        conn = get_db()
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        conn.close()
        return dict(row) if row else None

    def get_stats(self):
        """Get dashboard statistics."""
        conn = get_db()
        stats = {}
        stats["total"] = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        stats["new"] = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='new'").fetchone()[0]
        stats["applied"] = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='applied'").fetchone()[0]
        stats["interview"] = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='interview'").fetchone()[0]
        stats["rejected"] = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='rejected'").fetchone()[0]
        stats["response"] = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='response'").fetchone()[0]
        stats["avg_score"] = conn.execute("SELECT AVG(match_score) FROM jobs").fetchone()[0] or 0
        stats["sources"] = [dict(row) for row in conn.execute(
            "SELECT source, COUNT(*) as count FROM jobs GROUP BY source ORDER BY count DESC"
        ).fetchall()]
        stats["today"] = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE date(scraped_at) = date('now')"
        ).fetchone()[0]
        conn.close()
        return stats

    def save_cover_letter(self, job_id: int, cover_letter: str):
        """Save generated cover letter for a job."""
        conn = get_db()
        conn.execute(
            "UPDATE jobs SET cover_letter = ?, updated_at = datetime('now') WHERE id = ?",
            (cover_letter, job_id)
        )
        conn.commit()
        conn.close()

    def search_jobs(self, query: str, limit=20):
        """Full-text search across title, company, description."""
        conn = get_db()
        pattern = f"%{query}%"
        rows = conn.execute("""
            SELECT * FROM jobs 
            WHERE title LIKE ? OR company LIKE ? OR description LIKE ?
            ORDER BY match_score DESC LIMIT ?
        """, (pattern, pattern, pattern, limit)).fetchall()
        conn.close()
        return [dict(row) for row in rows]


def migrate_db():
    """Apply incremental schema migrations to existing databases."""
    conn = get_db()
    # Add dismissed column if it doesn't exist (migration for existing installs)
    existing = [row[1] for row in conn.execute("PRAGMA table_info(emails)").fetchall()]
    if "dismissed" not in existing:
        conn.execute("ALTER TABLE emails ADD COLUMN dismissed BOOLEAN DEFAULT 0")
        conn.commit()
        print("Migration: added 'dismissed' column to emails table")
    conn.close()


if __name__ == "__main__":
    init_db()
    migrate_db()
    print(f"Database initialized at {DB_PATH}")
