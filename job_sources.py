"""Adapters for permitted public job feeds."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
import logging
from pathlib import Path
import re
import time
import os

import requests

from skill_validator import SKILL_TAXONOMY, validate_skills


LOGGER = logging.getLogger(__name__)
HIMALAYAS_SEARCH_URL = "https://himalayas.app/jobs/api/search"
REMOTIVE_JOBS_URL = "https://remotive.com/api/remote-jobs"
ARBEITNOW_JOBS_URL = "https://www.arbeitnow.com/api/job-board-api"
JOBICY_JOBS_URL = "https://jobicy.com/api/jobs"
REQUEST_TIMEOUT_SECONDS = 10
SOURCE_CACHE_DIR = Path(__file__).resolve().parent / ".job_source_cache"
DEFAULT_OFFICIAL_ATS_BOARDS = [
    {"provider": "greenhouse", "board": "canonical", "company": "Canonical"},
    {"provider": "ashby", "board": "supabase", "company": "Supabase"},
    {"provider": "lever", "board": "smart-working-solutions", "company": "Smart Working Solutions"},
]


class JobSourceError(RuntimeError):
    """A configured public job source could not provide valid results."""


def generate_search_queries(candidate, preferences, limit=6):
    """Build a bounded, deterministic query set from profile evidence."""
    configured = [str(role).strip() for role in preferences.get("target_roles", []) if str(role).strip()]
    text = json.dumps(candidate or {}, ensure_ascii=False).lower()
    queries = []
    def add(value):
        value = re.sub(r"\s+", " ", value).strip()
        if value and value.lower() not in {item.lower() for item in queries} and len(queries) < limit:
            queries.append(value)
    for role in configured:
        if re.search(r"\b(engineer|developer|scientist|programmer|architect)\b", role, re.I):
            add(role)
    if re.search(r"\bpython\b", text):
        add("Python Developer")
        add("Backend Developer")
    if re.search(r"\b(generative ai|llm|large language model|agentic ai)\b", text):
        add("Generative AI Engineer")
        add("LLM Engineer")
    if re.search(r"\b(engineer|software development|backend)\b", text):
        add("Junior Software Engineer")
        add("Associate Software Engineer")
    return queries or configured[:limit]


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        if data.strip():
            self.parts.append(data.strip())


def html_to_text(value):
    parser = _TextExtractor()
    parser.feed(value or "")
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def _experience_years(description):
    requirement = extract_experience_requirement(description)
    return requirement["minimum"], requirement["maximum"]


def extract_experience_requirement(description):
    """Extract a role-specific experience constraint and its strength."""
    text = re.sub(r"\s+", " ", html_to_text(description)).strip()
    number = r"(?P<value>\d+(?:\.\d+)?)"
    unit = r"(?:years?|yrs?)"
    patterns = [
        # Experience: 5+ yrs / Years of experience: 5 years
        re.compile(rf"(?:experience|years?\s+of\s+experience)\s*[:\-]\s*(?P<operator>at\s+least\s+|minimum\s+|min\.?\s*)?{number}\s*(?P<plus>\+)?\s*(?:to|[-–])\s*(?P<upper>\d+(?:\.\d+)?)\s*{unit}|(?:experience|years?\s+of\s+experience)\s*[:\-]\s*(?P<operator_single>at\s+least\s+|minimum\s+|min\.?\s*)?(?P<value_single>\d+(?:\.\d+)?)\s*(?P<plus_single>\+)?\s*{unit}", re.IGNORECASE),
        # Minimum 5–8 years, at least 5 years, 5+ years of experience
        re.compile(rf"(?:(?P<prefix>minimum|min\.?|maximum|max\.?|at\s+least|required|preferred|desired|up\s+to)\s+)?{number}\s*(?P<plus>\+)?\s*(?:(?:to|[-–])\s*(?P<upper>\d+(?:\.\d+)?)\s*)?{unit}(?:\s+(?:of\s+)?(?:professional\s+)?experience)?", re.IGNORECASE),
    ]
    for pattern in patterns:
        for match in pattern.finditer(text):
            start = max(0, match.start() - 100)
            end = min(len(text), match.end() + 100)
            context = text[start:end].lower()
            # Ignore statements about the employer's tenure or company size.
            if re.search(r"\b(?:company|organization|business|industry|we have achieved|headquartered|years in business)\b", text[max(0, match.start()-75):match.start()].lower()):
                continue
            value = float(match.groupdict().get("value") or match.groupdict().get("value_single"))
            upper = match.groupdict().get("upper")
            upper_value = float(upper) if upper else None
            preferred = bool(re.search(r"\b(preferred|desirable|desired|nice to have|good to have|bonus|a plus|plus)\b", context))
            prefix = (match.groupdict().get("prefix") or match.groupdict().get("operator") or match.groupdict().get("operator_single") or "").lower()
            plus = match.groupdict().get("plus") or match.groupdict().get("plus_single")
            if re.search(r"\b(?:up\s+to|maximum|max\.?)\b", prefix):
                return {"minimum": None, "maximum": value, "kind": "maximum", "preferred": preferred}
            if upper_value is not None:
                return {"minimum": value, "maximum": upper_value, "kind": "range", "preferred": preferred}
            return {"minimum": value, "maximum": None, "kind": "preferred_minimum" if preferred else "minimum", "preferred": preferred, "plus": bool(plus)}
    return {"minimum": None, "maximum": None, "kind": "unspecified", "preferred": False}


def extract_skill_requirements(description):
    """Classify mentioned taxonomy skills as required, preferred, or other."""
    text = html_to_text(description or "")
    lowered = text.lower()
    required, preferred = set(), set()
    all_skills = set(validate_skills(text, []))
    section_markers = re.compile(
        r"\b(mandatory\s+skills|required\s+skills|must[- ]have|must\s+haves|what\s+we(?:'|’)re\s+looking\s+for|what\s+we\s+are\s+looking\s+for(?:\s+in\s+you)?|"
        r"nice[- ]to[- ]have(?=\s*[:\-])|good[- ]to[- ]have(?=\s*[:\-])|optional(?=\s*[:\-])|bonus\s+points(?=\s*[:\-])|preferred(?:\s+(?:skills|experience|qualifications|requirements))?|"
        r"responsibilities|what\s+you(?:'|’)ll\s+do|benefits|perks)\b\s*[:\-]?",
        re.I,
    )
    section_matches = list(section_markers.finditer(lowered))
    cues = {
        "required": re.compile(r"\b(mandatory|required|must[- ]?(?:\s+have)?|essential|is\s+a\s+must|primary\s+language|core\s+language)\b", re.I),
        "preferred": re.compile(r"\b(preferred|desirable|desired|nice[- ]to[- ]have|good[- ]to[- ]have|bonus|a\s+plus|plus)\b", re.I),
    }
    for canonical, aliases in SKILL_TAXONOMY.items():
        occurrences = []
        for alias in aliases:
            for match in re.finditer(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", lowered):
                left = max(0, match.start() - 65)
                right = min(len(lowered), match.end() + 65)
                context = lowered[left:right]
                local_skill_position = match.start() - left
                previous_sections = [section for section in section_matches if section.start() <= match.start()]
                active_section = previous_sections[-1].group(1).lower() if previous_sections else ""
                section_is_required = active_section.startswith(("mandatory", "required", "must", "what we"))
                section_is_preferred = active_section.startswith(("nice", "good", "optional", "bonus", "preferred"))
                skill_end = match.end() - left
                after = context[skill_end:min(len(context), skill_end + 65)]
                before = context[max(0, local_skill_position - 40):local_skill_position]
                required_after = next(iter(cues["required"].finditer(after)), None)
                preferred_after = next(iter(cues["preferred"].finditer(after)), None)
                after_kind = None
                if required_after and preferred_after:
                    after_kind = "required" if required_after.start() <= preferred_after.start() else "preferred"
                elif required_after:
                    after_kind = "required"
                elif preferred_after:
                    after_kind = "preferred"
                before_kind = "required" if cues["required"].search(before) else "preferred" if cues["preferred"].search(before) else None
                # An explicit qualifier after the skill belongs to that skill/list; an earlier clause cannot override it.
                cue_kind = after_kind or before_kind
                is_required = section_is_required or (cue_kind == "required")
                is_preferred = section_is_preferred or (cue_kind == "preferred")
                if section_is_required:
                    is_preferred = False
                elif section_is_preferred:
                    is_required = False
                if re.search(r"\b(?:possibly|ideally|optionally)\b", context):
                    is_preferred = True
                    is_required = False
                occurrences.append((is_required, is_preferred))
        if occurrences:
            if any(item[0] for item in occurrences):
                required.add(canonical)
            elif any(item[1] for item in occurrences):
                preferred.add(canonical)
    preferred -= required
    all_skills |= required | preferred
    other = all_skills - required - preferred
    return {
        "required": sorted(required),
        "preferred": sorted(preferred),
        "other": sorted(other),
    }


def _professional_skill_expectations(description):
    """Return skills explicitly described as needing professional experience."""
    text = html_to_text(description or "").lower()
    professional = set()
    alternative_groups = []
    experience_cue = re.compile(
        r"\b(professional|commercial|production|strong|hands[- ]on|proven|work)\b.{0,70}\b(experience|expertise|proficiency)\b|"
        r"\b(experience|expertise)\b.{0,70}\b(professional|commercial|production|strong|hands[- ]on|proven)\b",
        re.I,
    )
    for canonical, aliases in SKILL_TAXONOMY.items():
        for alias in aliases:
            for match in re.finditer(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", text):
                context = text[max(0, match.start() - 130):min(len(text), match.end() + 90)]
                if experience_cue.search(context):
                    professional.add(canonical)

    # A phrase like "experience in Java, Node, Go ... or similar" is one
    # interchangeable technology group, not a list where every tool is mandatory.
    pattern = re.compile(
        r"(?:strong\s+)?(?:backend\s+)?(?:professional\s+)?(?:experience|expertise)\s+(?:in|with)\s+(.{1,260}?)(?:[!?]\s+|\.\s+|$)",
        re.I,
    )
    for match in pattern.finditer(text):
        clause = match.group(1)
        if not re.search(r"\bor\s+(?:similar|equivalent)\b", clause):
            continue
        group = []
        for canonical, aliases in SKILL_TAXONOMY.items():
            if any(re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", clause) for alias in aliases):
                group.append(canonical)
        if len(group) > 1:
            alternative_groups.append(sorted(set(group)))
            professional.update(group)
    unique_groups = []
    for group in alternative_groups:
        if group not in unique_groups:
            unique_groups.append(group)
    return sorted(professional), unique_groups


def extract_role_requirements(job_title, description):
    """Identify job-specific professional experience requirements from explicit text."""
    text = html_to_text(description or "")
    lowered = text.lower()
    experience = extract_experience_requirement(text)
    skill_experience_scope = None
    for sentence in re.split(r"[\n;.!?]+", text):
        if not re.search(r"\b(?:years?|yrs?)\b", sentence, re.I):
            continue
        mentioned = []
        lowered_sentence = sentence.lower()
        for canonical, aliases in SKILL_TAXONOMY.items():
            if any(re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", lowered_sentence) for alias in aliases):
                mentioned.append(canonical.lower())
        if len(set(mentioned)) == 1 and re.search(r"\bexperience\b", lowered_sentence):
            skill_experience_scope = mentioned[0]
            break
    backend_in_title = bool(re.search(r"\b(back[- ]?end|server[- ]side)\b", str(job_title or ""), re.I))
    backend_experience_phrase = bool(re.search(
        r"\b(?:professional|commercial|strong|solid|proven|production|hands[- ]on)?\s*"
        r"(?:backend|back[- ]end|server[- ]side)\s+(?:engineering|development|experience)\b|"
        r"\bexperience\s+(?:as|in|with)\b.{0,120}\b(?:backend|back[- ]end|server[- ]side)\b",
        lowered,
    ))
    backend_scope = backend_experience_phrase or (backend_in_title and experience["minimum"] is not None)
    backend_required = backend_scope and (
        experience["minimum"] is not None
        or experience["maximum"] is not None
        or backend_experience_phrase
        or bool(re.search(r"\b(?:professional|commercial|strong|production|hands[- ]on)\s+(?:backend|back[- ]end|server[- ]side)\b", lowered))
    )
    strong_backend = bool(re.search(r"\bstrong\s+(?:backend|back[- ]end|server[- ]side)\s+(?:engineering\s+|development\s+)?experience\b", lowered))
    professional_skills, alternative_groups = _professional_skill_expectations(text)
    skill_requirements = extract_skill_requirements(text)
    from jd_requirements import (
        extract_alternative_groups,
        extract_education_requirement,
        extract_jd_requirements,
    )
    structured_jd = extract_jd_requirements(job_title, text)
    structured_alternatives = extract_alternative_groups(text)
    education_requirement = extract_education_requirement(text)
    # Alternatives such as "Java, Node, Go ... or similar" describe one
    # experience option group, not a mandatory checklist of every language.
    grouped_skills = {skill.lower() for group in alternative_groups for skill in group}
    required_skills = {skill.lower() for skill in skill_requirements["required"]}
    required_skills.update(skill.lower() for skill in structured_jd["mandatory_skills"])
    required_skills.difference_update(grouped_skills - {
        skill.lower() for skill in skill_requirements["required"]
        if re.search(r"\b(?:primary|core|must|required|mandatory)\b", lowered[max(0, lowered.find(skill.lower()) - 50):lowered.find(skill.lower()) + len(skill) + 50])
    })
    return {
        "experience_scope": f"skill:{skill_experience_scope}" if skill_experience_scope else "backend" if backend_scope else "general",
        "backend_experience_required": backend_required,
        "backend_experience_level": "strong" if strong_backend else "standard",
        "professional_experience_required": bool(backend_required or re.search(r"\b(?:professional|commercial|production)\s+experience\b", lowered)),
        "professional_experience_skills": professional_skills,
        "professional_experience_skill_groups": alternative_groups,
        "required_skills": sorted(required_skills),
        "preferred_skills": sorted(
            {skill.lower(): skill for skill in skill_requirements["preferred"] + structured_jd["preferred_skills"]
             if skill.lower() not in required_skills}.values()
        ),
        "other_skills": sorted(
            {skill.lower(): skill for skill in skill_requirements["other"] + structured_jd["mentioned_skills"]
             if skill.lower() not in required_skills
             and skill.lower() not in {item.lower() for item in skill_requirements["preferred"] + structured_jd["preferred_skills"]}}.values()
        ),
        "alternative_skill_groups": structured_alternatives,
        "education_requirement": education_requirement,
        "skill_sources": {**structured_jd["skill_sources"], **{
            skill: text[max(0, text.lower().find(skill.lower()) - 45):text.lower().find(skill.lower()) + len(skill) + 65].strip()
            for skill in skill_requirements["required"] + skill_requirements["preferred"]
            if text.lower().find(skill.lower()) >= 0
        }},
    }


def normalize_himalayas_job(raw, discovered_at=None):
    """Convert a Himalayas API job to the app's stable job schema."""
    title = (raw.get("title") or "").strip()
    company = (raw.get("companyName") or "").strip()
    listing_url = (raw.get("guid") or "").strip()
    apply_url = (raw.get("applicationLink") or "").strip()
    if not (title and company and listing_url and apply_url):
        return None

    description = html_to_text(raw.get("description") or raw.get("excerpt"))
    if not description:
        description = html_to_text(raw.get("excerpt"))
    experience = extract_experience_requirement(description)
    role_requirements = extract_role_requirements(title, description)
    skills = {
        "required": role_requirements["required_skills"],
        "preferred": role_requirements["preferred_skills"],
        "other": role_requirements["other_skills"],
    }
    guid = str(raw.get("guid"))
    salary_currency = str(raw.get("currency") or "").upper() or None
    salary_period = raw.get("salaryPeriod") or "annual"
    minimum_salary_lpa = maximum_salary_lpa = None
    if salary_currency == "INR" and str(salary_period).lower() in {"annual", "yearly", "per year", "year"}:
        minimum_salary_lpa = float(raw["minSalary"]) / 100000 if raw.get("minSalary") is not None else None
        maximum_salary_lpa = float(raw["maxSalary"]) / 100000 if raw.get("maxSalary") is not None else None

    return {
        "job_id": sha256(guid.encode("utf-8")).hexdigest()[:24],
        "source_id": guid,
        "job_title": title,
        "company": company,
        "location": "Remote (India)" if "India" in (raw.get("locationRestrictions") or []) else "Remote",
        "work_mode": "Remote",
        "job_description": description,
        "required_skills": skills["required"],
        "preferred_skills": skills["preferred"],
        "other_skills": skills["other"],
        "job_skills": sorted(set(skills["required"] + skills["preferred"] + skills["other"] + role_requirements["professional_experience_skills"])),
        "minimum_experience": experience["minimum"],
        "maximum_experience": experience["maximum"],
        "experience_requirement_type": experience["kind"],
        "experience_requirement_preferred": experience["preferred"],
        "seniority": raw.get("seniority") or [],
        **role_requirements,
        "minimum_salary": raw.get("minSalary"),
        "maximum_salary": raw.get("maxSalary"),
        "salary_currency": salary_currency,
        "salary_period": salary_period,
        "minimum_salary_lpa": minimum_salary_lpa,
        "maximum_salary_lpa": maximum_salary_lpa,
        "source": "Himalayas",
        "source_url": listing_url,
        "application_url": apply_url,
        "source_records": [{"source": "Himalayas", "source_url": listing_url, "application_url": apply_url}],
        "date_discovered": discovered_at or datetime.now(timezone.utc).isoformat(),
        "date_posted": datetime.fromtimestamp(raw["pubDate"], timezone.utc).isoformat()
        if raw.get("pubDate") else None,
        "employment_type": raw.get("employmentType"),
        "location_restrictions": raw.get("locationRestrictions") or [],
        "remote_timezone_restrictions": raw.get("timezoneRestrictions") or [],
    }


def _job_id(source, source_id):
    return sha256(f"{source.lower()}:{source_id}".encode("utf-8")).hexdigest()[:24]


def normalize_public_job(source, raw, *, title, company, source_id, listing_url, description,
                         location, work_mode, employment_type=None, date_posted=None,
                         restrictions=None, seniority=None, salary_display=None,
                         minimum_salary=None, maximum_salary=None, salary_currency=None,
                         salary_period=None, application_url=None, light=False):
    """Build the shared normalized schema without inventing missing source fields."""
    title = str(title or "").strip()
    listing_url = str(listing_url or "").strip()
    if not title or not listing_url:
        return None
    clean_description = html_to_text(str(description or ""))[:12000]
    if light:
        # Defer expensive skill/requirement extraction until pipeline
        # relevance filter passes (~60 of 1186 jobs in live test).
        experience = extract_experience_requirement(clean_description)
        parsed_skills = {"required": [], "preferred": [], "other": []}
        requirements = {"professional_experience_skills": [], "required_skills": [], "preferred_skills": [], "other_skills": []}
    else:
        experience = extract_experience_requirement(clean_description)
        parsed_skills = extract_skill_requirements(clean_description)
        requirements = extract_role_requirements(title, clean_description)
    job_skills = sorted(set(
        parsed_skills["required"] + parsed_skills["preferred"] + parsed_skills["other"]
        + requirements["professional_experience_skills"]
    ))
    currency = str(salary_currency or "").upper() or None
    period = str(salary_period or "").lower() or None
    minimum_lpa = maximum_lpa = None
    if currency == "INR" and period in {"annual", "yearly", "per year", "year"}:
        minimum_lpa = float(minimum_salary) / 100000 if minimum_salary is not None else None
        maximum_lpa = float(maximum_salary) / 100000 if maximum_salary is not None else None
    source_key = str(source_id or listing_url)
    return {
        "job_id": _job_id(source, source_key),
        "source_id": source_key,
        "job_title": title,
        "company": str(company or "").strip() or None,
        "location": str(location or "").strip() or None,
        "work_mode": str(work_mode or "").strip() or None,
        "job_description": clean_description,
        "required_skills": requirements["required_skills"],
        "preferred_skills": requirements["preferred_skills"],
        "other_skills": requirements["other_skills"],
        "job_skills": job_skills,
        "minimum_experience": experience["minimum"],
        "maximum_experience": experience["maximum"],
        "experience_requirement_type": experience["kind"],
        "experience_requirement_preferred": experience["preferred"],
        **requirements,
        "minimum_salary": minimum_salary,
        "maximum_salary": maximum_salary,
        "salary_currency": currency,
        "salary_period": period,
        "salary_display": str(salary_display or "").strip() or None,
        "minimum_salary_lpa": minimum_lpa,
        "maximum_salary_lpa": maximum_lpa,
        "source": source,
        "source_url": listing_url,
        "application_url": str(application_url or "").strip() or None,
        "date_discovered": datetime.now(timezone.utc).isoformat(),
        "date_posted": date_posted,
        "employment_type": employment_type,
        "seniority": [seniority] if isinstance(seniority, str) else seniority or [],
        "location_restrictions": restrictions or [],
        "source_records": [{"source": source, "source_url": listing_url,
                            "application_url": str(application_url or "").strip() or None}],
    }


class _PublicJobsProvider:
    name = "Public provider"

    def __init__(self, session=None, cache_dir=SOURCE_CACHE_DIR):
        self.session = session or requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.last_errors = []
        self.last_cache_hit = False
        self.last_fetched_count = 0

    def _request_json(self, url, params=None):
        response = self.session.get(
            url,
            params=params or {},
            timeout=REQUEST_TIMEOUT_SECONDS,
            headers={"User-Agent": "AIJobHunter/0.1 (personal local job search)", "Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    def _cached_json(self, url, params, ttl_seconds):
        self.last_cache_hit = False
        cache_path = None
        if self.cache_dir is not None:
            cache_key = sha256(f"{url}?{sorted((params or {}).items())}".encode("utf-8")).hexdigest()
            cache_path = self.cache_dir / f"{self.name.lower()}-{cache_key}.json"
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if time.time() - float(cached.get("fetched_at", 0)) < ttl_seconds:
                    self.last_cache_hit = True
                    return cached["payload"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        payload = self._request_json(url, params)
        if cache_path is not None:
            try:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                temporary = cache_path.with_suffix(".tmp")
                temporary.write_text(json.dumps({"fetched_at": time.time(), "payload": payload}), encoding="utf-8")
                temporary.replace(cache_path)
            except OSError as exc:
                LOGGER.warning("Could not cache %s response (%s)", self.name, type(exc).__name__)
        return payload



def _load_ats_boards_file():
    """Verified public ATS boards shipped in ats_boards.json.

    LinkedIn scraping violates LinkedIn's terms, so Astra reads jobs
    from companies' own public Greenhouse/Lever/Ashby boards instead:
    official APIs, full JDs, direct application links.
    """
    try:
        path = Path(__file__).with_name("ats_boards.json")
        data = json.loads(path.read_text())
        return data if isinstance(data, list) and data else DEFAULT_OFFICIAL_ATS_BOARDS
    except Exception:
        return DEFAULT_OFFICIAL_ATS_BOARDS

class OfficialATSProvider(_PublicJobsProvider):
    """Configured public Greenhouse, Lever, and Ashby job boards.

    Configuration is JSON in AI_JOB_HUNTER_ATS_BOARDS, e.g.
    [{"provider":"greenhouse","board":"verified-slug","company":"Example"}].
    Empty configuration is intentionally a no-op.
    """

    name = "Official ATS"

    def __init__(self, boards=None, session=None, cache_dir=SOURCE_CACHE_DIR):
        super().__init__(session=session, cache_dir=cache_dir)
        if boards is None:
            try:
                configured = os.getenv("AI_JOB_HUNTER_ATS_BOARDS")
                boards = json.loads(configured) if configured else _load_ats_boards_file()
            except (TypeError, ValueError):
                boards = []
        self.boards = [item for item in boards if isinstance(item, dict) and item.get("provider") and item.get("board")]
        _cap = int(os.environ.get("ASTRA_MAX_BOARDS", "12") or 12)
        if _cap:
            _prio = ["anthropic", "openai", "perplexity", "elevenlabs",
                     "databricks", "scaleai", "mongodb", "cloudflare",
                     "gitlab", "canonical", "supabase", "linear"]
            self.boards.sort(key=lambda x: _prio.index(x["board"].lower())
                             if x["board"].lower() in _prio else 99)
            self.boards = self.boards[:_cap]

    def _board_payload(self, config):
        kind, board = config["provider"].lower(), config["board"]
        if kind == "greenhouse":
            return self._cached_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", {"content": "false"}, 3600), kind
        if kind == "lever":
            # Versioned cache parameter invalidates pre-fix caches that only
            # contained Lever's introductory descriptionPlain field.
            return self._cached_json(f"https://api.lever.co/v0/postings/{board}", {"mode": "json", "schema": "full-v2"}, 900), kind
        if kind == "ashby":
            return self._cached_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}", {}, 900), kind
        raise JobSourceError(f"unsupported ATS provider: {kind}")

    @staticmethod
    def _lever_description(raw):
        parts = []
        for value in (raw.get("descriptionPlain"), raw.get("descriptionBodyPlain"), raw.get("openingPlain")):
            if value and str(value).strip() not in parts:
                parts.append(str(value).strip())
        for section in raw.get("lists") or []:
            if not isinstance(section, dict):
                continue
            heading = str(section.get("text") or "").strip()
            content = html_to_text(section.get("content") or section.get("contentPlain") or "")
            block = "\n".join(item for item in (heading, content) if item)
            if block and block not in parts:
                parts.append(block)
        for value in (raw.get("additionalPlain"), raw.get("additional")):
            content = html_to_text(value or "")
            if content and content not in parts:
                parts.append(content)
        return "\n\n".join(parts)

    def search(self, roles, country="IN"):
        self.last_errors, self.last_fetched_count = [], 0
        jobs = []
        from concurrent.futures import ThreadPoolExecutor
        def _one_board(config):
            try:
                payload, kind = self._board_payload(config)
                records = payload.get("jobs", []) if isinstance(payload, dict) else payload
                if not isinstance(records, list):
                    raise JobSourceError("ATS response did not contain jobs")
                self.last_fetched_count += len(records)
                for raw in records:
                    if kind == "greenhouse":
                        location_data = raw.get("location") or {}
                        location = location_data.get("name") if isinstance(location_data, dict) else location_data
                        title, url, desc = raw.get("title"), raw.get("absolute_url"), raw.get("content")
                        source_id = raw.get("id")
                    elif kind == "lever":
                        locations = (raw.get("categories") or {}).get("allLocations", []) if isinstance(raw.get("categories"), dict) else []
                        location = ", ".join(item.get("text", "") if isinstance(item, dict) else str(item) for item in locations)
                        desc = self._lever_description(raw)
                        title, url = raw.get("text"), raw.get("hostedUrl") or raw.get("applyUrl")
                        source_id = raw.get("id")
                    else:
                        title, url, desc, location = raw.get("title"), raw.get("jobUrl"), raw.get("descriptionPlain") or raw.get("description"), raw.get("location")
                        source_id = raw.get("id") or url
                    if not title or not url or (not desc and kind != "greenhouse"):
                        continue
                    # Fast prefilter before expensive normalisation/scoring:
                    # 33 boards return ~8000 jobs; most are irrelevant.
                    t = str(title).lower(); loc = str(location or "").lower()
                    if not any(k in t for k in ("ai", "machine learning", "ml ",
                            "software", "developer", "engineer", "data",
                            "python", "backend", "full stack", "full-stack")):
                        continue
                    if loc and not any(k in loc for k in ("india", "remote",
                            "bengaluru", "bangalore", "pune", "hyderabad",
                            "mumbai", "delhi", "gurugram", "gurgaon",
                            "chennai", "noida", "kolkata", "ahmedabad")):
                        continue
                    if kind == "greenhouse" and not desc:
                        detail = self._cached_json(
                            f"https://boards-api.greenhouse.io/v1/boards/{config['board']}/jobs/{source_id}",
                            {}, 3600)
                        desc = detail.get("content") if isinstance(detail, dict) else desc
                    if not desc:
                        continue
                    normalized = normalize_public_job(self.name, raw, title=title, company=config.get("company") or config["board"], source_id=f"{kind}:{source_id}", listing_url=url, application_url=raw.get("applyUrl") or url, description=desc, location=location, work_mode="Remote" if "remote" in str(location).lower() else "Unknown", date_posted=raw.get("updated_at") or raw.get("publishedAt"), light=True)
                    if normalized:
                        normalized["jd_completeness"] = {
                            "status": "verified_full_source" if (kind != "lever" or raw.get("lists")) else "potentially_incomplete",
                            "source_sections": [str(item.get("text")) for item in raw.get("lists", []) if isinstance(item, dict) and item.get("text")],
                        }
                    jobs.append(normalized)
            except (requests.RequestException, ValueError, JobSourceError, TypeError) as exc:
                self.last_errors.append(f"{config.get('provider')}:{config.get('board')}: {exc}")
        # Fetch boards in parallel: 33 sequential boards can take minutes.
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_one_board, self.boards))
        self.last_cache_hit = False
        return [job for job in jobs if job]


class RemotiveProvider(_PublicJobsProvider):
    """Free remote software jobs API, with source attribution and listing links retained."""

    name = "Remotive"

    def search(self, roles, country="IN"):
        self.last_errors = []
        self.last_fetched_count = 0
        try:
            payload = self._cached_json(REMOTIVE_JOBS_URL, {"category": "software-dev", "limit": 100}, 6 * 60 * 60)
            records = payload.get("jobs")
            if not isinstance(records, list):
                raise JobSourceError("Remotive response did not contain a jobs list")
            self.last_fetched_count = len(records)
        except (requests.RequestException, ValueError, JobSourceError) as exc:
            self.last_errors = [str(exc)]
            raise JobSourceError(f"Remotive unavailable: {exc}") from exc
        jobs = []
        for raw in records:
            job = normalize_public_job(
                self.name, raw, title=raw.get("title"), company=raw.get("company_name"),
                source_id=raw.get("id"), listing_url=raw.get("url"),
                description=raw.get("description"),
                location=f"Remote ({raw.get('candidate_required_location')})" if raw.get("candidate_required_location") else "Remote",
                work_mode="Remote", employment_type=raw.get("job_type"),
                date_posted=raw.get("publication_date"),
                restrictions=[raw["candidate_required_location"]] if raw.get("candidate_required_location") else [],
                salary_display=raw.get("salary"),
                seniority=raw.get("seniority") or [],
            )
            if job:
                jobs.append(job)
        return jobs


class ArbeitnowProvider(_PublicJobsProvider):
    """Free paginated job-board API; results are filtered locally for India/role fit."""

    name = "Arbeitnow"

    def search(self, roles, country="IN"):
        self.last_errors = []
        self.last_fetched_count = 0
        try:
            payload = self._cached_json(ARBEITNOW_JOBS_URL, {"page": 1}, 60 * 60)
            records = payload.get("data")
            if not isinstance(records, list):
                raise JobSourceError("Arbeitnow response did not contain a data list")
            self.last_fetched_count = len(records)
        except (requests.RequestException, ValueError, JobSourceError) as exc:
            self.last_errors = [str(exc)]
            raise JobSourceError(f"Arbeitnow unavailable: {exc}") from exc
        jobs = []
        for raw in records:
            remote = bool(raw.get("remote"))
            location = str(raw.get("location") or "").strip()
            if remote and not location.lower().startswith("remote"):
                location = f"Remote ({location})" if location else "Remote"
            employment = raw.get("job_types") or []
            job = normalize_public_job(
                self.name, raw, title=raw.get("title"), company=raw.get("company_name"),
                source_id=raw.get("slug") or raw.get("url"), listing_url=raw.get("url"),
                description=raw.get("description"), location=location,
                work_mode="Remote" if remote else "Unknown",
                employment_type=", ".join(str(item) for item in employment) if isinstance(employment, list) else employment,
                date_posted=raw.get("created_at"), restrictions=[raw.get("location")] if raw.get("location") else [],
                salary_display=raw.get("salary") or raw.get("salary_text"),
                application_url=raw.get("application_url"),
            )
            if job:
                jobs.append(job)
        return jobs


class JobicyProvider(_PublicJobsProvider):
    """Free public Jobicy remote jobs endpoint (direct ATS URLs are a separate paid feature)."""

    name = "Jobicy"

    def search(self, roles, country="IN"):
        self.last_errors = []
        self.last_fetched_count = 0
        try:
            payload = self._cached_json(JOBICY_JOBS_URL, {"count": 100, "geo": "apac", "industry": "engineering"}, 60 * 60)
            records = payload.get("jobs")
            if payload.get("success") is False or not isinstance(records, list):
                raise JobSourceError("Jobicy response did not contain a successful jobs list")
            self.last_fetched_count = len(records)
        except (requests.RequestException, ValueError, JobSourceError) as exc:
            self.last_errors = [str(exc)]
            raise JobSourceError(f"Jobicy unavailable: {exc}") from exc
        jobs = []
        for raw in records:
            geo = raw.get("jobGeo")
            job = normalize_public_job(
                self.name, raw, title=raw.get("jobTitle"), company=raw.get("companyName"),
                source_id=raw.get("id") or raw.get("jobSlug"), listing_url=raw.get("url"),
                description=raw.get("jobDescription") or raw.get("jobExcerpt"),
                location=f"Remote ({geo})" if geo else "Remote", work_mode="Remote",
                employment_type=", ".join(str(item) for item in (raw.get("jobType") or [])),
                date_posted=raw.get("pubDate"), restrictions=[geo] if geo else [],
                seniority=raw.get("jobLevel") or [],
                minimum_salary=raw.get("salaryMin"), maximum_salary=raw.get("salaryMax"),
                salary_currency=raw.get("salaryCurrency"), salary_period=raw.get("salaryPeriod"),
                application_url=raw.get("applicationLink"),
            )
            if job:
                jobs.append(job)
        return jobs


class HimalayasJobSource(_PublicJobsProvider):
    """Search the documented, no-key Himalayas remote jobs API."""

    name = "Himalayas"

    def __init__(self, session=None, request_delay=0.2, cache_dir=SOURCE_CACHE_DIR):
        super().__init__(session=session, cache_dir=cache_dir)
        self.request_delay = request_delay
        self.last_errors = []
        self.last_fetched_count = 0

    def search(self, roles, country="IN", pages_per_role=1):
        jobs = []
        failures = []
        self.last_errors = []
        self.last_fetched_count = 0
        self.last_cache_hit = False
        cache_hit = False
        discovered_at = datetime.now(timezone.utc).isoformat()
        queries = list(dict.fromkeys(role.strip() for role in roles if role.strip()))
        for query_index, role in enumerate(queries):
            for page in range(1, max(1, pages_per_role) + 1):
                try:
                    payload = self._cached_json(
                        HIMALAYAS_SEARCH_URL,
                        {"q": role, "country": country, "page": page},
                        6 * 60 * 60,
                    )
                    cache_hit = cache_hit or self.last_cache_hit
                    records = payload.get("jobs")
                    if not isinstance(records, list):
                        raise JobSourceError("Himalayas response did not contain a jobs list")
                    self.last_fetched_count += len(records)
                    jobs.extend(
                        normalized for raw in records
                        if (normalized := normalize_himalayas_job(raw, discovered_at))
                    )
                except (requests.RequestException, ValueError, JobSourceError) as exc:
                    LOGGER.warning("Himalayas search failed for %r page %s: %s", role, page, exc)
                    failures.append(f"{role}: {exc}")
                if self.request_delay and (page < pages_per_role or query_index < len(queries) - 1):
                    time.sleep(self.request_delay)
        if failures and not jobs:
            raise JobSourceError("Himalayas unavailable: " + "; ".join(failures))
        self.last_errors = failures
        self.last_cache_hit = cache_hit
        return jobs


def deduplicate_jobs(jobs):
    """Deduplicate same-source IDs and likely cross-source copies, preserving links."""
    unique = []
    indexes = {}

    def canonical_identity(job):
        company = re.sub(r"\b(incorporated|corporation|limited|ltd|inc|llc|plc)\b", " ", (job.get("company") or "").lower())
        company = re.sub(r"[^a-z0-9]+", "", company)
        title = re.sub(r"[^a-z0-9]+", " ", (job.get("job_title") or "").lower()).strip()
        location = (job.get("location") or "").lower()
        if "remote" in location or str(job.get("work_mode") or "").lower() == "remote":
            location_key = "remote"
        else:
            location_key = re.sub(r"[^a-z0-9]+", " ", location).strip()
        if company and title and location_key:
            return f"canonical:{company}:{title}:{location_key}"
        return None

    def source_record_list(job):
        records = job.get("source_records")
        if isinstance(records, list) and records:
            return records
        return [{
            "source": job.get("source"),
            "source_url": job.get("source_url"),
            "application_url": job.get("application_url"),
        }]

    for incoming in jobs:
        source = str(incoming.get("source") or "").strip().lower()
        source_id = str(incoming.get("source_id") or "").strip().lower()
        source_url = str(incoming.get("source_url") or "").strip().lower().rstrip("/")
        aliases = []
        if source_id:
            aliases.append(f"source:{source}:{source_id}")
        if source_url:
            aliases.append(f"url:{source_url}")
        identity = canonical_identity(incoming)
        if identity:
            aliases.append(identity)
        existing_index = next((indexes[key] for key in aliases if key in indexes), None)
        if existing_index is None:
            copied = dict(incoming)
            copied["source_records"] = source_record_list(incoming)
            copied["sources"] = list(copied["source_records"])
            existing_index = len(unique)
            unique.append(copied)
        else:
            destination = unique[existing_index]
            sources = destination.setdefault("source_records", source_record_list(destination))
            for record in source_record_list(incoming):
                if record not in sources:
                    sources.append(record)
            destination["sources"] = list(sources)
        for key in aliases:
            indexes[key] = existing_index
    return unique


HimalayasProvider = HimalayasJobSource


def default_job_providers():
    providers = [
        HimalayasProvider(),
        RemotiveProvider(),
        ArbeitnowProvider(),
        JobicyProvider(),
    ]
    official = OfficialATSProvider()
    if official.boards:
        providers.append(official)
    return providers


def enrich_job(job):
    """Run deferred skill/requirement extraction for a relevant job."""
    desc = job.get("job_description") or job.get("description") or ""
    parsed = extract_skill_requirements(desc)
    req = extract_role_requirements(job.get("job_title", ""), desc)
    job["job_skills"] = sorted(set(parsed["required"] + parsed["preferred"]
        + parsed["other"] + req["professional_experience_skills"]))
    job["required_skills"] = req.get("required_skills") or parsed["required"]
    job["preferred_skills"] = req.get("preferred_skills") or parsed["preferred"]
    job["other_skills"] = req.get("other_skills") or parsed["other"]
    job.update({k: v for k, v in req.items() if k not in job or not job[k]})
    return job
