
import requests
import numpy as np

from profile import SKILL_PROFILE
from skill_descriptions import SKILL_DESCRIPTIONS

MODEL = "all-minilm"


def get_embedding(text):
    response = requests.post(
        "http://localhost:11434/api/embed",
        json={
            "model": MODEL,
            "input": text
        },
        timeout=60
    )

    response.raise_for_status()
    return response.json()["embeddings"][0]


def calculate_similarity(vector1, vector2):
    vector1 = np.array(vector1)
    vector2 = np.array(vector2)

    return float(
        np.dot(vector1, vector2) /
        (np.linalg.norm(vector1) * np.linalg.norm(vector2))
    )


def find_related_skills(job_requirement):

    job_embedding = get_embedding(job_requirement)

    matches = []

    for skill, description in SKILL_DESCRIPTIONS.items():

        skill_embedding = get_embedding(description)

        score = calculate_similarity(
            job_embedding,
            skill_embedding
        )

        matches.append({
            "skill": skill,
            "similarity": round(score, 4),
            "proficiency": SKILL_PROFILE.get(skill)
        })

    return sorted(
        matches,
        key=lambda item: item["similarity"],
        reverse=True
    )



if __name__ == "__main__":

    requirements = [
        "Developing applications using Python",
        "Building REST APIs for backend services",
        "Designing scalable software architectures",
        "Building retrieval augmented generation systems"
    ]

    for requirement in requirements:

        results = find_related_skills(requirement)

        print("\n====================================")
        print("JOB REQUIREMENT:", requirement)
        print("====================================")

        for item in results[:3]:
            print(
                item["skill"],
                "->",
                item["similarity"]
            )
