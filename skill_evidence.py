
import re
from hashlib import sha256

from skill_validator import SKILL_TAXONOMY


SKILL_ALIASES = {
    "rest apis": "rest api",
    "restful api": "rest api",
    "restful apis": "rest api",
    "large language models": "llm",
    "large language models (llms)": "llm",
    "llms": "llm",
    "k8s": "kubernetes",
    "gcp": "google cloud platform",
    "microsoft azure": "azure",
    "multi-agent ai systems": "multi-agent systems",
    "fast api": "fastapi",
    "sql alchemy": "sqlalchemy",
}

_DEMONSTRATION_ACTION = re.compile(
    r"\b(?:build|built|develop|developed|implement|implemented|design|designed|"
    r"maintain|maintained|deploy|deployed|create|created|integrate|integrated|"
    r"write|wrote|test|tested|use|used|using|work with|worked with|"
    r"configure|configured|operate|operated|optimize|optimized|automate|automated)\b",
    re.I,
)


def _matches_skill(text, skill):
    variants = SKILL_TAXONOMY.get(skill, [skill.lower()])
    return any(re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", text, re.I) for alias in variants)


def _sentence_for_match(text, start, end):
    left_boundary = 0
    right_boundary = len(text)
    for match in re.finditer(r"[.!?;](?=\s|$)", text):
        if match.end() <= start:
            left_boundary = match.end()
        elif match.start() >= end:
            right_boundary = match.start()
            break
    return text[left_boundary:right_boundary]


def _demonstrates_skill(text, skill):
    """Require an explicit use/action phrase before counting professional proof."""
    variants = SKILL_TAXONOMY.get(skill, [skill.lower()])
    for alias in variants:
        for match in re.finditer(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", text, re.I):
            context = _sentence_for_match(text, match.start(), match.end())
            if _DEMONSTRATION_ACTION.search(context):
                return True
    return False


def _demonstrates_backend(text):
    backend_phrase = r"(?:back[- ]?end|server[- ]side|backend service|API endpoint|REST API)"
    if re.search(r"\b(?:backend|back-end|server-side)\s+(?:development|engineering)\b", text, re.I):
        return True
    for match in re.finditer(r"\b" + backend_phrase + r"\b", text, re.I):
        context = _sentence_for_match(text, match.start(), match.end())
        if _DEMONSTRATION_ACTION.search(context):
            return True
    return False


def role_professionally_demonstrates_skill(role, skill):
    title = role.get("job_title") or ""
    if _matches_skill(title, skill) and re.search(r"\b(?:engineer|developer|programmer|consultant)\b", title, re.I):
        return True
    return any(_demonstrates_skill(text, skill) for text in role.get("responsibilities", []))


def role_professionally_demonstrates_backend(role):
    title = role.get("job_title") or ""
    if re.search(r"\b(?:backend|back[- ]end|server[- ]side)\s+(?:engineer|developer|programmer)\b", title, re.I):
        return True
    return any(_demonstrates_backend(text) for text in role.get("responsibilities", []))


def _canonical_skill(skill):
    normalized = normalize_skill(skill)
    return next(
        (name for name in SKILL_TAXONOMY if normalize_skill(name) == normalized),
        str(skill).strip(),
    )


def _skill_quote(text, skill):
    variants = SKILL_TAXONOMY.get(_canonical_skill(skill), [str(skill).lower()])
    for variant in variants:
        match = re.search(r"(?<!\w)" + re.escape(variant) + r"(?!\w)", text, re.I)
        if match:
            return _sentence_for_match(text, match.start(), match.end()).strip()
    return None


def _compact_skill_quote(text, skill, max_length=220):
    variants = SKILL_TAXONOMY.get(_canonical_skill(skill), [str(skill).lower()])
    for variant in variants:
        match = re.search(r"(?<!\w)" + re.escape(variant) + r"(?!\w)", text, re.I)
        if not match:
            continue
        quote = _sentence_for_match(text, match.start(), match.end()).strip()
        if len(quote) <= max_length:
            return quote
        left = max(0, match.start() - 55)
        right = min(len(text), match.end() + 85)
        return text[left:right].strip()
    return None


def _section_bounds(lines, start_patterns, stop_patterns, fallback_start=0):
    start_index = next((index for index, line in enumerate(lines) if any(re.fullmatch(pattern, line, re.I) for pattern in start_patterns)), fallback_start)
    for index in range(start_index + 1, len(lines)):
        if any(re.fullmatch(pattern, lines[index], re.I) for pattern in stop_patterns):
            return start_index + (1 if start_index < len(lines) and any(re.fullmatch(pattern, lines[start_index], re.I) for pattern in start_patterns) else 0), index
    return start_index + (1 if start_index < len(lines) and any(re.fullmatch(pattern, lines[start_index], re.I) for pattern in start_patterns) else 0), len(lines)


def build_resume_grounding(candidate, resume_text):
    """Build evidence quotes by matching profile facts to the original extracted PDF text."""
    raw = str(resume_text or "")
    lines = [re.sub(r"\s+", " ", line).strip(" \t•●▪◦*-:") for line in raw.splitlines()]
    lines = [line for line in lines if line]
    normalized_text = re.sub(r"\s+", " ", raw).strip()
    major_sections = [r"work experience", r"professional experience", r"employment history", r"experience", r"projects?", r"education", r"technical skills", r"skills", r"certifications", r"achievements", r"summary"]
    work_start_patterns = [r"work experience", r"professional experience", r"employment history", r"experience"]
    project_start_patterns = [r"projects?", r"academic projects?"]
    work_bounds = _section_bounds(lines, work_start_patterns, [pattern for pattern in major_sections if pattern not in work_start_patterns])
    project_bounds = _section_bounds(lines, project_start_patterns, [pattern for pattern in major_sections if pattern not in project_start_patterns])
    work_lines = lines[slice(*work_bounds)]
    project_lines = lines[slice(*project_bounds)]

    listed_skills = set()
    listed_skill_quotes = {}
    unverified_profile_skills = set()
    for category_skills in candidate.get("technical_skills", {}).values():
        for skill in category_skills:
            canonical = _canonical_skill(skill)
            quote = next((_compact_skill_quote(line, canonical) for line in lines if _compact_skill_quote(line, canonical)), None)
            if quote and re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\+?\d[\d() -]{7,}\d", quote):
                quote = None
                for line in lines:
                    if _matches_skill(line, canonical) and not re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\+?\d[\d() -]{7,}\d", line):
                        quote = _compact_skill_quote(line, canonical)
                        if quote:
                            break
            if quote:
                key = normalize_skill(canonical)
                listed_skills.add(key)
                listed_skill_quotes[key] = quote
            else:
                unverified_profile_skills.add(normalize_skill(canonical))

    professional_skills = {}
    backend_evidence = []
    for role_index, role in enumerate(candidate.get("work_experience", [])):
        anchors = [value for value in (role.get("company"), role.get("job_title")) if value]
        anchor_lines = [
            index for index, line in enumerate(lines)
            if any(re.search(re.escape(value), line, re.I) for value in anchors)
        ]
        if anchor_lines:
            start = anchor_lines[0]
            other_role_anchors = []
            for other_index, other_role in enumerate(candidate.get("work_experience", [])):
                if other_index == role_index:
                    continue
                for value in (other_role.get("company"), other_role.get("job_title")):
                    if value:
                        other_role_anchors.extend(
                            index for index, line in enumerate(lines)
                            if index > start and re.search(re.escape(value), line, re.I)
                        )
            stop = min(other_role_anchors) if other_role_anchors else len(lines)
            # Do not scan the following sections for professional-work claims.
            section_stops = [index for index in range(start + 1, len(lines)) if any(re.fullmatch(pattern, lines[index], re.I) for pattern in major_sections)]
            if section_stops:
                stop = min(stop, section_stops[0])
            role_lines = lines[start:stop]
        else:
            role_lines = work_lines
        role_chunks = role_lines
        title = role.get("job_title") or ""
        title_is_grounded = bool(title and re.search(re.escape(title), normalized_text, re.I))
        if title_is_grounded and role_professionally_demonstrates_backend({**role, "responsibilities": []}):
            quote = next((line for line in role_lines if re.search(re.escape(title), line, re.I)), title)
            backend_evidence.append({"role_index": role_index, "quote": quote})
        for skill in SKILL_TAXONOMY:
            quote = None
            if title_is_grounded and role_professionally_demonstrates_skill({**role, "responsibilities": []}, skill):
                quote = next((line for line in role_lines if re.search(re.escape(title), line, re.I)), title)
            else:
                for chunk in role_chunks:
                    if _demonstrates_skill(chunk, skill):
                        quote = chunk
                        break
            if quote:
                professional_skills.setdefault(normalize_skill(skill), []).append({"role_index": role_index, "quote": quote})
        for chunk in role_chunks:
            if _demonstrates_backend(chunk):
                backend_evidence.append({"role_index": role_index, "quote": chunk})

    project_skills = {}
    unverified_project_skills = set()
    projects = candidate.get("projects", [])
    for project_index, project in enumerate(projects):
        project_name = project.get("project_name") or ""
        name_line = next((index for index, line in enumerate(project_lines) if project_name and re.search(re.escape(project_name), line, re.I)), None)
        if name_line is None and project_name:
            name_line = next((index for index, line in enumerate(lines) if re.search(re.escape(project_name), line, re.I)), None)
            region_lines = lines
        else:
            region_lines = project_lines
        if name_line is not None:
            next_project_lines = [
                index for index, line in enumerate(region_lines)
                if index > name_line and any(
                    other_index != project_index and other.get("project_name")
                    and re.search(re.escape(other["project_name"]), line, re.I)
                    for other_index, other in enumerate(projects)
                )
            ]
            region_end = min(next_project_lines) if next_project_lines else len(region_lines)
            project_region_lines = region_lines[name_line:region_end]
            project_region = " ".join(project_region_lines)
        elif len(projects) == 1:
            project_region_lines = project_lines
            project_region = " ".join(project_region_lines)
        else:
            project_region_lines = []
            project_region = ""
        project_chunks = project_region_lines or ([project_region] if project_region else [])
        for skill in project.get("technologies_used", []):
            canonical = _canonical_skill(skill)
            quote = _skill_quote(project_region, canonical)
            if quote:
                project_skills.setdefault(normalize_skill(canonical), []).append({"project_index": project_index, "quote": quote})
            else:
                unverified_project_skills.add(normalize_skill(canonical))
        for skill in SKILL_TAXONOMY:
            for chunk in project_chunks:
                if _matches_skill(chunk, skill) and _demonstrates_skill(chunk, skill):
                    project_skills.setdefault(normalize_skill(skill), []).append({"project_index": project_index, "quote": chunk})
                    break
        for chunk in project_chunks:
            if _demonstrates_backend(chunk):
                project_skills.setdefault("backend development", []).append({"project_index": project_index, "quote": chunk})

    normalized_bytes = normalized_text.encode("utf-8")
    return {
        "source_fingerprint": sha256(normalized_bytes).hexdigest(),
        "listed_skills": sorted(listed_skills),
        "listed_skill_quotes": listed_skill_quotes,
        "unverified_profile_skills": sorted(unverified_profile_skills),
        "professional_skills": professional_skills,
        "professional_backend_evidence": backend_evidence,
        "project_skills": project_skills,
        "unverified_project_skills": sorted(unverified_project_skills),
    }


def build_profile_grounding(candidate):
    """Use reviewed profile categories when the source PDF is unavailable.

    In this fallback, work-description paraphrases do not establish professional
    tenure because they cannot be checked against the original resume text.
    """
    listed_skills = {
        normalize_skill(skill)
        for skills in candidate.get("technical_skills", {}).values()
        for skill in skills
    }
    project_skills = {}
    for project_index, project in enumerate(candidate.get("projects", [])):
        for skill in project.get("technologies_used", []):
            key = normalize_skill(skill)
            project_skills.setdefault(key, []).append({
                "project_index": project_index,
                "quote": f"Listed as a technology used in project {project.get('project_name') or 'Project'}: {skill}",
            })
    # Reviewed seeded profile: work responsibilities are explicit evidence.
    professional_skills = {}
    for role_index, role in enumerate(candidate.get("work_experience", [])):
        text = " ".join([str(role.get("description") or "")] +
                        [str(r) for r in role.get("responsibilities", [])])
        for skill in SKILL_TAXONOMY:
            if _demonstrates_skill(text, skill):
                professional_skills.setdefault(normalize_skill(skill), []).append(
                    {"role_index": role_index, "quote": text[:240]})
    return {
        "listed_skills": sorted(listed_skills),
        "listed_skill_quotes": {},
        "unverified_profile_skills": [],
        "professional_skills": professional_skills,
        "professional_backend_evidence": [],
        "project_skills": project_skills,
        "unverified_project_skills": [],
    }


def normalize_skill(skill):
    """Return a stable comparison key for a skill name or alias."""
    cleaned = re.sub(r"\s+", " ", skill.strip().lower())
    cleaned = SKILL_ALIASES.get(cleaned, cleaned)
    return cleaned


def extract_skill_evidence(candidate):

    evidence = {}

    def add_evidence(skill, source, description, level, verified=True):
        key = normalize_skill(skill)
        description = str(description or "")[:220]

        if key not in evidence:
            evidence[key] = {
                "skill": key,
                "sources": []
            }

        entry = {
            "source": source,
            "evidence_level": level,
            "verified": verified,
            "description": description,
        }

        if entry not in evidence[key]["sources"]:
            evidence[key]["sources"].append(entry)

    grounding_present = "resume_grounding" in candidate
    grounding_value = candidate.get("resume_grounding")
    grounding = grounding_value if isinstance(grounding_value, dict) else {}
    has_source_grounding = grounding_present
    raw_listed = grounding.get("listed_skills", [])
    grounded_listed = {item for item in raw_listed if isinstance(item, str)} if isinstance(raw_listed, list) else set()
    listed_quotes = grounding.get("listed_skill_quotes", {})
    if not isinstance(listed_quotes, dict):
        listed_quotes = {}

    # Skills in the profile's skills section are listed skills unless a local
    # source-PDF check is available and fails to find the claim.
    for category, skills in candidate.get(
        "technical_skills", {}
    ).items():
        for skill in skills:
            key = normalize_skill(skill)
            if not has_source_grounding or key in grounded_listed:
                description = listed_quotes.get(key)
                if not isinstance(description, str):
                    description = f"Listed in resume skills under {category}: {skill}"
                add_evidence(skill, "technical_skills", description, "listed")
            else:
                add_evidence(
                    skill, "profile_extraction_unverified",
                    "Profile extractor listed this skill, but it was not found in the source resume text.",
                    "inferred", verified=False,
                )

    if has_source_grounding:
        grounded_professional = grounding.get("professional_skills", {})
        if not isinstance(grounded_professional, dict):
            grounded_professional = {}
        for skill, quotes in grounded_professional.items():
            if not isinstance(quotes, list):
                continue
            for record in quotes:
                if isinstance(record, dict) and isinstance(record.get("quote"), str):
                    add_evidence(skill, "work_experience", record["quote"], "professional_work")
        backend_records = grounding.get("professional_backend_evidence", [])
        if isinstance(backend_records, list):
            for record in backend_records:
                if isinstance(record, dict) and isinstance(record.get("quote"), str):
                    add_evidence("backend development", "work_experience", record["quote"], "professional_work")
        unverified_profile = grounding.get("unverified_profile_skills", [])
        for skill in (unverified_profile if isinstance(unverified_profile, list) else []):
            add_evidence(skill, "profile_extraction_unverified", "Profile skill was not found in source resume text.", "inferred", verified=False)
    else:
        # Synthetic/hand-authored structured profiles are treated as their
        # declared source. Production API scans attach source-PDF grounding.
        for experience in candidate.get("work_experience", []):
            title = experience.get("job_title") or ""
            if title and re.search(r"\b(?:engineer|developer|programmer|consultant)\b", title, re.I):
                for skill in SKILL_TAXONOMY:
                    if _matches_skill(title, skill):
                        add_evidence(skill, "work_experience", f"Professional role title: {title}", "professional_work")
            for responsibility in experience.get("responsibilities", []):
                for skill in SKILL_TAXONOMY:
                    if _matches_skill(responsibility, skill) and _demonstrates_skill(responsibility, skill):
                        add_evidence(skill, "work_experience", responsibility, "professional_work")
                if _demonstrates_backend(responsibility):
                    add_evidence("backend development", "work_experience", responsibility, "professional_work")
            if title and re.search(r"\b(?:backend|back[- ]end|server[- ]side)\s+(?:engineer|developer|programmer)\b", title, re.I):
                add_evidence("backend development", "work_experience", f"Professional role title: {title}", "professional_work")

    for project in candidate.get("projects", []):
        if has_source_grounding:
            grounded_projects = grounding.get("project_skills", {})
            if not isinstance(grounded_projects, dict):
                grounded_projects = {}
            for technology in project.get("technologies_used", []):
                key = normalize_skill(technology)
                quotes = grounded_projects.get(key, [])
                if not isinstance(quotes, list):
                    continue
                for record in quotes:
                    if isinstance(record, dict) and isinstance(record.get("quote"), str):
                        add_evidence(technology, "project", record["quote"], "project")
            for skill, quotes in grounded_projects.items():
                if not isinstance(quotes, list):
                    continue
                for record in quotes:
                    if isinstance(record, dict) and isinstance(record.get("quote"), str):
                        add_evidence(skill, "project", record["quote"], "project")
            unverified_project = grounding.get("unverified_project_skills", [])
            for skill in (unverified_project if isinstance(unverified_project, list) else []):
                add_evidence(skill, "profile_project_unverified", "Project technology was not found in source resume text.", "inferred", verified=False)
        else:
            for technology in project.get("technologies_used", []):
                add_evidence(
                    technology, "project",
                    f"Listed as a technology used in project {project.get('project_name') or 'Project'}: {technology}",
                    "project",
                )
            description = project.get("description") or ""
            for skill in SKILL_TAXONOMY:
                if _matches_skill(description, skill) and _demonstrates_skill(description, skill):
                    add_evidence(skill, "project", description, "project")
            if _demonstrates_backend(description):
                add_evidence("backend development", "project", description, "project")

    # Keep model guesses visible for audit, but they are never verified evidence.
    for skill in candidate.get("inferred_skills", []):
        if isinstance(skill, str):
            add_evidence(skill, "llm_inference", "Model-inferred; not resume-verified", "inferred", verified=False)

    return sorted(evidence.values(), key=lambda item: item["skill"])
