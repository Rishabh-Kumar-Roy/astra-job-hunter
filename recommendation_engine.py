
LEARNING_RESOURCES = {

    "Python": {
        "beginner": "Python fundamentals, functions, and data structures",
        "intermediate": "OOP, decorators, generators, and error handling",
        "advanced": "Concurrency, async programming, and performance"
    },

    "LLM": {
        "beginner": "LLM fundamentals, tokens, context windows, and prompting",
        "intermediate": "Model APIs, structured outputs, and function calling",
        "advanced": "Model evaluation, fine-tuning, and inference optimization"
    },

    "RAG": {
        "beginner": "Document loading, text splitting, and embeddings",
        "intermediate": "Vector databases, retrieval, and similarity search",
        "advanced": "Hybrid search, reranking, and RAG evaluation"
    },

    "SQL": {
        "beginner": "SELECT, WHERE, GROUP BY, and basic queries",
        "intermediate": "JOINs, subqueries, and aggregate functions",
        "advanced": "Indexes, query optimization, and transactions"
    }
}


def get_learning_level(proficiency):

    if proficiency <= 3:
        return "beginner"

    elif proficiency <= 6:
        return "intermediate"

    else:
        return "advanced"


def generate_recommendations(gap_report):

    recommendations = []

    for item in gap_report["gaps"]:

        skill = item["skill"]
        proficiency = item["proficiency"]

        if skill not in LEARNING_RESOURCES:
            continue

        level = get_learning_level(proficiency)

        recommendations.append({
            "skill": skill,
            "current_level": proficiency,
            "learning_level": level,
            "recommendation": LEARNING_RESOURCES[skill][level]
        })

    return recommendations


if __name__ == "__main__":

    sample_gap_report = {
        "gaps": [
            {"skill": "Python", "proficiency": 5},
            {"skill": "LLM", "proficiency": 3},
            {"skill": "RAG", "proficiency": 3},
            {"skill": "SQL", "proficiency": 1}
        ]
    }

    results = generate_recommendations(sample_gap_report)

    print("\n========== LEARNING RECOMMENDATIONS ==========")

    for item in results:
        print(f"\nSkill: {item['skill']}")
        print(f"Current proficiency: {item['current_level']}/10")
        print(f"Learning level: {item['learning_level']}")
        print(f"What to learn: {item['recommendation']}")
