"""
Job Hunter - Base scraper and implementations
"""
import time
import random
import logging
import hashlib
from abc import ABC, abstractmethod
from datetime import datetime
from urllib.parse import urlencode, quote_plus

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# Rotate user agents to reduce blocking
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
]


class BaseScraper(ABC):
    """Base class for all job board scrapers."""

    source_name = "unknown"
    base_url = ""
    rate_limit_seconds = 3  # Minimum seconds between requests

    def __init__(self, config: dict):
        self.config = config
        self.search = config["search"]
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })
        self._last_request = 0

    def _throttle(self):
        """Rate limit requests."""
        elapsed = time.time() - self._last_request
        if elapsed < self.rate_limit_seconds:
            sleep_time = self.rate_limit_seconds - elapsed + random.uniform(0.5, 2.0)
            time.sleep(sleep_time)
        self._last_request = time.time()

    def _get(self, url: str, params: dict = None) -> requests.Response | None:
        """Make a throttled GET request."""
        self._throttle()
        try:
            resp = self.session.get(url, params=params, timeout=30)
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            logger.error(f"[{self.source_name}] Request failed: {url} - {e}")
            return None

    def _make_id(self, url: str) -> str:
        """Generate a stable external ID from URL."""
        return hashlib.md5(url.encode()).hexdigest()[:12]

    @abstractmethod
    def scrape(self) -> list[dict]:
        """Scrape jobs. Returns list of job dicts."""
        pass

    def get_search_titles(self) -> list[str]:
        """Get search title variations."""
        return self.search["titles"]


class IndeedScraper(BaseScraper):
    """Scrape Indeed job listings."""

    source_name = "indeed"
    base_url = "https://www.indeed.com"
    rate_limit_seconds = 5  # Indeed is aggressive about blocking

    def scrape(self) -> list[dict]:
        jobs = []
        location = self.search["location"]
        loc_str = f"{location['city']}, {location['state']} {location['zip']}"

        for title in self.get_search_titles()[:5]:  # Limit to avoid rate limits
            results = self._search_title(title, loc_str)
            jobs.extend(results)
            # Also search remote
            remote_results = self._search_title(title, "Remote")
            jobs.extend(remote_results)

        logger.info(f"[indeed] Scraped {len(jobs)} jobs")
        return jobs

    def _search_title(self, title: str, location: str) -> list[dict]:
        """Search for a specific title/location combo."""
        params = {
            "q": title,
            "l": location,
            "sort": "date",
            "fromage": 7,  # Last 7 days
            "limit": 25,
        }
        url = f"{self.base_url}/jobs"
        resp = self._get(url, params=params)
        if not resp:
            return []

        return self._parse_results(resp.text)

    def _parse_results(self, html: str) -> list[dict]:
        """Parse Indeed search results page."""
        soup = BeautifulSoup(html, "html.parser")
        jobs = []

        # Indeed uses various class names - try multiple selectors
        job_cards = soup.select("div.job_seen_beacon") or soup.select("div.jobsearch-ResultsList > div")

        for card in job_cards:
            try:
                title_el = card.select_one("h2.jobTitle a, h2 a, a.jcs-JobTitle")
                company_el = card.select_one("span.companyName, span[data-testid='company-name']")
                location_el = card.select_one("div.companyLocation, div[data-testid='text-location']")
                salary_el = card.select_one("div.salary-snippet-container, div.metadata.salary-snippet-container")

                if not title_el:
                    continue

                title = title_el.get_text(strip=True)
                href = title_el.get("href", "")
                if href and not href.startswith("http"):
                    href = f"{self.base_url}{href}"

                job = {
                    "title": title,
                    "company": company_el.get_text(strip=True) if company_el else "Unknown",
                    "location": location_el.get_text(strip=True) if location_el else "",
                    "url": href,
                    "source": self.source_name,
                    "external_id": self._make_id(href),
                    "remote": "remote" in (location_el.get_text(strip=True) if location_el else "").lower(),
                    "salary_text": salary_el.get_text(strip=True) if salary_el else None,
                    "posted_date": datetime.now().isoformat(),
                }
                jobs.append(job)
            except Exception as e:
                logger.debug(f"[indeed] Failed to parse card: {e}")
                continue

        return jobs


class RemoteOKScraper(BaseScraper):
    """Scrape RemoteOK - has a nice JSON API."""

    source_name = "remoteok"
    base_url = "https://remoteok.com"
    rate_limit_seconds = 5

    def scrape(self) -> list[dict]:
        """RemoteOK has a JSON API at /api."""
        jobs = []
        # Search with key terms
        search_terms = ["cloud engineer", "systems engineer", "devops", "sysadmin", "infrastructure"]

        for term in search_terms:
            tag = term.replace(" ", "-")
            url = f"{self.base_url}/api?tag={tag}"
            resp = self._get(url)
            if not resp:
                continue

            try:
                data = resp.json()
                # First item is metadata, skip it
                for item in data[1:] if len(data) > 1 else []:
                    raw_url = item.get("url", "")
                    if raw_url.startswith("http"):
                        job_url = raw_url
                    else:
                        job_url = f"{self.base_url}{raw_url}"
                    job = {
                        "title": item.get("position", ""),
                        "company": item.get("company", "Unknown"),
                        "location": "Remote",
                        "remote": True,
                        "url": job_url,
                        "source": self.source_name,
                        "external_id": str(item.get("id", "")),
                        "description": item.get("description", ""),
                        "salary_text": item.get("salary", ""),
                        "posted_date": item.get("date", ""),
                    }
                    # Parse salary if available
                    if item.get("salary_min"):
                        job["salary_min"] = item["salary_min"]
                    if item.get("salary_max"):
                        job["salary_max"] = item["salary_max"]
                    jobs.append(job)
            except (ValueError, KeyError) as e:
                logger.error(f"[remoteok] Failed to parse response: {e}")

        logger.info(f"[remoteok] Scraped {len(jobs)} jobs")
        return jobs


class WeWorkRemotelyScraper(BaseScraper):
    """Scrape We Work Remotely."""

    source_name = "weworkremotely"
    base_url = "https://weworkremotely.com"
    rate_limit_seconds = 4

    def scrape(self) -> list[dict]:
        """Scrape DevOps/SysAdmin and other relevant categories."""
        jobs = []
        # Categories relevant to target roles
        categories = [
            "remote-devops-sysadmin-jobs",
            "remote-full-stack-programming-jobs",
        ]

        for category in categories:
            url = f"{self.base_url}/categories/{category}"
            resp = self._get(url)
            if not resp:
                continue

            soup = BeautifulSoup(resp.text, "html.parser")
            listings = soup.select("li.feature, li.new") or soup.select("section.jobs article li")

            for listing in listings:
                try:
                    link = listing.select_one("a")
                    if not link:
                        continue
                    href = link.get("href", "")
                    if not href or "/jobs/" not in href:
                        continue
                    if not href.startswith("http"):
                        href = f"{self.base_url}{href}"

                    company_el = listing.select_one("span.company")
                    title_el = listing.select_one("span.title")

                    job = {
                        "title": title_el.get_text(strip=True) if title_el else link.get_text(strip=True),
                        "company": company_el.get_text(strip=True) if company_el else "Unknown",
                        "location": "Remote",
                        "remote": True,
                        "url": href,
                        "source": self.source_name,
                        "external_id": self._make_id(href),
                        "posted_date": datetime.now().isoformat(),
                    }
                    jobs.append(job)
                except Exception as e:
                    logger.debug(f"[weworkremotely] Parse error: {e}")

        logger.info(f"[weworkremotely] Scraped {len(jobs)} jobs")
        return jobs


class LinkedInScraper(BaseScraper):
    """
    LinkedIn scraper - free tier approach.
    Uses the public job search (no login required for basic results).
    Very conservative rate limiting to avoid bans.
    """

    source_name = "linkedin"
    base_url = "https://www.linkedin.com"
    rate_limit_seconds = 10  # Very conservative

    def scrape(self) -> list[dict]:
        jobs = []
        location = self.search["location"]

        for title in self.get_search_titles()[:3]:  # Very limited to avoid blocks
            results = self._search(title, location)
            jobs.extend(results)

        logger.info(f"[linkedin] Scraped {len(jobs)} jobs")
        return jobs

    def _search(self, title: str, location: dict) -> list[dict]:
        """Search LinkedIn public job listings."""
        params = {
            "keywords": title,
            "location": f"{location['city']}, {location['state']}",
            "f_TPR": "r604800",  # Past week
            "f_WT": "2",  # Remote
            "position": 1,
            "pageNum": 0,
        }
        url = f"{self.base_url}/jobs/search"
        resp = self._get(url, params=params)
        if not resp:
            return []

        return self._parse(resp.text)

    def _parse(self, html: str) -> list[dict]:
        """Parse LinkedIn job search results."""
        soup = BeautifulSoup(html, "html.parser")
        jobs = []

        cards = soup.select("div.base-card") or soup.select("li.jobs-search-results__list-item")

        for card in cards:
            try:
                title_el = card.select_one("h3.base-search-card__title, h3")
                company_el = card.select_one("h4.base-search-card__subtitle, a.hidden-nested-link")
                location_el = card.select_one("span.job-search-card__location")
                link_el = card.select_one("a.base-card__full-link, a")

                if not title_el or not link_el:
                    continue

                href = link_el.get("href", "")
                job = {
                    "title": title_el.get_text(strip=True),
                    "company": company_el.get_text(strip=True) if company_el else "Unknown",
                    "location": location_el.get_text(strip=True) if location_el else "",
                    "remote": "remote" in (location_el.get_text(strip=True) if location_el else "").lower(),
                    "url": href.split("?")[0] if href else "",  # Clean tracking params
                    "source": self.source_name,
                    "external_id": self._make_id(href),
                    "posted_date": datetime.now().isoformat(),
                }
                jobs.append(job)
            except Exception as e:
                logger.debug(f"[linkedin] Parse error: {e}")

        return jobs


class GlassdoorScraper(BaseScraper):
    """Scrape Glassdoor job listings."""

    source_name = "glassdoor"
    base_url = "https://www.glassdoor.com"
    rate_limit_seconds = 8  # Glassdoor is aggressive about blocking

    def scrape(self) -> list[dict]:
        jobs = []
        location = self.search["location"]

        for title in self.get_search_titles()[:4]:
            results = self._search(title, location)
            jobs.extend(results)

        logger.info(f"[glassdoor] Scraped {len(jobs)} jobs")
        return jobs

    def _search(self, title: str, location: dict) -> list[dict]:
        """Search Glassdoor."""
        params = {
            "sc.keyword": title,
            "locT": "C",
            "locKeyword": f"{location['city']}, {location['state']}",
            "fromAge": 7,
            "sort.sortType": "date",
        }
        url = f"{self.base_url}/Job/jobs.htm"
        resp = self._get(url, params=params)
        if not resp:
            return []

        return self._parse(resp.text)

    def _parse(self, html: str) -> list[dict]:
        """Parse Glassdoor results."""
        soup = BeautifulSoup(html, "html.parser")
        jobs = []

        cards = soup.select("li.react-job-listing") or soup.select("li[data-jobid]")

        for card in cards:
            try:
                title_el = card.select_one("a.job-title, a[data-normalize-job-title]")
                company_el = card.select_one("div.job-employer, a.employer-name")
                location_el = card.select_one("span.loc, span.job-location")
                salary_el = card.select_one("span.salary-estimate, div.salary-estimate")

                if not title_el:
                    continue

                href = title_el.get("href", "")
                if href and not href.startswith("http"):
                    href = f"{self.base_url}{href}"

                job = {
                    "title": title_el.get_text(strip=True),
                    "company": company_el.get_text(strip=True) if company_el else "Unknown",
                    "location": location_el.get_text(strip=True) if location_el else "",
                    "url": href,
                    "source": self.source_name,
                    "external_id": self._make_id(href),
                    "salary_text": salary_el.get_text(strip=True) if salary_el else None,
                    "posted_date": datetime.now().isoformat(),
                    "remote": "remote" in (location_el.get_text(strip=True) if location_el else "").lower(),
                }
                jobs.append(job)
            except Exception as e:
                logger.debug(f"[glassdoor] Parse error: {e}")

        return jobs


# Registry of all available scrapers
SCRAPERS = {
    "indeed": IndeedScraper,
    "linkedin": LinkedInScraper,
    "glassdoor": GlassdoorScraper,
    "remote_ok": RemoteOKScraper,
    "we_work_remotely": WeWorkRemotelyScraper,
}
