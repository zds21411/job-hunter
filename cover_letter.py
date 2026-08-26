"""
Job Hunter - Cover letter generator
Generates customized cover letters based on resume + job description.
"""
import re
from pathlib import Path
from datetime import datetime


def load_resume(resume_path: str = None) -> str:
    """Load resume text."""
    if resume_path is None:
        resume_path = Path(__file__).parent / "resume.txt"
    return Path(resume_path).read_text(encoding="utf-8")


def extract_key_requirements(description: str) -> list[str]:
    """Extract key requirements/skills from a job description."""
    if not description:
        return []

    # Common requirement patterns
    requirements = []
    lines = description.split("\n")

    in_requirements = False
    for line in lines:
        line = line.strip()
        # Detect requirement sections
        if re.match(r"(requirements|qualifications|what you.ll need|must have|skills)", line, re.IGNORECASE):
            in_requirements = True
            continue
        if in_requirements and line.startswith(("•", "-", "*", "·")):
            requirements.append(line.lstrip("•-*· "))
        elif in_requirements and not line:
            in_requirements = False

    # Also look for standalone skill mentions
    skill_patterns = [
        r"(?:experience with|proficiency in|knowledge of|expertise in)\s+(.+?)(?:\.|,|$)",
        r"(\d+\+?\s+years?\s+(?:of\s+)?experience\s+(?:in|with)\s+.+?)(?:\.|,|$)",
    ]
    for pattern in skill_patterns:
        matches = re.findall(pattern, description, re.IGNORECASE)
        requirements.extend(matches[:5])

    return requirements[:10]


def match_skills_to_resume(requirements: list[str], resume: str) -> list[dict]:
    """Find which requirements match the resume."""
    resume_lower = resume.lower()
    matches = []

    # Key skill mappings from the resume
    # Key skill mappings - customize these to match your resume
    skill_evidence = {
        "aws": "Led enterprise-scale migrations to AWS, designed landing-zone infrastructure including VPCs, subnets, security groups, multi-account architecture",
        "terraform": "Implemented Infrastructure-as-Code with Terraform for repeatable, version-controlled deployments",
        "cloudformation": "Implemented Infrastructure-as-Code with Terraform and CloudFormation",
        "windows server": "Deep expertise in Windows Server environments (2003-2022)",
        "active directory": "Managed Active Directory environments, Group Policy, DNS/DHCP",
        "powershell": "Built custom PowerShell automation tooling for validation and infrastructure management",
        "vmware": "Administered redundant VMware HA clusters (200+ VMs) across multiple datacenters",
        "hyper-v": "Experience with Hyper-V virtualization",
        "sql server": "Executed SQL Server migrations including AlwaysOn Availability Groups, performance tuning",
        "migration": "Led enterprise-scale VMware-to-AWS migrations for multi-tenant platforms",
        "cloud": "13+ years designing, migrating, and operating enterprise infrastructure",
        "networking": "Network design and implementation across Cisco, Meraki, Ubiquiti, Fortinet, SonicWALL",
        "security": "Firewalls, VPNs, Security groups, endpoint protection, backup & DR strategies",
        "devops": "Jenkins, GitLab CI/CD, Infrastructure-as-Code practices",
        "linux": "Infrastructure management across mixed environments",
        "office 365": "Deployed Azure AD/Exchange hybrid + Intune/Autopilot",
        "azure": "Azure AD Hybrid, Intune/Autopilot deployment",
        "infrastructure": "13+ years designing, migrating, and operating enterprise infrastructure",
        "team lead": "Led engineering teams; coordinated support, maintenance, and project delivery",
    }

    for req in requirements:
        req_lower = req.lower()
        matched = False
        for skill, evidence in skill_evidence.items():
            if skill in req_lower:
                matches.append({"requirement": req, "evidence": evidence, "matched": True})
                matched = True
                break
        if not matched:
            matches.append({"requirement": req, "evidence": None, "matched": False})

    return matches


def generate_cover_letter(job: dict, resume_text: str = None) -> str:
    """
    Generate a cover letter for a specific job posting.
    
    This creates a solid template-based letter. For AI-enhanced generation,
    you could plug in an LLM API call here later.
    """
    if resume_text is None:
        resume_text = load_resume()

    title = job.get("title", "the position")
    company = job.get("company", "your company")
    description = job.get("description", "")

    # Extract and match requirements
    requirements = extract_key_requirements(description)
    skill_matches = match_skills_to_resume(requirements, resume_text)
    matched_skills = [m for m in skill_matches if m["matched"]]

    # Build the experience highlights section
    highlights = []
    # Default highlights (customize these based on your resume)
    if not matched_skills:
        highlights = [
            "  • Led enterprise-scale infrastructure migrations, managing compute, database, networking, and storage tiers with minimal downtime",
            "  • Designed cloud landing-zone infrastructure including VPCs, multi-account architecture, and IAM policies for production workloads",
            "  • Built automation tooling for migration validation, significantly reducing manual effort and risk",
            "  • Administered high-availability virtualization clusters ensuring continuous platform availability",
        ]

    # Determine focus area from title
    focus = "infrastructure and cloud engineering"
    title_lower = title.lower()
    if "cloud" in title_lower:
        focus = "cloud engineering and migration"
    elif "network" in title_lower:
        focus = "network engineering and infrastructure"
    elif "system" in title_lower or "sysadmin" in title_lower:
        focus = "systems engineering and administration"
    elif "devops" in title_lower:
        focus = "DevOps and infrastructure automation"

    today = datetime.now().strftime("%B %d, %Y")

    # Extract name/contact from resume (first few lines)
    resume_lines = resume_text.strip().split("\n")
    name = resume_lines[0].strip() if resume_lines else "Your Name"
    # Try to find phone/email in first 5 lines
    contact_lines = []
    for line in resume_lines[1:5]:
        line = line.strip()
        if line and not line.startswith("="):
            contact_lines.append(line)

    letter = f"""{today}

Dear Hiring Manager,

I am writing to express my strong interest in the {title} position at {company}. With over 13 years of experience in {focus}, I am confident I can make an immediate and meaningful contribution to your team.

Key accomplishments from my recent experience include:

{chr(10).join(highlights)}

My background combines deep technical expertise across cloud platforms, virtualization, networking, and automation with proven leadership experience managing engineering teams and delivering complex projects on time.

I am particularly drawn to this opportunity because it aligns with my passion for building reliable, scalable infrastructure and my commitment to continuous improvement. I thrive in environments that value both technical excellence and collaborative problem-solving.

I would welcome the opportunity to discuss how my experience can benefit {company}. I am available at your convenience for a conversation.

Best regards,
{name}
{chr(10).join(contact_lines)}
"""

    return letter


if __name__ == "__main__":
    # Test with a sample job
    test_job = {
        "title": "Senior Cloud Engineer",
        "company": "Acme Corp",
        "description": """
        Requirements:
        • 5+ years experience with AWS services (EC2, RDS, S3, VPC)
        • Experience with Terraform or CloudFormation
        • Strong Windows Server and Active Directory skills
        • PowerShell scripting experience
        • Experience with CI/CD pipelines
        """,
    }
    letter = generate_cover_letter(test_job)
    print(letter)
