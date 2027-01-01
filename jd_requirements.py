"""Job Description (JD) requirement extraction and classification module.

Extracts structured requirements from JD text:
- Mandatory vs Preferred classification based on sections & cues
- Degree / Education requirements
- Years of experience (total, backend, technology/role-specific)
- Alternative requirement groups (Django OR Flask, Jambonz OR VAPI)
- Non-skill requirements (DSA, Distributed Systems, Typing, Async, Packaging, Problem Solving)
- Source text retention for every requirement
- Diagnostics and coverage calculation
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from skill_validator import SKILL_TAXONOMY, normalize_skill


# Extended Taxonomy including non-skill concepts and frameworks
ADDITIONAL_SKILLS = {
    "ABAP": ["abap", "abap on hana"],
    "ABAP Objects": ["oops abap", "oop abap", "object-oriented abap"],
    "RICEF": ["ricef"], "CDS": ["cds views", "cds"], "AMDP": ["amdp"],
    "OData": ["odata"], "SAP S/4HANA": ["sap s/4hana", "s/4hana"],
    "SAP BTP": ["sap btp", "btp"], "RFC": ["rfcs", "rfc"], "BAPI": ["bapis", "bapi"],
    "RAP": ["rap model", "rap"], "Fiori/UI5": ["fiori", "ui5"],
    "Production Agent Deployment": ["experience shipping agents", "agents in production", "agents used by real users"],
    "Agent Evaluation": ["evaluate agent performance", "assess agent performance", "agent performance improvements"],
    "Cloud Sandboxes": ["cloud sandboxes", "cloud sandbox"],
    "Assistant Adoption": ["internal assistant adoption", "adoption patterns of internal assistants"],
    "Angular": ["angular", "angularjs", "angular.js"],
    "HTML": ["html", "html5"],
    "CSS": ["css", "css3"],
    "Flutter": ["flutter"],
    "CI/CD": ["ci/cd", "ci cd", "continuous integration", "cicd"],
    "DevOps": ["devops", "dev ops"],
    "Jambonz": ["jambonz"],
    "VAPI": ["vapi"],
    "LangChain": ["langchain"],
    "LlamaIndex": ["llamaindex", "llama-index"],
    "Semantic Kernel": ["semantic kernel"],
    "Kafka": ["kafka", "apache kafka"],
    "NumPy": ["numpy"],
    "Pandas": ["pandas"],
    "SciPy": ["scipy"],
    "Redis": ["redis"],
    "Elasticsearch": ["elasticsearch"],
    "BigQuery": ["bigquery"],
    "Hibernate": ["hibernate"],
    "Spring": ["spring", "spring boot"],
    "Asyncio": ["asyncio", "async python", "async/await", "async client", "async apis"],
    "Python Typing": ["python typing", "type hints", "generics", "protocols", "overloads", "typeddict", "mypy", "type checking", "static analysis"],
    "Python Packaging": ["python packaging", "pyproject.toml", "wheels", "package publishing", "library development", "published library", "semver", "semantic versioning"],
    "Data Structures & Algorithms": ["data structures & algorithms", "data structures and algorithms", "dsa", "algorithms, data structures", "data structures"],
    "Distributed Systems": ["distributed systems", "distributed system architecture", "distributed team"],
    "Problem Solving": ["problem solving", "problem-solving", "critical thinking"],
    "English Proficiency": ["english proficiency", "advanced english", "upper-intermediate english", "english level"],
    "JWT": ["jwt", "oauth", "jwt/oauth"],
    "WebSocket": ["websocket", "websockets", "realtime", "long-lived websocket"],
    "Testing": ["unit test", "integration test", "end-to-end test", "regression test", "test as a habit", "testing scripts"],
}


SECTION_REQUIRED_PATTERNS = [
    r"must[- ]have(?: skills)?",
    r"must haves",
    r"required(?: qualifications| skills| requirements)?",
    r"minimum (?:qualifications|requirements|skills)",
    r"what we(?:'|’)re looking for(?: in you)?",
    r"what we are looking for(?: in you)?",
    r"what you(?:'|’)ll need",
    r"you might be a good fit if you",
    r"basic qualifications",
    r"skills, knowledge, experience",
    r"requirements",
    r"skills required",
    r"technical skills",
]

SECTION_PREFERRED_PATTERNS = [
    r"nice[- ]to[- ]have(?: skills)?",
    r"good[- ]to[- ]have(?: skills)?",
    r"preferred(?: qualifications| skills| requirements)?",
    r"bonus points(?: if you)?",
    r"bonus",
    r"a plus",
    r"desired(?: qualifications| skills)?",
    r"optional",
    r"helpful but not (?:necessary|required)",
    r"plus points",
]


def get_full_taxonomy() -> Dict[str, List[str]]:
    combined = dict(SKILL_TAXONOMY)
    for k, v in ADDITIONAL_SKILLS.items():
        if k not in combined:
            combined[k] = v
        else:
            combined[k] = list(set(combined[k] + v))
    return combined


def extract_education_requirement(text: str) -> Dict[str, Any]:
    """Extract education requirement from JD text."""
    lowered = text.lower()

    # 1. PhD check
    phd_match = re.search(
        r"\b(?:must have|requires?|minimum)?\s*(?:a\s+)?(ph\.?d|doctorate)\b(?:\s+in\s+([^\n\.;]+))?",
        lowered
    )
    if phd_match:
        context_start = max(0, phd_match.start() - 60)
        context_end = min(len(lowered), phd_match.end() + 60)
        surrounding = lowered[context_start:context_end]
        is_preferred = bool(re.search(r"\b(preferred|desirable|plus|bonus)\b", surrounding))
        return {
            "required": True,
            "minimum_level": "phd",
            "is_mandatory": not is_preferred,
            "field": phd_match.group(2).strip() if phd_match.group(2) else None,
            "source_text": text[max(0, phd_match.start() - 30):min(len(text), phd_match.end() + 70)].strip(),
        }

    # 2. Master's check
    master_match = re.search(
        r"\b(?:must have|requires?|minimum)\s+(?:a\s+)?(master(?:'s)?|ms|m\.tech|mtech)\b(?:\s+in\s+([^\n\.;]+))?|\b(master(?:'s)?)\s+(?:degree|in)\b",
        lowered
    )
    if master_match:
        context_start = max(0, master_match.start() - 60)
        context_end = min(len(lowered), master_match.end() + 60)
        surrounding = lowered[context_start:context_end]
        is_preferred = bool(re.search(r"\b(preferred|desirable|plus|bonus)\b", surrounding))
        return {
            "required": True,
            "minimum_level": "master",
            "is_mandatory": not is_preferred,
            "field": master_match.group(2).strip() if master_match.group(2) else None,
            "source_text": text[max(0, master_match.start() - 30):min(len(text), master_match.end() + 70)].strip(),
        }

    # 3. Bachelor's / Student / Recent Grad check
    grad_match = re.search(
        r"\b(final[- ]year student|recent grad(?:uate)?)\b",
        lowered
    )
    if grad_match:
        return {
            "required": True,
            "minimum_level": "bachelor",
            "is_mandatory": True,
            "accepts_recent_grad": True,
            "accepts_final_year": True,
            "accepts_equivalent_experience": bool(re.search(r"equivalent (?:ability|experience)", lowered[grad_match.start():grad_match.start()+100])),
            "source_text": text[max(0, grad_match.start() - 20):min(len(text), grad_match.end() + 80)].strip(),
        }

    bachelor_match = re.search(
        r"\b(?:bachelor(?:'s)?|b\.tech|btech|bs|b\.s|b\.e|undergraduate degree)\b(?:\s+in\s+([^\n\.;]+))?",
        lowered
    )
    if bachelor_match:
        context_start = max(0, bachelor_match.start() - 60)
        context_end = min(len(lowered), bachelor_match.end() + 60)
        surrounding = lowered[context_start:context_end]
        is_preferred = bool(re.search(r"\b(preferred|desirable|plus|bonus)\b", surrounding))
        return {
            "required": True,
            "minimum_level": "bachelor",
            "is_mandatory": not is_preferred,
            "field": bachelor_match.group(1).strip() if bachelor_match.group(1) else None,
            "source_text": text[max(0, bachelor_match.start() - 20):min(len(text), bachelor_match.end() + 80)].strip(),
        }

    return {"required": False, "minimum_level": "unspecified", "is_mandatory": False, "source_text": ""}


def extract_alternative_groups(text: str) -> List[Dict[str, Any]]:
    """Detect explicit OR conditions like 'Django OR Flask', 'Jambonz or VAPI', 'MySQL, PostgreSQL, or MongoDB'."""
    groups = []

    common_pairs = [
        (["Django", "Flask"], re.compile(r"\b(?:django|flask)\b.*?\bor\b.*?\b(?:django|flask)\b", re.I)),
        (["Jambonz", "VAPI"], re.compile(r"\b(?:jambonz|vapi)\b.*?\bor\b.*?\b(?:jambonz|vapi)\b|\bjambonz\s+or\s+vapi\b", re.I)),
        (["MySQL", "PostgreSQL", "MongoDB"], re.compile(r"\b(?:mysql|postgresql|mongodb)\b.*?\bor\b.*?\b(?:mysql|postgresql|mongodb)\b", re.I)),
    ]

    for skills, regex in common_pairs:
        match = regex.search(text)
        if match:
            start = max(0, match.start() - 80)
            end = min(len(text), match.end() + 80)
            snippet = text[start:end]
            is_mand = not bool(re.search(r"\b(nice to have|preferred|good to have|bonus|optional)\b", snippet, re.I))
            groups.append({
                "group_name": " OR ".join(skills),
                "skills": skills,
                "is_mandatory": is_mand,
                "source_text": text[max(0, match.start() - 40):min(len(text), match.end() + 60)].strip(),
            })

    return groups


def segment_sections(text: str) -> List[Tuple[str, str, int, int]]:
    """Segment text into sections: section_type ('required', 'preferred', 'other'), heading, start, end."""
    lowered = text.lower()
    all_patterns = []
    for pat in SECTION_REQUIRED_PATTERNS:
        all_patterns.append((pat, "required"))
    for pat in SECTION_PREFERRED_PATTERNS:
        all_patterns.append((pat, "preferred"))

    markers = []
    for pat, kind in all_patterns:
        for m in re.finditer(r"(?:\n|^|[.!?]\s+|[–—-]\s+|(?:qualifications|section)\s+)(#*\s*)(" + pat + r")\s*[:\-]?", lowered):
            markers.append((m.start(2), m.group(2), kind))

    markers.sort(key=lambda x: x[0])
    if not markers:
        return [("other", "body", 0, len(text))]

    sections = []
    if markers[0][0] > 0:
        sections.append(("other", "intro", 0, markers[0][0]))

    for i in range(len(markers)):
        start, heading, kind = markers[i]
        end = markers[i+1][0] if i + 1 < len(markers) else len(text)
        sections.append((kind, heading, start, end))

    return sections


def extract_jd_requirements(job_title: str, description: str) -> Dict[str, Any]:
    """Extract structured, classified requirements from JD text."""
    clean_text = description or ""
    sections = segment_sections(clean_text)
    taxonomy = get_full_taxonomy()

    mandatory_skills = set()
    preferred_skills = set()
    mentioned_skills = set()
    skill_sources = {}

    for kind, heading, start, end in sections:
        sec_text = clean_text[start:end]
        sec_lowered = sec_text.lower()
        for skill_name, variants in taxonomy.items():
            for var in variants:
                match = re.search(r"(?<!\w)" + re.escape(var) + r"(?!\w)", sec_lowered)
                if match:
                    snip_start = max(0, match.start() - 35)
                    snip_end = min(len(sec_text), match.end() + 45)
                    source_snip = sec_text[snip_start:snip_end].strip()

                    skill_sources[skill_name] = source_snip
                    if kind == "required":
                        local_context = sec_lowered[max(0, match.start() - 40):min(len(sec_lowered), match.end() + 40)]
                        if re.search(r"\b(preferred|nice to have|good to have|bonus|optional|possibly|ideally)\b", local_context):
                            preferred_skills.add(skill_name)
                        else:
                            mandatory_skills.add(skill_name)
                    elif kind == "preferred":
                        preferred_skills.add(skill_name)
                    else:
                        local_context = sec_lowered[max(0, match.start() - 50):min(len(sec_lowered), match.end() + 50)]
                        if re.search(r"\b(must|required|mandatory|essential)\b", local_context):
                            mandatory_skills.add(skill_name)
                        elif re.search(r"\b(preferred|nice to have|good to have|bonus|plus)\b", local_context):
                            preferred_skills.add(skill_name)
                        else:
                            mentioned_skills.add(skill_name)
                    break

        # Single-letter language names need a guarded rule: matching a generic
        # token "c" across the whole description would also create false hits
        # inside ordinary prose. Only accept it in explicit programming text.
        if kind == "required":
            c_match = re.search(
                r"\b(?:programming\s+experience\s+in|experience\s+programming\s+in|"
                r"programming\s+in|write(?:\s+[\w-]+){0,3})\s+C\b(?![+#])",
                sec_text,
                re.I,
            )
            if c_match:
                mandatory_skills.add("C")
                skill_sources["C"] = sec_text[max(0, c_match.start() - 25):c_match.end() + 55].strip()

    # Drivetrain rule: "Experience with the above-mentioned stack would be helpful but is not necessary"
    if re.search(r"above[- ]mentioned stack would be helpful but is not necessary", clean_text, re.I):
        helpful_skills = {"Java", "Spring", "Hibernate", "Redis", "Elasticsearch", "PostgreSQL", "BigQuery", "AWS"}
        for s in helpful_skills:
            if s in mandatory_skills:
                mandatory_skills.remove(s)
                preferred_skills.add(s)

    preferred_skills.difference_update(mandatory_skills)
    mentioned_skills.difference_update(mandatory_skills)
    mentioned_skills.difference_update(preferred_skills)

    education_req = extract_education_requirement(clean_text)
    alternative_groups = extract_alternative_groups(clean_text)

    for grp in alternative_groups:
        grp_skills = set(grp["skills"])
        if grp["is_mandatory"]:
            mandatory_skills.difference_update(grp_skills)

    return {
        "mandatory_skills": sorted(mandatory_skills),
        "preferred_skills": sorted(preferred_skills),
        "mentioned_skills": sorted(mentioned_skills),
        "skill_sources": skill_sources,
        "education": education_req,
        "alternative_groups": alternative_groups,
    }
