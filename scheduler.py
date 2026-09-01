"""
Job Hunter - Main scheduler / orchestrator
Runs scrapers on schedule, processes results, sends notifications.
"""
import sys
import time
import logging
import yaml
from datetime import datetime
from pathlib import Path

from tracker import JobTracker, init_db, migrate_db, get_db
from scrapers import SCRAPERS
from scorer import score_job, load_config
from email_monitor import EmailMonitor
from notifications import Notifier

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(Path(__file__).parent / "job_hunter.log"),
    ],
)
logger = logging.getLogger("job_hunter")


def load_app_config() -> dict:
    """Load application config."""
    config_path = Path(__file__).parent / "config.yaml"
    with open(config_path) as f:
        return yaml.safe_load(f)


def run_scraper(scraper_name: str, config: dict) -> list[dict]:
    """Run a single scraper and return new jobs."""
    if scraper_name not in SCRAPERS:
        logger.warning(f"Unknown scraper: {scraper_name}")
        return []

    tracker = JobTracker()
    conn = get_db()

    # Log scrape start
    cursor = conn.execute(
        "INSERT INTO scrape_log (source, started_at, status) VALUES (?, ?, 'running')",
        (scraper_name, datetime.now().isoformat()),
    )
    log_id = cursor.lastrowid
    conn.commit()

    try:
        scraper_class = SCRAPERS[scraper_name]
        scraper = scraper_class(config)
        jobs = scraper.scrape()

        new_jobs = []
        skipped_salary = 0
        min_salary = config.get("filters", {}).get("min_salary", 120000)

        for job_data in jobs:
            # Score the job
            job_data["match_score"] = score_job(job_data, config)

            # Hard salary filter — only reject if salary is explicitly known and below minimum
            sal_max = job_data.get("salary_max")
            sal_min = job_data.get("salary_min")
            # Use the higher of the two values to be generous (e.g. range $80K-$130K passes)
            best_salary = max(s for s in [sal_max, sal_min] if s) if any([sal_max, sal_min]) else None
            if best_salary is not None and best_salary < min_salary:
                skipped_salary += 1
                logger.debug(f"Filtered (salary ${best_salary:,} < ${min_salary:,}): {job_data.get('title')} @ {job_data.get('company')}")
                continue

            # Try to add (skips duplicates)
            job_id = tracker.add_job(job_data)
            if job_id:
                job_data["id"] = job_id
                new_jobs.append(job_data)

        if skipped_salary:
            logger.info(f"[{scraper_name}] Filtered {skipped_salary} jobs below ${min_salary:,} salary")

        # Update scrape log
        conn.execute("""
            UPDATE scrape_log 
            SET completed_at = ?, jobs_found = ?, new_jobs = ?, status = 'success'
            WHERE id = ?
        """, (datetime.now().isoformat(), len(jobs), len(new_jobs), log_id))
        conn.commit()

        logger.info(f"[{scraper_name}] Found {len(jobs)} jobs, {len(new_jobs)} new")
        return new_jobs

    except Exception as e:
        logger.error(f"[{scraper_name}] Scraper failed: {e}")
        conn.execute("""
            UPDATE scrape_log 
            SET completed_at = ?, status = 'error', errors = ?
            WHERE id = ?
        """, (datetime.now().isoformat(), str(e)[:500], log_id))
        conn.commit()
        return []
    finally:
        conn.close()


def run_all_scrapers(config: dict) -> list[dict]:
    """Run all enabled scrapers."""
    all_new_jobs = []
    boards = config.get("boards", {})

    for board_name, board_config in boards.items():
        if not board_config.get("enabled", True):
            continue

        # Map config names to scraper registry names
        name_map = {
            "remote_ok": "remote_ok",
            "we_work_remotely": "we_work_remotely",
        }
        scraper_name = name_map.get(board_name, board_name)

        if scraper_name in SCRAPERS:
            new_jobs = run_scraper(scraper_name, config)
            all_new_jobs.extend(new_jobs)
        else:
            logger.debug(f"No scraper implementation for: {board_name}")

    return all_new_jobs


def check_emails(config: dict):
    """Check inbox for job-related emails."""
    monitor = EmailMonitor(config)
    if not monitor.configured:
        logger.info("Email monitor not configured - skipping")
        return []

    emails = monitor.check_inbox(since_hours=24)

    # Store in database
    conn = get_db()
    for email in emails:
        conn.execute("""
            INSERT OR IGNORE INTO emails (message_id, subject, sender, received_at, body_preview, category)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            email["message_id"],
            email["subject"],
            email["sender"],
            email["received_at"],
            email["body_preview"],
            email["category"],
        ))
    conn.commit()
    conn.close()

    return emails


def run_cycle(config: dict):
    """Run one full cycle: scrape, check emails, notify."""
    logger.info("=" * 60)
    logger.info(f"Starting job hunt cycle at {datetime.now().isoformat()}")
    logger.info("=" * 60)

    # 1. Run all scrapers
    new_jobs = run_all_scrapers(config)
    logger.info(f"Total new jobs this cycle: {len(new_jobs)}")

    # 2. Check emails
    emails = check_emails(config)
    logger.info(f"Job-related emails found: {len(emails)}")

    # 3. Send notifications
    notifier = Notifier(config)
    if new_jobs:
        notifier.notify_new_jobs(new_jobs)
    if emails:
        notifier.notify_email_activity(emails)

    logger.info(f"Cycle complete at {datetime.now().isoformat()}")


def run_continuous(config: dict):
    """Run continuously with configured intervals."""
    logger.info("Job Hunter starting in continuous mode...")
    min_interval = 3600  # Minimum 1 hour between full cycles

    while True:
        try:
            run_cycle(config)
        except Exception as e:
            logger.error(f"Cycle failed: {e}", exc_info=True)

        logger.info(f"Sleeping {min_interval}s until next cycle...")
        time.sleep(min_interval)


# ─── CLI ─────────────────────────────────────────────────────────────────────

def main():
    """CLI entry point."""
    init_db()
    migrate_db()
    config = load_app_config()

    if len(sys.argv) < 2:
        print("Usage: python scheduler.py <command>")
        print("")
        print("Commands:")
        print("  run         - Run one scrape cycle")
        print("  continuous  - Run continuously (for Task Scheduler)")
        print("  scrape <name> - Run a specific scraper (indeed, linkedin, etc.)")
        print("  emails      - Check emails once")
        print("  dashboard   - Start the web dashboard")
        print("  init        - Initialize database only")
        sys.exit(1)

    command = sys.argv[1]

    if command == "run":
        run_cycle(config)

    elif command == "continuous":
        run_continuous(config)

    elif command == "scrape":
        if len(sys.argv) < 3:
            print(f"Available scrapers: {', '.join(SCRAPERS.keys())}")
            sys.exit(1)
        scraper_name = sys.argv[2]
        new_jobs = run_scraper(scraper_name, config)
        print(f"Found {len(new_jobs)} new jobs from {scraper_name}")

    elif command == "emails":
        emails = check_emails(config)
        print(f"Found {len(emails)} job-related emails")
        for e in emails:
            print(f"  [{e['category']}] {e['subject']} from {e['sender']}")

    elif command == "dashboard":
        from dashboard import app
        dashboard_config = config.get("dashboard", {})
        app.run(
            host=dashboard_config.get("host", "0.0.0.0"),
            port=dashboard_config.get("port", 5000),
            debug=False,
        )

    elif command == "init":
        print(f"Database initialized.")

    else:
        print(f"Unknown command: {command}")
        sys.exit(1)


if __name__ == "__main__":
    main()
