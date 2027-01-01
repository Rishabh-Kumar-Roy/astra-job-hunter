
from llm_analyzer import extract_skills
from gap_analyzer import analyze_skill_gaps
from skill_validator import validate_skills
from recommendation_engine import generate_recommendations

import json


def main():

    print("\n========== AI JOB ANALYZER ==========")
    print("Paste your job description.")
    print("Press Ctrl+D when finished.\n")

    lines = []

    try:
        while True:
            lines.append(input())
    except EOFError:
        pass

    job_description = "\n".join(lines)

    if not job_description.strip():
        print("Error: Job description cannot be empty.")
        return

    print("\nAI is analyzing the job description...")

    # Step 1: Extract job details and skills
    extracted_data = extract_skills(job_description)

    # Step 2: Validate and normalize extracted skills
    required_skills = validate_skills(
        job_description,
        extracted_data["skills"]
    )

    # Step 3: Analyze skill gaps
    gap_report = analyze_skill_gaps(required_skills)

    # Step 4: Generate learning recommendations
    recommendations = generate_recommendations(gap_report)

    # Final report
    print("\n========== JOB DETAILS ==========")
    print("Role:", extracted_data.get("job_role"))
    print("Experience:", extracted_data.get("experience_required"))
    print("Seniority:", extracted_data.get("seniority"))

    print("\n========== REQUIRED SKILLS ==========")
    print(required_skills)

    print("\n========== SKILL GAP REPORT ==========")

    print("\nMATCHED SKILLS:")
    for item in gap_report["matched"]:
        print(f"- {item['skill']}: {item['proficiency']}/10")

    print("\nSKILLS TO IMPROVE:")
    for item in gap_report["gaps"]:
        print(f"- {item['skill']}: {item['proficiency']}/10")

    print("\nSKILLS NOT ASSESSED:")
    for item in gap_report["unknown"]:
        print(f"- {item['skill']}")

    print("\n========== LEARNING RECOMMENDATIONS ==========")

    for item in recommendations:
        print(f"\nSkill: {item['skill']}")
        print(f"Current level: {item['current_level']}/10")
        print(f"Learning level: {item['learning_level']}")
        print(f"Recommendation: {item['recommendation']}")

    print("\n========== ANALYSIS COMPLETED ==========")


if __name__ == "__main__":
    main()
