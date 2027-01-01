
import json
from pathlib import Path


PROFILE_FILE = Path("candidate_profile.json")
PREFERENCES_FILE = Path("candidate_preferences.json")


def get_list_input(question):
    value = input(question).strip()

    if not value:
        return []

    return [item.strip() for item in value.split(",") if item.strip()]

def normalize_location(location):
    aliases = {
        "banglore": "Bangalore",
        "bengaluru": "Bangalore",
        "pune": "Pune"
    }

    cleaned = location.strip().lower()
    return aliases.get(cleaned, location.strip().title())
def collect_preferences():

    print("\n========== JOB PREFERENCES ==========")

    target_roles = get_list_input(
        "Target job roles (comma-separated): "
    )

    preferred_locations = [
    normalize_location(location)
    for location in get_list_input(
        "Preferred locations (comma-separated): "
    )
]

    salary_input = input(
        "Minimum expected salary in LPA: "
    ).strip()

    min_salary_lpa = None

    if salary_input:
        try:
            min_salary_lpa = float(salary_input)

            if min_salary_lpa < 0:
                raise ValueError

        except ValueError:
            print("Invalid salary. Saving as unknown.")
            min_salary_lpa = None

    work_mode = input(
        "Work mode (Remote / Hybrid / On-site / Any): "
    ).strip()

    valid_modes = ["remote", "hybrid", "on-site", "any"]

    if work_mode.lower() not in valid_modes:
        print("Invalid work mode. Saving as Any.")
        work_mode = "Any"
    else:
        work_mode = work_mode.title()

    return {
        "target_roles": target_roles,
        "preferred_locations": preferred_locations,
        "minimum_salary_lpa": min_salary_lpa,
        "work_mode": work_mode
    }


def main():

    if not PROFILE_FILE.exists():
        print("Candidate profile not found.")
        print("Run candidate_extractor.py first.")
        return

    with open(PROFILE_FILE, "r", encoding="utf-8") as file:
        candidate_profile = json.load(file)

    preferences = collect_preferences()

    with open(PREFERENCES_FILE, "w", encoding="utf-8") as file:
        json.dump(preferences, file, indent=4, ensure_ascii=False)

    complete_profile = {
        "candidate": candidate_profile,
        "job_preferences": preferences
    }

    print("\n========== COMPLETE CANDIDATE PROFILE ==========")

    print(json.dumps(
        complete_profile,
        indent=4,
        ensure_ascii=False
    ))

    print("\nPreferences saved successfully!")


if __name__ == "__main__":
    main()
