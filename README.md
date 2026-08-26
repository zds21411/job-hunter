# Job Hunter 🎯

Automated job search platform that scrapes multiple job boards, scores postings against your profile, generates cover letters, and provides a web dashboard for tracking your applications.

Built in Python. Runs on a schedule via Windows Task Scheduler (or cron). Designed to be deployed on an always-on home server.

![Python](https://img.shields.io/badge/python-3.11+-blue)
![Flask](https://img.shields.io/badge/flask-3.x-green)
![SQLite](https://img.shields.io/badge/database-SQLite-lightgrey)

## Features

- **Multi-board scraping** — Indeed, LinkedIn (free tier), Glassdoor, RemoteOK, WeWorkRemotely
- **Smart scoring** — 0-100 match score based on title, keywords, location, remote status, seniority level
- **Cover letter generation** — Template-based, customized per job posting using your resume
- **Web dashboard** — Dark-themed Flask UI to review, filter, and track applications
- **Email monitoring** — Microsoft Graph API integration to classify incoming recruiter responses (interview, rejection, outreach)
- **Email alerts** — Notifies you when high-scoring jobs appear
- **Application tracking** — SQLite database with status tracking (new → saved → applied → interview → offer/rejected)

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    Scheduler (hourly)                     │
├──────────┬──────────┬──────────┬──────────┬─────────────┤
│  Indeed  │ LinkedIn │Glassdoor │ RemoteOK │  WWRemotely │
└────┬─────┴────┬─────┴────┬─────┴────┬─────┴──────┬──────┘
     │          │          │          │            │
     ▼          ▼          ▼          ▼            ▼
┌─────────────────────────────────────────────────────────┐
│              Scorer (0-100 match scoring)                 │
└────────────────────────┬────────────────────────────────┘
                         ▼
┌─────────────────────────────────────────────────────────┐
│                  SQLite Database                          │
│  jobs │ emails │ scrape_log │ job_tags                   │
└────────────────────────┬────────────────────────────────┘
                         │
              ┌──────────┼──────────┐
              ▼          ▼          ▼
        ┌──────────┐ ┌────────┐ ┌──────────────┐
        │Dashboard │ │ Alerts │ │Cover Letters │
        │(Flask)   │ │(Graph) │ │(Template)    │
        └──────────┘ └────────┘ └──────────────┘
```

## Scoring Algorithm

Jobs are scored 0-100 based on:

| Factor | Points | Logic |
|--------|--------|-------|
| Title match | 0-35 | Exact/partial match against target titles |
| Keywords | 0-25 | Skill keyword density in description |
| Remote/Location | 0-20 | Remote = 20, local match = 15, hybrid = 10 |
| Seniority | 0-10 | Senior/Lead/Principal in title |
| Negative signals | -10-0 | Penalizes "junior", "entry level", etc. |

## Setup

### Prerequisites

- Python 3.11+
- A Microsoft 365 account (for email monitoring — optional)

### Installation

```bash
git clone https://github.com/zds21411/job-hunter.git
cd job-hunter
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
pip install -r requirements.txt
```

### Configuration

```bash
cp config.example.yaml config.yaml
# Edit config.yaml with your search criteria, email, and Graph API creds
```

Place your resume as `resume.txt` in the project root (used by the cover letter generator).

### Microsoft Graph API (Optional — for email monitoring)

1. Go to [Azure Portal](https://entra.microsoft.com) → App registrations → New registration
2. Add **Application permissions**: `Mail.Read`, `Mail.Send`
3. Grant admin consent
4. Copy tenant ID, client ID, and client secret into `config.yaml`

### Running

```bash
# Initialize the database
python scheduler.py init

# Run one scrape cycle
python scheduler.py run

# Start the web dashboard
python scheduler.py dashboard

# Run a specific scraper
python scheduler.py scrape remote_ok

# Check emails
python scheduler.py emails

# Run continuously (for deployment)
python scheduler.py continuous
```

### Deployment (Windows Server)

The system is designed to run on an always-on Windows Server via Task Scheduler:

- **Scraper task**: runs `scheduler.py run` every hour
- **Dashboard task**: runs `scheduler.py dashboard` at startup (persistent)
- **Email task**: runs `scheduler.py emails` every 4 hours

## Dashboard

The web dashboard runs on port 5000 and provides:

- **Overview** — Stats, top new matches sorted by score
- **Jobs** — Filterable list (by status, source, search)
- **Cover Letters** — One-click generation, copy to clipboard
- **Emails** — Classified inbox activity
- **Scrape Logs** — History of scraper runs with error reporting

## Customization

### Adding a scraper

Extend `BaseScraper` in `scrapers.py`:

```python
class MyScraper(BaseScraper):
    source_name = "myboard"
    base_url = "https://example.com"
    
    def scrape(self) -> list[dict]:
        # Return list of job dicts with: title, company, url, source, location
        pass

# Register it
SCRAPERS["myboard"] = MyScraper
```

### Adjusting scoring

Edit the weights in `scorer.py` or add new scoring factors. The `search.keywords` list in `config.yaml` drives keyword matching.

### Cover letter template

Modify the template in `cover_letter.py`. The `skill_evidence` dict maps keywords to accomplishment bullets — customize these to match your resume.

## Tech Stack

- **Python 3.11+** — Core language
- **Flask** — Web dashboard
- **SQLite** — Job tracking database
- **BeautifulSoup** — HTML parsing for scrapers
- **Requests** — HTTP client
- **Microsoft Graph API** — Email monitoring and alerts
- **PyYAML** — Configuration

## License

MIT
