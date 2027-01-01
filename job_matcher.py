
import json
from datetime import date, datetime
from pathlib import Path
import re
from skill_evidence import (
    extract_skill_evidence,
    normalize_skill,
    role_professionally_demonstrates_backend,
    role_professionally_demonstrates_skill,
)


PROFILE_FILE = Path("candidate_profile.json")
PREFERENCES_FILE = Path("candidate_preferences.json")
JOB_FILE = Path("sample_job.json")


def load_json(file_path):
    with open(file_path, "r", encoding="utf-8") as file:
        return json.load(file)


def normalize_location(location):
    aliases = {
        "banglore": "bangalore",
        "bengaluru": "bangalore"
    }

    cleaned = str(location or "").strip().lower()
    return aliases.get(cleaned, cleaned)


def normalize_role(role):
    cleaned = role.strip().lower()
    cleaned = cleaned.replace("genai", "generative ai")

    # Remove seniority words so that
    # "Junior Generative AI Engineer" can match
    # "GenAI Engineer".
    for word in ["junior", "senior", "mid-level", "mid level"]:
        cleaned = cleaned.replace(word, "")

    return " ".join(cleaned.split())


DEFAULT_SCORING_WEIGHTS = {
    "skills": 25,
    "required_skill_coverage": 15,
    "experience": 25,
    "seniority": 10,
    "role": 10,
    "location": 5,
    "salary": 5,
    "work_mode": 5,
}

SENIORITY_RANK = {
    "intern": 0, "trainee": 0, "junior": 1, "entry-level": 1,
    "associate": 1, "mid-level": 2, "mid level": 2,
    "senior": 3, "lead": 4, "principal": 5, "architect": 5,
}


def detect_seniority(job_title="", description="", metadata=None):
    """Find the strongest explicit job seniority signal from title, feed, or text."""
    title = str(job_title or "").lower()
    metadata = metadata or []
    signals = []
    for label in SENIORITY_RANK:
        if re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", title):
            signals.append(label)
    for value in metadata:
        normalized = str(value).strip().lower()
        if normalized in SENIORITY_RANK:
            signals.append(normalized)
    text = str(description or "").lower()
    for label in SENIORITY_RANK:
        if re.search(r"\b" + re.escape(label) + r"\s+(?:level\s+)?(?:software\s+|python\s+|backend\s+|genai\s+|ai\s+)?(?:engineer|developer|architect|role|position)\b", text):
            signals.append(label)
    if not signals:
        return None
    return max(set(signals), key=lambda item: SENIORITY_RANK[item])


def infer_candidate_seniority(candidate, experience_years=None):
    titles = [str(role.get("job_title") or "") for role in candidate.get("work_experience", [])]
    explicit = [detect_seniority(title) for title in titles]
    explicit = [level for level in explicit if level]
    if explicit:
        return max(explicit, key=lambda item: SENIORITY_RANK[item])
    if experience_years is None:
        return None
    if experience_years < 1.5:
        return "junior"
    if experience_years < 5:
        return "mid-level"
    return "senior"


def _seniority_compatibility(candidate_level, job_level):
    if candidate_level is None or job_level is None:
        return None
    distance = abs(SENIORITY_RANK[candidate_level] - SENIORITY_RANK[job_level])
    return {0: 1.0, 1: 0.7, 2: 0.4}.get(distance, 0.15)


def _title_matches_target(job_title, target_role):
    title = normalize_role(job_title)
    target = normalize_role(target_role)
    if target in title or title in target:
        return True
    title_lower = str(job_title or "").lower()
    target_lower = str(target_role or "").lower()
    if "python" in target_lower and re.search(r"\bpython\b", title_lower):
        return True
    if any(token in target_lower for token in ("genai", "generative ai", "llm")) and re.search(r"\b(gen\s*ai|genai|generative ai|llm|large language model)\b", title_lower):
        return True
    if "backend" in target_lower or "back-end" in target_lower:
        return bool(re.search(r"\b(backend|back-end|server-side|api engineer|api developer)\b", title_lower))
    return False


def _location_matches_preferences(job, preferences):
    preferred = [normalize_location(str(value)) for value in preferences.get("preferred_locations", []) if value]
    if not preferred:
        return True, None
    location = normalize_location(str(job.get("location") or ""))
    restrictions = [normalize_location(str(value)) for value in job.get("location_restrictions", []) if value]
    if "remote" in location or str(job.get("work_mode") or "").lower() == "remote":
        known = [item for item in restrictions if item not in {"remote", "remote only", "any"}]
        if not known:
            return True, None
        accepted = {"india", "apac", "asia pacific", "worldwide", "anywhere", "global"}
        if any(any(token in item for token in accepted) for item in known):
            return True, None
        preferred_cities = {"pune", "bangalore"}
        if any(any(city in item for city in preferred_cities) for item in known):
            return True, None
        return False, "location_outside_preferences"
    if not location:
        return True, None
    return (True, None) if any(value in location or location in value for value in preferred) else (False, "location_outside_preferences")


def is_job_relevant(job, candidate, preferences, match=None):
    """Apply conservative role/location filters; unknown fields remain eligible."""
    roles = preferences.get("target_roles", [])
    title_relevant = any(_title_matches_target(job.get("job_title", ""), role) for role in roles)
    if not title_relevant:
        # Shared tools alone do not make a role relevant: a Python resume can
        # also overlap with kernel, QA, frontend, data, or infrastructure roles.
        return False, "role_not_relevant"

    # Generic Software Engineer titles need AI/Python evidence in the JD,
    # otherwise widening target roles floods results with unrelated SWE roles.
    _title_low = str(job.get("job_title") or "").lower()
    if "software engineer" in _title_low and not re.search(
            r"\b(ai|ml|python|llm|genai|generative|machine learning|backend|data)\b", _title_low):
        _desc = str(job.get("job_description") or job.get("description") or "").lower()
        _req = {normalize_skill(x) for x in (job.get("required_skills") or [])}
        if not (_req & {"python", "llm", "generative ai", "machine learning", "rag", "fastapi"}
                or re.search(r"\b(python|llm|generative ai|rag|machine learning)\b", _desc)):
            return False, "role_not_relevant"
    location_ok, location_reason = _location_matches_preferences(job, preferences)
    if not location_ok:
        return False, location_reason
    expected_salary = preferences.get("minimum_salary_lpa")
    maximum_salary = job.get("maximum_salary_lpa")
    if expected_salary is not None and maximum_salary is not None and maximum_salary < expected_salary:
        return False, "salary_below_minimum"
    # Hard experience gate: a JD demanding 5-10 years must never rank for a
    # 1-year candidate just because skills overlap.
    cand_years = candidate.get("total_experience_years")
    if cand_years is None:
        cand_years = infer_experience_years(candidate)
    # Title seniority gate: Senior/Lead/Staff/Principal/Architect titles are
    # not entry roles even when JD experience extraction fails.
    title_low = str(job.get("job_title") or "").lower()
    if cand_years is not None and float(cand_years) < 3 and any(
        w in title_low for w in ("senior", "lead ", "staff", "principal", "architect", "sr.", "sr ", "intermediate")
    ):
        return False, "seniority_mismatch"
    job_min = job.get("minimum_experience")
    if cand_years is not None and job_min is not None and float(job_min) > float(cand_years) + 2:
        return False, "experience_requirement_too_high"
    # Expensive scoring only when a seniority signal may reject the job;
    # pipeline scores survivors itself. This keeps hosted scans fast.
    if match is None:
        _desc_low = str(job.get("job_description") or job.get("description") or "").lower()
        match = calculate_job_match(candidate, preferences, job) if re.search(
            r"\b(senior|lead|principal|architect|staff)\b", _desc_low) else {}
    if (
        match.get("seniority_matched") is False
        and match.get("job_seniority") in {"senior", "lead", "principal", "architect"}
    ):
        return False, "seniority_mismatch"
    return True, None


def extract_candidate_skills(candidate):
    return {
        item["skill"] for item in extract_skill_evidence(candidate)
        if item.get("verified", True)
    }


def _evidence_levels(entries):
    return {
        item.get("evidence_level", "listed")
        for item in entries
        if item.get("verified", True)
    }


def _skill_status(skill, evidence, requires_professional=False):
    levels = _evidence_levels(evidence)
    inferred = any(item.get("evidence_level") == "inferred" for item in evidence)
    if requires_professional:
        if "professional_work" in levels:
            return "meets"
        if levels or inferred:
            return "insufficient_evidence"
        return "does_not_meet"
    if levels:
        return "meets"
    if inferred:
        return "insufficient_evidence"
    return "does_not_meet"


def _skill_credit(evidence, requires_professional=False):
    levels = _evidence_levels(evidence)
    if requires_professional:
        if "professional_work" in levels:
            return 1.0
        if "project" in levels:
            return 0.15
        if "listed" in levels:
            return 0.10
        return 0.0
    if "professional_work" in levels:
        return 1.0
    if "project" in levels:
        return 0.80
    if "listed" in levels:
        return 0.45
    return 0.0


def _merge_role_intervals(intervals):
    if not intervals:
        return None
    intervals.sort()
    merged = []
    for start, end in intervals:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    months = sum((end.year - start.year) * 12 + end.month - start.month + 1 for start, end in merged)
    return round(months / 12, 2)


def _role_interval(role, today):
    start = role.get("start_date")
    end = role.get("end_date")
    if not start or not end:
        return None
    parsed_start = _parse_month_year(start)
    parsed_end = today if end.strip().lower() in {"present", "current"} else _parse_month_year(end)
    if parsed_start and parsed_end and parsed_end >= parsed_start:
        return parsed_start, parsed_end
    return None


def infer_experience_years(candidate, today=None):
    """Estimate elapsed calendar experience from explicit role dates only."""
    today = today or date.today()
    intervals = []
    for role in candidate.get("work_experience", []):
        interval = _role_interval(role, today or date.today())
        if interval:
            intervals.append(interval)
    return _merge_role_intervals(intervals)


def infer_professional_skill_years(candidate, skill, today=None):
    """Count dated work periods that explicitly demonstrate using this skill."""
    today = today or date.today()
    grounding = candidate.get("resume_grounding")
    if isinstance(grounding, dict):
        grounded_records = grounding.get("professional_skills", {}).get(normalize_skill(skill), [])
        grounded_roles = {record.get("role_index") for record in grounded_records if record.get("role_index") is not None}
        return _merge_role_intervals([
            interval for index, role in enumerate(candidate.get("work_experience", []))
            if index in grounded_roles and (interval := _role_interval(role, today)) is not None
        ])
    intervals = [
        interval for role in candidate.get("work_experience", [])
        if role_professionally_demonstrates_skill(role, skill)
        and (interval := _role_interval(role, today)) is not None
    ]
    return _merge_role_intervals(intervals)


def infer_professional_backend_years(candidate, today=None):
    """Count dated work periods with explicit backend role or build/use evidence."""
    today = today or date.today()
    grounding = candidate.get("resume_grounding")
    if isinstance(grounding, dict):
        grounded_roles = {
            record.get("role_index") for record in grounding.get("professional_backend_evidence", [])
            if record.get("role_index") is not None
        }
        return _merge_role_intervals([
            interval for index, role in enumerate(candidate.get("work_experience", []))
            if index in grounded_roles and (interval := _role_interval(role, today)) is not None
        ])
    intervals = [
        interval for role in candidate.get("work_experience", [])
        if role_professionally_demonstrates_backend(role)
        and (interval := _role_interval(role, today)) is not None
    ]
    return _merge_role_intervals(intervals)


def _parse_month_year(value):
    for fmt in ("%b %Y", "%B %Y", "%Y-%m", "%Y"):
        try:
            parsed = datetime.strptime(value.strip(), fmt)
            return date(parsed.year, parsed.month, 1)
        except ValueError:
            continue
    return None


def calculate_skill_match(candidate_skills, required_skills):
    required = {
        normalize_skill(skill)
        for skill in required_skills
    }

    matched = sorted(candidate_skills.intersection(required))
    missing = sorted(required - candidate_skills)

    if not required:
        return None, matched, missing

    score = (len(matched) / len(required)) * 60

    return score, matched, missing


def calculate_job_match(candidate, preferences, job, today=None):
    # Re-evaluate the available JD so historical/stale normalized payloads do
    # not silently bypass newly improved mandatory-section extraction.
    from job_sources import extract_role_requirements
    parsed = extract_role_requirements(job.get("job_title", ""), job.get("job_description", ""))
    job = dict(job)
    for key in ("required_skills", "preferred_skills", "other_skills", "alternative_skill_groups",
                "education_requirement", "experience_scope", "backend_experience_required",
                "backend_experience_level", "professional_experience_required",
                "professional_experience_skills", "professional_experience_skill_groups", "skill_sources"):
        if key in parsed:
            job[key] = parsed[key]
    evidence_records = extract_skill_evidence(candidate)
    evidence_by_skill = {item["skill"]: item["sources"] for item in evidence_records}
    candidate_skills = {
        skill for skill, entries in evidence_by_skill.items()
        if any(item.get("verified", True) for item in entries)
    }
    inferred_skills = sorted(
        skill for skill, entries in evidence_by_skill.items()
        if entries and all(item.get("evidence_level") == "inferred" for item in entries)
    )
    weights = {**DEFAULT_SCORING_WEIGHTS, **preferences.get("scoring_weights", {})}
    components = {}

    required_skills = {normalize_skill(skill) for skill in job.get("required_skills", [])}
    preferred_skills = {normalize_skill(skill) for skill in job.get("preferred_skills", [])} - required_skills
    professional_skills = {normalize_skill(skill) for skill in job.get("professional_experience_skills", [])}
    groups = [
        {normalize_skill(skill) for skill in group}
        for group in job.get("professional_experience_skill_groups", []) if group
    ]
    general_alternative_groups = [
        [normalize_skill(skill) for skill in item.get("skills", [])]
        for item in job.get("alternative_skill_groups", [])
        if not item.get("requires_professional") and item.get("skills")
    ]
    grouped_professional_skills = set().union(*groups) if groups else set()
    individual_professional_skills = professional_skills - grouped_professional_skills
    evaluated_required_skills = required_skills | individual_professional_skills
    grouped_general_skills = set().union(*(set(group) for group in general_alternative_groups)) if general_alternative_groups else set()
    evaluated_required_skills -= grouped_general_skills
    all_job_skills = {
        normalize_skill(skill) for skill in (
            job.get("job_skills") or list(required_skills | preferred_skills | professional_skills)
            + job.get("other_skills", [])
        )
    }
    all_job_skills |= required_skills | preferred_skills | professional_skills

    skill_requirement_details = []
    skill_credits = []
    matched_required_skills = []
    missing_required_skills = []
    insufficient_required_skills = []
    missing_preferred_skills = []
    listed_but_unproven_skills = []
    for skill in sorted(evaluated_required_skills | preferred_skills):
        entries = evidence_by_skill.get(skill, [])
        requires_professional = skill in professional_skills
        status = _skill_status(skill, entries, requires_professional=requires_professional)
        credit = _skill_credit(entries, requires_professional=requires_professional)
        is_required = skill in evaluated_required_skills
        skill_requirement_details.append({
            "skill": skill,
            "requirement": "professional_experience" if requires_professional else "required" if is_required else "preferred",
            "status": status,
            "eligibility_status": "needs_verification" if status == "does_not_meet" else status,
            "evidence_levels": sorted(_evidence_levels(entries)),
            "professional_experience_years": infer_professional_skill_years(candidate, skill, today=today) if requires_professional else None,
            "supporting_evidence": entries,
        })
        if is_required:
            skill_credits.append((skill, credit))
            if status == "meets":
                matched_required_skills.append(skill)
            elif status == "insufficient_evidence":
                insufficient_required_skills.append(skill)
                if entries:
                    listed_but_unproven_skills.append(skill)
            else:
                missing_required_skills.append(skill)
        else:
            if status != "meets":
                missing_preferred_skills.append(skill)

    skill_weights = {
        skill: 1.0 if skill in evaluated_required_skills else 0.25
        for skill in evaluated_required_skills | preferred_skills
    }
    weighted_skill_denominator = sum(skill_weights.values())
    if weighted_skill_denominator:
        components["skills"] = sum(
            skill_weights[skill] * _skill_credit(
                evidence_by_skill.get(skill, []),
                requires_professional=skill in professional_skills,
            )
            for skill in skill_weights
        ) / weighted_skill_denominator
    if skill_credits or groups:
        group_credit_total = 0.0
        for group in groups:
            levels = set().union(*(_evidence_levels(evidence_by_skill.get(skill, [])) for skill in group))
            inferred = any(
                any(item.get("evidence_level") == "inferred" for item in evidence_by_skill.get(skill, []))
                for skill in group
            )
            state = "meets" if "professional_work" in levels else "insufficient_evidence" if levels or inferred else "does_not_meet"
            credit = 1.0 if state == "meets" else 0.10 if state == "insufficient_evidence" else 0.0
            group_credit_total += credit
            skill_requirement_details.append({
                "skill": " or ".join(sorted(group)),
                "requirement": "professional_experience_alternative_group",
                "status": state,
                "evidence_levels": sorted(levels),
                "supporting_evidence": [
                    entry for skill in group for entry in evidence_by_skill.get(skill, [])
                ],
            })
            if state == "does_not_meet":
                missing_required_skills.append(" or ".join(sorted(group)))
            elif state == "insufficient_evidence":
                insufficient_required_skills.append(" or ".join(sorted(group)))
                if levels:
                    listed_but_unproven_skills.extend(sorted(skill for skill in group if evidence_by_skill.get(skill)))
        required_denominator = len(skill_credits) + len(groups)
        if required_denominator:
            components["required_skill_coverage"] = (
                sum(credit for _, credit in skill_credits) + group_credit_total
            ) / required_denominator
    matched_skills = sorted(candidate_skills & all_job_skills)
    assessed_skills = evaluated_required_skills | preferred_skills
    missing_skills = sorted(skill for skill in assessed_skills if skill not in evidence_by_skill)
    relevant_inferred_skills = sorted(set(inferred_skills) & all_job_skills)

    target_roles = preferences.get("target_roles", [])
    role_matched = None if not target_roles else any(
        _title_matches_target(job.get("job_title", ""), role)
        for role in target_roles
    )
    if role_matched is not None:
        components["role"] = float(role_matched)

    minimum_experience = job.get("minimum_experience")
    maximum_experience = job.get("maximum_experience")
    experience_type = job.get("experience_requirement_type") or (
        "range" if minimum_experience is not None and maximum_experience is not None
        else "minimum" if minimum_experience is not None
        else "maximum" if maximum_experience is not None else "unspecified"
    )
    candidate_total_experience = infer_experience_years(candidate, today=today)
    candidate_backend_experience = infer_professional_backend_years(candidate, today=today)
    backend_required = bool(job.get("backend_experience_required"))
    experience_scope = job.get("experience_scope", "general")
    professional_required = bool(job.get("professional_experience_required"))
    experience_is_required = (
        backend_required or professional_required
        or minimum_experience is not None or maximum_experience is not None
    )
    if experience_scope == "backend":
        relevant_experience = candidate_backend_experience
    elif str(experience_scope).startswith("skill:"):
        relevant_experience = infer_professional_skill_years(
            candidate, str(experience_scope).split(":", 1)[1], today=today
        )
    else:
        relevant_experience = candidate_total_experience
    experience_status = None
    experience_fit = None
    if experience_is_required:
        if relevant_experience is None:
            # A known total-tenure shortfall is conclusive even when the JD
            # also scopes experience to a technology whose dated evidence is
            # unavailable.  Do not let scoped-evidence uncertainty turn a
            # mandatory minimum into an eligible result.
            if (
                minimum_experience is not None
                and candidate_total_experience is not None
                and candidate_total_experience < minimum_experience
                and not job.get("experience_requirement_preferred")
            ):
                experience_status = "does_not_meet"
                experience_fit = min(0.5, candidate_total_experience / max(minimum_experience, 0.1))
            else:
                experience_status = "insufficient_evidence"
                experience_fit = 0.10
        elif minimum_experience is not None and relevant_experience < minimum_experience:
            experience_status = "does_not_meet"
            experience_fit = min(0.5, relevant_experience / max(minimum_experience, 0.1))
        elif experience_type == "maximum" and maximum_experience is not None and relevant_experience > maximum_experience:
            experience_status = "does_not_meet"
            experience_fit = max(0.0, maximum_experience / relevant_experience)
        elif maximum_experience is not None and relevant_experience > maximum_experience:
            experience_status = "does_not_meet"
            experience_fit = max(0.75, maximum_experience / relevant_experience)
        elif job.get("backend_experience_level") == "strong" and backend_required:
            # Strength is qualitative and cannot be verified from dates alone.
            experience_status = "insufficient_evidence"
            experience_fit = 0.60
        else:
            experience_status = "meets"
            experience_fit = 1.0
        if job.get("experience_requirement_preferred") and experience_status != "meets":
            experience_fit = max(0.75, experience_fit)
        components["experience"] = experience_fit
    experience_matched = (
        True if experience_status == "meets"
        else False if experience_status == "does_not_meet"
        else None
    )
    backend_experience_status = experience_status if backend_required else None

    job_seniority = detect_seniority(
        job.get("job_title", ""), job.get("job_description", ""), job.get("seniority")
    )
    candidate_seniority = infer_candidate_seniority(candidate, candidate_total_experience)
    seniority_fit = _seniority_compatibility(candidate_seniority, job_seniority)
    if seniority_fit is not None:
        components["seniority"] = seniority_fit

    preferred_locations = {normalize_location(location) for location in preferences.get("preferred_locations", [])}
    job_location = normalize_location(job.get("location"))
    restrictions = {normalize_location(item) for item in job.get("location_restrictions", [])}
    location_known = bool(job_location or restrictions)
    if not preferred_locations:
        location_matched = None
    elif "remote" in job_location:
        location_matched = not restrictions or (
            any(item in {"india", "apac", "asia pacific", "worldwide", "anywhere"} for item in restrictions)
            and any(city in {"pune", "bangalore"} for city in preferred_locations)
        )
    elif job_location:
        location_matched = any(location in job_location or job_location in location for location in preferred_locations)
    else:
        location_matched = None
    if location_matched is not None and location_known:
        components["location"] = float(location_matched)

    expected_salary = preferences.get("minimum_salary_lpa")
    job_min_salary = job.get("minimum_salary_lpa")
    job_max_salary = job.get("maximum_salary_lpa")
    salary_score = None
    if expected_salary is not None and job_min_salary is not None:
        salary_score = 1.0 if job_min_salary >= expected_salary else 0.5 if job_max_salary is not None and job_max_salary >= expected_salary else 0.0
        components["salary"] = salary_score

    preferred_mode = str(preferences.get("work_mode", "Any") or "Any").lower().replace("on-site", "onsite")
    job_mode = str(job.get("work_mode") or "").lower()
    work_mode_matched = True if preferred_mode == "any" else None if not job_mode else preferred_mode == job_mode.replace("on-site", "onsite")
    if work_mode_matched is not None:
        components["work_mode"] = float(work_mode_matched)

    applicable_weight = sum(weights.get(name, 0) for name in components)
    earned_weight = sum(weights.get(name, 0) * value for name, value in components.items())
    total_score = earned_weight / applicable_weight * 100 if applicable_weight else None
    score_breakdown = {name: round(weights.get(name, 0) * value, 2) for name, value in components.items()}
    deductions = []
    if missing_required_skills:
        deductions.append({
            "component": "required_skill_coverage",
            "reason": "Required skill evidence is absent for: " + ", ".join(missing_required_skills),
            "points_lost": round(weights.get("required_skill_coverage", 0) * (1 - components.get("required_skill_coverage", 0)), 2),
        })
    if insufficient_required_skills or listed_but_unproven_skills:
        deductions.append({
            "component": "required_skill_coverage",
            "reason": "Professional use is not demonstrated for: " + ", ".join(sorted(set(insufficient_required_skills + listed_but_unproven_skills))),
            "points_lost": round(weights.get("required_skill_coverage", 0) * (1 - components.get("required_skill_coverage", 0)), 2),
        })
    if experience_status and experience_status != "meets":
        if experience_status == "insufficient_evidence":
            reason = (
                "Backend professional experience is not demonstrated in resume work history; total employment duration does not establish backend tenure."
                if backend_required else "Required experience is not demonstrated by dated resume work history."
            )
        else:
            scope_text = "backend professional" if experience_scope == "backend" else "total professional"
            preference_word = "preferred " if job.get("experience_requirement_preferred") else ""
            reason = f"Resume-supported {scope_text} experience is below or outside the {preference_word}stated requirement."
        deductions.append({
            "component": "experience",
            "reason": reason,
            "points_lost": round(weights.get("experience", 0) * (1 - (experience_fit or 0)), 2),
        })
    if seniority_fit is not None and seniority_fit < 1:
        deductions.append({
            "component": "seniority",
            "reason": f"Candidate level ({candidate_seniority}) differs from the detected {job_seniority} role level.",
            "points_lost": round(weights.get("seniority", 0) * (1 - seniority_fit), 2),
        })

    score_caps = []
    configured_weight = sum(weights.values())
    evidence_coverage = applicable_weight / configured_weight if configured_weight else 0
    if total_score is not None:
        if evidence_coverage < 0.40:
            score_caps.append((60, "Too few compatibility dimensions have resume or job evidence for a high-confidence score."))
        elif evidence_coverage < 0.60:
            score_caps.append((75, "Several key job requirements are unknown, so the score is capped for limited evidence."))
        elif evidence_coverage < 0.80:
            score_caps.append((85, "Some key job requirements are unknown, so the score is capped for limited evidence."))
    if experience_status == "does_not_meet" and not job.get("experience_requirement_preferred"):
        ratio_experience = relevant_experience if relevant_experience is not None else candidate_total_experience
        ratio = ratio_experience / minimum_experience if minimum_experience and ratio_experience is not None else 1
        score_caps.append((40 if minimum_experience and ratio < 0.5 else 55, "A mandatory experience requirement is not met."))
    elif experience_status == "insufficient_evidence" and experience_is_required and not job.get("experience_requirement_preferred"):
        score_caps.append((50 if backend_required else 60, "Mandatory experience is not demonstrated by resume evidence."))
    required_coverage = components.get("required_skill_coverage")
    if required_coverage is not None and required_coverage < 0.50:
        score_caps.append((60, "Less than half of required skill evidence is demonstrated in the resume."))
    elif insufficient_required_skills:
        score_caps.append((70, "One or more mandatory skills are listed but lack the required professional-work evidence."))
    if seniority_fit is not None and seniority_fit < 1:
        level_distance = abs(SENIORITY_RANK[candidate_seniority] - SENIORITY_RANK[job_seniority])
        score_caps.append((65 if level_distance >= 2 else 85, "Candidate and role seniority levels differ."))
    if total_score is not None and score_caps:
        cap, reason = min(score_caps, key=lambda item: item[0])
        if total_score > cap:
            deductions.append({"component": "score_cap", "reason": reason, "points_lost": round(total_score - cap, 2)})
            total_score = float(cap)

    skill_evidence_status = []
    for skill in sorted(all_job_skills):
        entries = evidence_by_skill.get(skill, [])
        required_professional = skill in professional_skills
        alternative_only = skill in grouped_professional_skills and skill not in required_skills and skill not in preferred_skills
        skill_evidence_status.append({
            "skill": skill,
            "requirement": "professional_experience_alternative" if alternative_only else "professional_experience" if required_professional else "required" if skill in required_skills else "preferred" if skill in preferred_skills else "mentioned",
            "status": _skill_status(skill, entries, required_professional),
            "eligibility_status": "needs_verification" if _skill_status(skill, entries, required_professional) == "does_not_meet" else _skill_status(skill, entries, required_professional),
            "evidence_levels": sorted(_evidence_levels(entries)),
            "supporting_evidence": entries,
        })

    group_statuses = []
    for group in groups:
        levels = set().union(*(_evidence_levels(evidence_by_skill.get(skill, [])) for skill in group))
        state = "meets" if "professional_work" in levels else "insufficient_evidence" if levels else "does_not_meet"
        group_statuses.append({
            "skills": sorted(group),
            "status": state,
            "professional_experience_years_by_skill": {
                skill: infer_professional_skill_years(candidate, skill, today=today)
                for skill in sorted(group)
            },
            "supporting_evidence": [entry for skill in group for entry in evidence_by_skill.get(skill, [])],
        })

    # Eligibility is evaluated independently from the weighted compatibility score.
    from eligibility_engine import determine_job_eligibility, evaluate_education
    from jd_requirements import extract_education_requirement

    requirement_evaluations = []
    education_req = job.get("education_requirement") or extract_education_requirement(job.get("job_description", ""))
    education_result = evaluate_education(education_req, candidate.get("education", []))
    if education_result.get("is_mandatory"):
        requirement_evaluations.append({**education_result, "requirement_name": "Education"})

    for detail in skill_requirement_details:
        requirement = detail.get("requirement")
        if normalize_skill(detail.get("skill", "")) in grouped_general_skills:
            continue
        if requirement in {"required", "professional_experience", "professional_experience_alternative_group"}:
            requirement_evaluations.append({
                "requirement_name": detail.get("skill", "Skill"),
                # Legacy report fields describe absence as missing; eligibility must
                # treat resume silence as unknown unless there is affirmative failure evidence.
                "status": "needs_verification" if detail.get("status") in {"does_not_meet", "insufficient_evidence"} else "meets",
                "is_mandatory": True,
                "reason": ("Candidate evidence demonstrates this requirement." if detail.get("status") == "meets"
                           else "Resume evidence is insufficient to confirm this requirement." if detail.get("status") == "insufficient_evidence"
                           else "No qualifying evidence was found."),
                "source_text": (job.get("skill_sources") or {}).get(detail.get("skill"), ""),
            })
    for group in general_alternative_groups:
        entries = [item for skill in group for item in evidence_by_skill.get(skill, [])]
        levels = _evidence_levels(entries)
        status = "meets" if levels else "insufficient_evidence"
        requirement_evaluations.append({
            "requirement_name": " OR ".join(sorted(group)), "status": status,
            "is_mandatory": True, "is_group": True,
            "reason": "At least one alternative has resume evidence." if levels else "No resume evidence confirms any accepted alternative.",
            "source_text": next((item.get("source_text", "") for item in job.get("alternative_skill_groups", []) if set(map(normalize_skill, item.get("skills", []))) == set(group)), ""),
        })
    if experience_is_required and not job.get("experience_requirement_preferred"):
        requirement_evaluations.append({
            "requirement_name": "Professional experience",
            "status": "needs_verification" if experience_status == "insufficient_evidence" else experience_status,
            "is_mandatory": True,
            "reason": "Experience was evaluated from dated, relevant work history." if experience_status == "meets" else "Experience is below the stated minimum." if experience_status == "does_not_meet" else "Relevant dated experience is not established.",
            "source_text": job.get("experience_source_text", ""),
        })
    eligibility = determine_job_eligibility(requirement_evaluations)
    requirement_diagnostics = {
        "mandatory_extracted": len(requirement_evaluations),
        "preferred_extracted": len(preferred_skills),
        "mentioned_not_classified_as_required": len(job.get("other_skills", [])),
        "assessed": len(requirement_evaluations),
        "needs_verification": len(eligibility["unverified_mandatory_requirements"]),
        "failed": len(eligibility["failed_mandatory_requirements"]),
        "coverage_ratio": round(len(requirement_evaluations) / len(requirement_evaluations), 3) if requirement_evaluations else None,
        "evidence_sufficiency_ratio": round(len(eligibility["satisfied_requirements"]) / len(requirement_evaluations), 3) if requirement_evaluations else None,
    }

    return {
        "scoring_version": 4,
        "job_title": job.get("job_title"),
        "company": job.get("company"),
        "match_score": round(total_score, 2) if total_score is not None else None,
        "score_breakdown": score_breakdown,
        "score_coverage": round(applicable_weight, 2),
        "evidence_coverage_ratio": round(evidence_coverage, 3),
        "score_weights": weights,
        "score_deductions": deductions,
        "score_basis": "Resume-evidence weighted compatibility, not a hiring probability. Listed skills, projects, and professional work receive distinct credit.",
        "matched_skills": matched_skills,
        "skill_evidence": {skill: evidence_by_skill.get(skill, []) for skill in matched_skills},
        "skill_requirement_details": skill_evidence_status,
        "professional_skill_groups": group_statuses,
        "missing_skills": missing_skills,
        "required_skills": sorted(evaluated_required_skills),
        "preferred_skills": sorted(preferred_skills),
        "matched_required_skills": sorted(matched_required_skills),
        "missing_required_skills": sorted(set(missing_required_skills)),
        "insufficient_required_skills": sorted(set(insufficient_required_skills)),
        "listed_but_unproven_skills": sorted(set(listed_but_unproven_skills)),
        "missing_preferred_skills": sorted(missing_preferred_skills),
        "inferred_skills": relevant_inferred_skills,
        "role_matched": role_matched,
        "location_matched": location_matched,
        "salary_matched": None if salary_score is None else salary_score > 0,
        "candidate_total_experience_years": candidate_total_experience,
        "candidate_experience_years_estimate": candidate_total_experience,
        "candidate_backend_experience_years": candidate_backend_experience,
        "experience_status": experience_status,
        "experience_matched": experience_matched,
        "experience_fit": experience_fit,
        "experience_requirement_type": experience_type,
        "experience_scope": experience_scope,
        "minimum_experience": minimum_experience,
        "maximum_experience": maximum_experience,
        "backend_experience_status": backend_experience_status,
        "backend_experience_required": backend_required,
        "candidate_seniority": candidate_seniority,
        "job_seniority": job_seniority,
        "seniority_matched": None if seniority_fit is None else seniority_fit == 1,
        "work_mode_matched": work_mode_matched,
        "eligibility": eligibility["eligibility"],
        "eligibility_explanation": eligibility["eligibility_explanation"],
        "eligibility_requirements": requirement_evaluations,
        "failed_mandatory_requirements": eligibility["failed_mandatory_requirements"],
        "unverified_mandatory_requirements": eligibility["unverified_mandatory_requirements"],
        "requirement_diagnostics": requirement_diagnostics,
    }


def main():

    for file_path in [PROFILE_FILE, PREFERENCES_FILE, JOB_FILE]:
        if not file_path.exists():
            print(f"Required file not found: {file_path}")
            return

    candidate = load_json(PROFILE_FILE)
    preferences = load_json(PREFERENCES_FILE)
    job = load_json(JOB_FILE)
    report = calculate_job_match(candidate, preferences, job)

    print("\n========== JOB MATCH REPORT ==========")
    print(json.dumps(report, indent=4, ensure_ascii=False))


if __name__ == "__main__":
    main()
