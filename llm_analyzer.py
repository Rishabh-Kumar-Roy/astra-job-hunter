
import requests
import json


def extract_skills(job_description):

    if not job_description.strip():
        raise ValueError("Job description cannot be empty.")

    prompt = f"""
You are a job description analysis assistant.

Analyze the job description and extract the following information:

1. Job title or role.
2. Required years of experience, only if explicitly mentioned.
3. Seniority level, if identifiable.
4. All technical skills, programming languages, frameworks,
   libraries, databases, cloud platforms, tools and technologies.

IMPORTANT RULES:

- Extract every explicitly mentioned technical skill.
- Recognize abbreviations and alternative terminology.
  For example: K8s means Kubernetes.
- Do not confuse related technologies.
  For example: Vector embeddings are not the same as vector databases.
- Do not infer skills that are not mentioned.
- Do not confuse responsibilities with technical skills.
- Remove duplicate skills.
- Use null when information is unavailable.
- Return only valid JSON. Do not include explanations.

Return JSON using this exact structure:

{{
    "job_role": null,
    "experience_required": null,
    "seniority": null,
    "skills": []
}}

JOB DESCRIPTION:
{job_description}
"""

    response = requests.post(
        "http://localhost:11434/api/generate",
        json={
            "model": "qwen3:1.7b",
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

    raw_output = result["response"]

    print("\nRAW MODEL OUTPUT:")
    print(raw_output)

    extracted_data = json.loads(raw_output)

    # Basic response validation
    required_fields = [
        "job_role",
        "experience_required",
        "seniority",
        "skills"
    ]

    for field in required_fields:
        if field not in extracted_data:
            raise ValueError(f"Missing field in LLM response: {field}")

    if not isinstance(extracted_data["skills"], list):
        raise ValueError("LLM returned skills in an invalid format.")

    return extracted_data


if __name__ == "__main__":

    print("Paste your job description below.")
    print("Press Ctrl+D when finished.\n")

    lines = []

    try:
        while True:
            lines.append(input())
    except EOFError:
        pass

    jd = "\n".join(lines)

    result = extract_skills(jd)

    print("\n========== EXTRACTED JOB DETAILS ==========")
    print(json.dumps(result, indent=4))
