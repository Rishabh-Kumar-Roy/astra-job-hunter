"""Eligibility evaluation engine for AI Job Hunter.

Implements strict three-state requirement evaluation:
- MEETS: candidate satisfies requirement with verified evidence
- DOES_NOT_MEET: candidate definitively fails mandatory requirement
- NEEDS_VERIFICATION: insufficient evidence to confirm, but no definitive failure

Overall Job Eligibility:
- ELIGIBLE: All mandatory requirements are MEETS
- NEEDS_VERIFICATION: At least one mandatory requirement is NEEDS_VERIFICATION (none DOES_NOT_MEET)
- INELIGIBLE: At least one mandatory requirement is DOES_NOT_MEET
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple


DEGREE_RANK = {
    "phd": 4,
    "doctorate": 4,
    "ph.d": 4,
    "master": 3,
    "masters": 3,
    "m.tech": 3,
    "mtech": 3,
    "ms": 3,
    "m.s": 3,
    "bachelor": 2,
    "bachelors": 2,
    "b.tech": 2,
    "btech": 2,
    "bs": 2,
    "b.s": 2,
    "b.e": 2,
    "be": 2,
    "diploma": 1,
    "high_school": 0,
}

STEM_FIELDS = {
    "computer science", "cs", "computer engineering", "software engineering", "se",
    "information technology", "it", "data science", "artificial intelligence", "ai",
    "machine learning", "ml", "applied mathematics", "mathematics", "statistics",
    "computational biology", "electrical engineering", "electronics",
}


def parse_degree_level(degree_text: str) -> Tuple[int, str]:
    if not degree_text:
        return 0, "unspecified"
    lowered = str(degree_text).lower()
    for key, rank in DEGREE_RANK.items():
        if re.search(r"\b" + re.escape(key) + r"\b", lowered):
            return rank, key
    return 0, "unspecified"


def is_stem_field(degree_text: str) -> bool:
    if not degree_text:
        return True  # If field not specified, don't penalize
    lowered = str(degree_text).lower()
    return any(field in lowered for field in STEM_FIELDS)


def evaluate_education(job_education_req: Dict[str, Any], candidate_education: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Evaluate candidate education against job educational requirements.

    Status returns: meets, does_not_meet, or needs_verification.
    """
    if not job_education_req or not job_education_req.get("required"):
        return {
            "status": "meets",
            "requirement_name": "Education",
            "required_level": "unspecified",
            "is_mandatory": False,
            "reason": "No mandatory education requirement specified in job description.",
            "source_text": job_education_req.get("source_text", ""),
        }

    required_level = job_education_req.get("minimum_level", "unspecified")
    min_rank = DEGREE_RANK.get(required_level.lower(), 0)
    is_mandatory = job_education_req.get("is_mandatory", True)
    accepts_recent_grad = job_education_req.get("accepts_recent_grad", False)
    accepts_final_year = job_education_req.get("accepts_final_year", False)
    accepts_equivalent_exp = job_education_req.get("accepts_equivalent_experience", False)
    source_text = job_education_req.get("source_text", "")

    if not candidate_education:
        return {
            "status": "needs_verification" if is_mandatory else "meets",
            "requirement_name": "Education",
            "required_level": required_level,
            "is_mandatory": is_mandatory,
            "reason": "Candidate profile contains no documented education details.",
            "source_text": source_text,
        }

    candidate_degrees = []
    for edu in candidate_education:
        deg = edu.get("degree") or ""
        rank, label = parse_degree_level(deg)
        year = str(edu.get("graduation_year") or "")
        candidate_degrees.append({
            "degree": deg,
            "rank": rank,
            "label": label,
            "year": year,
            "institution": edu.get("institution", ""),
        })

    max_candidate_deg = max(candidate_degrees, key=lambda d: d["rank"])
    candidate_rank = max_candidate_deg["rank"]

    # Check for intern / recent grad clauses
    if accepts_recent_grad or accepts_final_year:
        # Check graduation year or student status
        # If candidate has a degree or is graduating, meets
        if candidate_rank >= DEGREE_RANK.get("bachelor", 2):
            return {
                "status": "meets",
                "requirement_name": "Education",
                "required_level": required_level,
                "is_mandatory": is_mandatory,
                "reason": f"Candidate possesses {max_candidate_deg['degree']}, satisfying student/recent graduate criteria.",
                "source_text": source_text,
            }

    if candidate_rank >= min_rank and min_rank > 0:
        return {
            "status": "meets",
            "requirement_name": "Education",
            "required_level": required_level,
            "is_mandatory": is_mandatory,
            "reason": f"Candidate holds {max_candidate_deg['degree']} which meets or exceeds required {required_level}.",
            "source_text": source_text,
        }

    # If candidate degree is strictly below mandatory requirement (e.g. B.Tech when PhD is required)
    if candidate_rank < min_rank and min_rank > 0:
        if is_mandatory:
            return {
                "status": "does_not_meet",
                "requirement_name": "Education",
                "required_level": required_level,
                "is_mandatory": True,
                "reason": f"Job mandates {required_level.upper()}, but candidate's highest confirmed qualification is {max_candidate_deg['degree'] or 'Bachelor level'}.",
                "source_text": source_text,
            }
        else:
            return {
                "status": "needs_verification" if not accepts_equivalent_exp else "meets",
                "requirement_name": "Education",
                "required_level": required_level,
                "is_mandatory": False,
                "reason": f"Preferred education {required_level} not held, but non-mandatory.",
                "source_text": source_text,
            }

    return {
        "status": "meets",
        "requirement_name": "Education",
        "required_level": required_level,
        "is_mandatory": is_mandatory,
        "reason": "Education criteria satisfied.",
        "source_text": source_text,
    }


def evaluate_experience_requirement(
    req: Dict[str, Any],
    candidate_total_years: Optional[float],
    candidate_backend_years: Optional[float],
    candidate_skill_years_fn: Any,
) -> Dict[str, Any]:
    """Evaluate experience requirement (total, backend, or skill-specific)."""
    min_exp = req.get("minimum_years")
    max_exp = req.get("maximum_years")
    scope = req.get("scope", "general")  # 'general', 'backend', or specific skill
    is_mandatory = req.get("is_mandatory", True)
    source_text = req.get("source_text", "")
    req_name = req.get("name", "Years of Experience")

    if scope == "backend":
        cand_exp = candidate_backend_years
    elif scope != "general" and callable(candidate_skill_years_fn):
        cand_exp = candidate_skill_years_fn(scope)
    else:
        cand_exp = candidate_total_years

    if min_exp is None and max_exp is None:
        return {
            "status": "meets",
            "requirement_name": req_name,
            "is_mandatory": is_mandatory,
            "reason": "No explicit experience bounds specified.",
            "source_text": source_text,
        }

    if cand_exp is None:
        status = "does_not_meet" if (is_mandatory and candidate_total_years is not None and candidate_total_years < (min_exp or 0)) else "needs_verification"
        return {
            "status": status,
            "requirement_name": req_name,
            "is_mandatory": is_mandatory,
            "reason": f"Candidate has no verified dated experience records for {scope} scope (required: {min_exp}+ yrs).",
            "source_text": source_text,
            "candidate_value": None,
            "required_min": min_exp,
            "required_max": max_exp,
        }

    # Minimum experience check
    if min_exp is not None and cand_exp < min_exp:
        status = "does_not_meet" if is_mandatory else "needs_verification"
        return {
            "status": status,
            "requirement_name": req_name,
            "is_mandatory": is_mandatory,
            "reason": f"Candidate has {cand_exp:.2f} yrs of {scope} experience, falling short of {min_exp}+ yrs required.",
            "source_text": source_text,
            "candidate_value": cand_exp,
            "required_min": min_exp,
            "required_max": max_exp,
        }

    # Maximum experience check
    if max_exp is not None and cand_exp > max_exp:
        status = "does_not_meet" if is_mandatory else "needs_verification"
        return {
            "status": status,
            "requirement_name": req_name,
            "is_mandatory": is_mandatory,
            "reason": f"Candidate has {cand_exp:.2f} yrs, exceeding the specified maximum of {max_exp} yrs.",
            "source_text": source_text,
            "candidate_value": cand_exp,
            "required_min": min_exp,
            "required_max": max_exp,
        }

    return {
        "status": "meets",
        "requirement_name": req_name,
        "is_mandatory": is_mandatory,
        "reason": f"Candidate has {cand_exp:.2f} yrs of {scope} experience, satisfying the requirement.",
        "source_text": source_text,
        "candidate_value": cand_exp,
        "required_min": min_exp,
        "required_max": max_exp,
    }


def evaluate_alternative_group(
    group: List[str],
    evidence_by_skill: Dict[str, List[Dict[str, Any]]],
    is_mandatory: bool = True,
    requires_professional: bool = False,
    source_text: str = "",
) -> Dict[str, Any]:
    """Evaluate an OR condition group (e.g. Django OR Flask). Satisfied if at least ONE meets."""
    group_name = " OR ".join(group)
    satisfied_by = []
    verification_needed = []

    for skill in group:
        entries = evidence_by_skill.get(skill.lower(), [])
        levels = {e.get("evidence_level") for e in entries if e.get("verified", True)}
        if requires_professional:
            if "professional_work" in levels:
                satisfied_by.append((skill, "professional_work"))
            elif levels or any(e.get("evidence_level") == "inferred" for e in entries):
                verification_needed.append(skill)
        else:
            if levels:
                satisfied_by.append((skill, list(levels)[0]))
            elif any(e.get("evidence_level") == "inferred" for e in entries):
                verification_needed.append(skill)

    if satisfied_by:
        return {
            "status": "meets",
            "requirement_name": group_name,
            "is_mandatory": is_mandatory,
            "is_group": True,
            "alternatives": group,
            "satisfied_by": [s[0] for s in satisfied_by],
            "reason": f"Satisfied via evidence for alternative: {', '.join(s[0] for s in satisfied_by)}.",
            "source_text": source_text,
        }
    elif verification_needed:
        return {
            "status": "needs_verification",
            "requirement_name": group_name,
            "is_mandatory": is_mandatory,
            "is_group": True,
            "alternatives": group,
            "satisfied_by": [],
            "reason": f"Possible match requiring verification in: {', '.join(verification_needed)}.",
            "source_text": source_text,
        }
    else:
        return {
            "status": "does_not_meet" if is_mandatory else "needs_verification",
            "requirement_name": group_name,
            "is_mandatory": is_mandatory,
            "is_group": True,
            "alternatives": group,
            "satisfied_by": [],
            "reason": f"No evidence found in candidate profile for any alternative ({group_name}).",
            "source_text": source_text,
        }


def determine_job_eligibility(requirements_evaluations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate all requirement evaluations into an overall eligibility decision.

    Returns:
    - eligibility: "ELIGIBLE" | "NEEDS_VERIFICATION" | "INELIGIBLE"
    - failed_mandatory_requirements: [...]
    - unverified_mandatory_requirements: [...]
    - satisfied_requirements: [...]
    - eligibility_explanation: clear explanation of the decision
    """
    failed_mandatory = []
    unverified_mandatory = []
    satisfied = []
    preferred_gaps = []

    for req in requirements_evaluations:
        status = req.get("status")
        is_mand = req.get("is_mandatory", True)

        if status == "meets":
            satisfied.append(req)
        elif status == "does_not_meet":
            if is_mand:
                failed_mandatory.append(req)
            else:
                preferred_gaps.append(req)
        elif status == "needs_verification":
            if is_mand:
                unverified_mandatory.append(req)
            else:
                preferred_gaps.append(req)

    if failed_mandatory:
        eligibility = "INELIGIBLE"
        reasons = [f"- {r.get('requirement_name')}: {r.get('reason')}" for r in failed_mandatory]
        explanation = "Job is INELIGIBLE because one or more mandatory requirements are definitively not met:\n" + "\n".join(reasons)
    elif unverified_mandatory:
        eligibility = "NEEDS_VERIFICATION"
        reasons = [f"- {r.get('requirement_name')}: {r.get('reason')}" for r in unverified_mandatory]
        explanation = "Job NEEDS VERIFICATION because some mandatory requirements lack sufficient resume evidence:\n" + "\n".join(reasons)
    else:
        eligibility = "ELIGIBLE"
        explanation = "Candidate is confirmed ELIGIBLE for this position; all mandatory requirements are satisfied with verified evidence."

    return {
        "eligibility": eligibility,
        "is_eligible": eligibility == "ELIGIBLE",
        "needs_verification": eligibility == "NEEDS_VERIFICATION",
        "is_ineligible": eligibility == "INELIGIBLE",
        "failed_mandatory_requirements": failed_mandatory,
        "unverified_mandatory_requirements": unverified_mandatory,
        "satisfied_requirements": satisfied,
        "preferred_gaps": preferred_gaps,
        "eligibility_explanation": explanation,
    }
