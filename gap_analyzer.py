
from profile import SKILL_PROFILE
from skill_descriptions import SKILL_DESCRIPTIONS


def analyze_skill_gaps(required_skills):

    results = {
        "matched": [],
        "gaps": [],
        "unknown": []
    }

    for skill in required_skills:

        proficiency = SKILL_PROFILE.get(skill)

        if skill not in SKILL_PROFILE or proficiency is None:

            results["unknown"].append({
                "skill": skill,
                "description": SKILL_DESCRIPTIONS.get(
                    skill, "No description available."
                ),
                "status": "Not assessed"
            })

        elif proficiency >= 7:

            results["matched"].append({
                "skill": skill,
                "proficiency": proficiency
            })

        else:

            results["gaps"].append({
                "skill": skill,
                "proficiency": proficiency
            })

    return results
