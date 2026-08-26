"""
Job Hunter - Match scoring engine
Scores jobs based on how well they match the target criteria.
"""
import re
import yaml
from pathlib import Path


def load_config():
    """Load config.yaml."""
    config_path = Path(__file__).parent / "config.yaml"
    with open(config_path) as f:
        return yaml.safe_load(f)


def score_job(job: dict, config: dict = None) -> int:
    """
    Score a job posting 0-100 based on match quality.
    
    Scoring breakdown:
    - Title match: 0-35 points
    - Keywords in description: 0-25 points
    - Remote/location match: 0-20 points
    - Seniority level: 0-10 points
    - Negative signals: -10 to 0 points
    """
    if config is None:
        config = load_config()

    score = 0
    title = (job.get("title") or "").lower()
    description = (job.get("description") or "").lower()
    location = (job.get("location") or "").lower()
    combined = f"{title} {description} {location}"

    search = config["search"]

    # --- Title match (0-35) ---
    title_score = 0
    for target_title in search["titles"]:
        target_lower = target_title.lower()
        # Exact or near-exact title match
        if target_lower in title:
            title_score = 35
            break
        # Partial match (e.g., "cloud engineer" matches "senior cloud infrastructure engineer")
        words = target_lower.split()
        matched_words = sum(1 for w in words if w in title)
        ratio = matched_words / len(words) if words else 0
        title_score = max(title_score, int(ratio * 30))
    score += title_score

    # --- Keywords in description (0-25) ---
    if description:
        keyword_hits = 0
        for keyword in search["keywords"]:
            if keyword.lower() in combined:
                keyword_hits += 1
        keyword_ratio = min(keyword_hits / max(len(search["keywords"]), 1), 1.0)
        score += int(keyword_ratio * 25)

    # --- Remote / Location (0-20) ---
    is_remote = job.get("remote", False)
    if not is_remote:
        remote_keywords = ["remote", "work from home", "wfh", "anywhere"]
        is_remote = any(kw in combined for kw in remote_keywords)

    if is_remote:
        score += 20
    else:
        # Check if location is near target
        target_location = search["location"]
        location_keywords = [
            target_location["city"].lower(),
            target_location["state"].lower(),
            target_location["zip"],
            "atlanta",
            "marietta",
            "kennesaw",
            "dallas, ga",
            "georgia",
        ]
        if any(loc in location for loc in location_keywords):
            score += 15
        elif "hybrid" in combined:
            score += 10

    # --- Seniority (0-10) ---
    senior_keywords = ["senior", "sr.", "sr ", "lead", "principal", "staff"]
    if any(kw in title for kw in senior_keywords):
        score += 10
    elif any(kw in title for kw in ["mid", "ii", "iii"]):
        score += 5

    # --- Negative signals (-10 to 0) ---
    for exclude in search.get("exclude", []):
        if exclude.lower() in combined:
            score -= 5

    # Clamp to 0-100
    return max(0, min(100, score))


def classify_job(score: int) -> str:
    """Classify job match quality."""
    if score >= 80:
        return "excellent"
    elif score >= 60:
        return "good"
    elif score >= 40:
        return "fair"
    else:
        return "poor"


def extract_salary(text: str) -> dict:
    """Try to extract salary info from job text."""
    if not text:
        return {}

    result = {}
    # Match patterns like $120,000 - $150,000 or $120K-$150K
    patterns = [
        r'\$\s*([\d,]+)\s*[-–to]+\s*\$?\s*([\d,]+)',
        r'\$([\d,]+)k?\s*[-–to]+\s*\$?([\d,]+)k',
        r'([\d,]+)\s*[-–to]+\s*([\d,]+)\s*(?:per year|annually|/yr)',
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            low = int(match.group(1).replace(",", ""))
            high = int(match.group(2).replace(",", ""))
            # Handle K notation
            if low < 1000:
                low *= 1000
            if high < 1000:
                high *= 1000
            result["salary_min"] = low
            result["salary_max"] = high
            result["salary_text"] = match.group(0)
            break

    return result


if __name__ == "__main__":
    # Test scoring
    test_job = {
        "title": "Senior Cloud Engineer",
        "description": "We need someone with AWS, Terraform, and Windows Server experience to manage our cloud infrastructure.",
        "location": "Remote",
        "remote": True,
    }
    config = load_config()
    s = score_job(test_job, config)
    print(f"Test job score: {s}/100 ({classify_job(s)})")
