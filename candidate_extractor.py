
import json
import os
import re
import requests

from resume_parser import extract_text_from_pdf
from skill_evidence import build_resume_grounding


OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:1.7b")


def check_ollama_service() -> dict:
    """Diagnose local Ollama service availability and loaded models."""
    url = f"{OLLAMA_URL.rstrip('/')}/api/tags"
    try:
        resp = requests.get(url, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            return {
                "available": True,
                "models": models,
                "model_available": any(OLLAMA_MODEL in m for m in models),
            }
        return {"available": False, "error": f"Ollama HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        return {"available": False, "error": str(exc)}


def _clean_job_title_and_location(title: str, default_location: str = None) -> tuple[str, str]:
    """Separate location text mistakenly merged into job title."""
    if not title:
        return title, default_location
    # e.g., "Project Engineer – Generative AI Pune, India" -> ("Project Engineer – Generative AI", "Pune, India")
    match = re.search(
        r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?,\s*"
        r"(?:India|United States|USA|UK|United Kingdom|Canada|Australia|Germany|France|Singapore))$",
        title.strip(),
    )
    if match:
        loc = match.group(1).strip()
        cleaned_title = title[:match.start()].strip(" –-|,")
        return cleaned_title, loc
    return title.strip(), default_location


def validate_candidate_profile(profile):
    """Validate the extractor's outer structure, fix project/employment misclassifications, and normalize fields."""
    if not isinstance(profile, dict):
        raise ValueError("The extracted profile must be a JSON object.")
    defaults = {
        "full_name": None,
        "location": None,
        "professional_summary": None,
        "work_experience": [],
        "internships": [],
        "technical_skills": {},
        "projects": [],
        "education": [],
        "certifications": [],
        "achievements": [],
        "inferred_skills": [],
    }
    validated = {**defaults, **profile}
    for field in ("full_name", "location", "professional_summary"):
        if validated[field] is not None and not isinstance(validated[field], str):
            validated[field] = None
    for field in ("work_experience", "internships", "projects", "education", "certifications", "achievements"):
        if not isinstance(validated[field], list):
            raise ValueError(f"Extracted profile field '{field}' must be a list.")
    if not isinstance(validated["technical_skills"], dict):
        raise ValueError("Extracted profile field 'technical_skills' must be an object.")
    validated["technical_skills"] = {
        str(category): [str(skill) for skill in skills if isinstance(skill, str)]
        for category, skills in validated["technical_skills"].items()
        if isinstance(skills, list)
    }
    for field in ("work_experience", "projects", "education"):
        validated[field] = [item for item in validated[field] if isinstance(item, dict)]

    # Clean work experience and separate projects misclassified as work experience
    cleaned_work = []
    internships = list(validated["internships"])
    projects = list(validated["projects"])
    existing_project_names = {str(p.get("project_name") or "").lower() for p in projects}

    for item in validated["work_experience"]:
        for field in ("company", "job_title", "start_date", "end_date"):
            if item.get(field) is not None and not isinstance(item[field], str):
                item[field] = None
        responsibilities = item.get("responsibilities", [])
        item["responsibilities"] = [value for value in responsibilities if isinstance(value, str)] \
            if isinstance(responsibilities, list) else []

        company = str(item.get("company") or "").strip()
        title = str(item.get("job_title") or "").strip()

        # Separate location from job title if present
        clean_title, loc = _clean_job_title_and_location(title, validated.get("location"))
        if title:
            item["job_title"] = clean_title
        if loc and not validated.get("location"):
            validated["location"] = loc

        # Detect personal/academic projects mistakenly placed into work experience
        is_unknown_company = not company or company.lower() in {"unknown", "n/a", "none", "self", "personal", "projects", "academic"}
        title_is_project = (
            title.lower() in existing_project_names
            or any(term in title.lower() for term in [
                "portfolio", "academic", "capstone", "forecasting", "google earth engine", "hunter"
            ])
        )
        is_internship = bool(re.search(r"\b(?:intern|internship|trainee)\b", f"{title} {company}", re.I))

        if is_internship:
            item["employment_type"] = "internship"
            internships.append(item)
        elif is_unknown_company and title_is_project:
            # Reclassify as project if not already present in projects
            if title.lower() not in existing_project_names:
                projects.append({
                    "project_name": title,
                    "technologies_used": [],
                    "description": " ".join(item.get("responsibilities", [])),
                })
                existing_project_names.add(title.lower())
        else:
            cleaned_work.append(item)

    validated["work_experience"] = cleaned_work
    validated["internships"] = internships
    validated["projects"] = projects

    for item in validated["projects"]:
        for field in ("project_name", "description"):
            if item.get(field) is not None and not isinstance(item[field], str):
                item[field] = None
        technologies = item.get("technologies_used", [])
        item["technologies_used"] = [value for value in technologies if isinstance(value, str)] \
            if isinstance(technologies, list) else []

    for item in validated["education"]:
        for field in ("institution", "degree", "graduation_year", "cgpa"):
            if item.get(field) is not None and not isinstance(item[field], str):
                item[field] = None
        # Handle graduation year range if given as e.g. "2021 – 2025"
        year = str(item.get("graduation_year") or "")
        range_match = re.search(r"\b(20\d\d)\s*[-–]\s*(20\d\d)\b", year)
        if range_match:
            item["start_year"] = range_match.group(1)
            item["graduation_year"] = range_match.group(2)
        elif re.search(r"\b(20\d\d)\b", year):
            item["graduation_year"] = re.search(r"\b(20\d\d)\b", year).group(1)

    for field in ("certifications", "achievements", "inferred_skills"):
        validated[field] = [value for value in validated[field] if isinstance(value, str)]

    return validated


def extract_candidate_profile(resume_text):

    prompt = f"""
You are a resume information extraction assistant.

Analyze the resume and extract candidate information.

Return these fields:

1. Full name
2. Location
3. Professional summary
4. Work experience (EMPLOYMENT ONLY. Do NOT include personal, academic, or portfolio projects here):
   - Company (must be an actual employer/organization)
   - Job title (clean job title without location text)
   - Start date
   - End date
   - Responsibilities
5. Internships (keep separate from employment; include only explicit internships or trainee roles):
   - Organization
   - Role
   - Start date
   - End date
   - Responsibilities
6. Technical skills grouped by category.
7. Projects (personal, academic, open-source projects):
   - Project name
   - Technologies used
   - Description
8. Education:
   - Institution
   - Degree
   - Graduation year (use the completion/graduation year, e.g. 2025 if 2021-2025)
   - CGPA, if available
9. Certifications
10. Achievements

IMPORTANT RULES:

- Extract only information supported by the resume.
- Do not invent skills, experience or qualifications.
- Do not classify personal or academic projects as employment/work experience.
- Do not calculate or guess total years of experience.
- Do not assign proficiency scores to skills.
- Use null when information is unavailable.
- Return only valid JSON.

Use this exact structure:

{{
    "full_name": null,
    "location": null,
    "professional_summary": null,
    "work_experience": [],
    "internships": [],
    "technical_skills": {{}},
    "projects": [],
    "education": [],
    "certifications": [],
    "achievements": []
}}

RESUME:
{resume_text}
"""

    response = requests.post(
        f"{OLLAMA_URL.rstrip('/')}/api/generate",
        json={
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "format": "json",
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0
            }
        },
        timeout=180
    )

    response.raise_for_status()

    result = response.json()

    profile = validate_candidate_profile(json.loads(result["response"]))
    profile["resume_grounding"] = build_resume_grounding(profile, resume_text)
    return profile


if __name__ == "__main__":

    resume_text = extract_text_from_pdf("resume.pdf")

    print("Analyzing candidate resume...")

    candidate = extract_candidate_profile(resume_text)

    # Save extracted profile
    with open("candidate_profile.json", "w", encoding="utf-8") as file:
        json.dump(candidate, file, indent=4, ensure_ascii=False)

    print("\nCandidate profile saved successfully!")
    print("File: candidate_profile.json")
