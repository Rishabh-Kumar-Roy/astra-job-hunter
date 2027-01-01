
import re

SKILL_ALIASES = {
    "large language models (llms)": "LLM",
    "large language models": "LLM",
    "llms": "LLM",
    "rest apis": "REST API",
    "restful apis": "REST API",
    "restful api": "REST API",
    "vector databases": "Vector Database",
    "vector db": "Vector Database",
    "fast api": "FastAPI",
    "sql alchemy": "SQLAlchemy",
    "k8s": "Kubernetes",
    "gcp": "Google Cloud Platform",
    "microsoft azure": "Azure",
    "multi-agent ai systems": "Multi-Agent Systems",
    "dsa": "Data Structures & Algorithms",
    "data structures and algorithms": "Data Structures & Algorithms",
}

# Master Skill Taxonomy
SKILL_TAXONOMY = {
    "Python": ["python"],
    "Java": ["java"],
    "C++": ["c++", "cpp"],
    "Node.js": ["node.js", "nodejs", "node js"],
    "Go": ["golang", "go"],
    "Rust": ["rust"],
    "TypeScript": ["typescript", "type script"],
    "JavaScript": ["javascript", "java script"],
    "PHP": ["php"],
    "Ruby": ["ruby"],
    "C#": ["c#", "c sharp"],
    "Kotlin": ["kotlin"],
    "Scala": ["scala"],
    "SQL": ["sql"],
    "PostgreSQL": ["postgresql", "postgres"],
    "MySQL": ["mysql"],
    "MongoDB": ["mongodb", "mongo"],
    "REST API": ["rest api", "restful api", "rest apis", "restful apis"],
    "API Development": ["api development", "building apis", "build apis", "api endpoints"],
    "Backend Development": ["backend development", "back-end development", "backend engineering", "back-end engineering"],
    "Distributed Systems": ["distributed systems", "distributed system", "distributed system architecture"],
    "Microservices": ["microservices", "microservice architecture"],
    "LLM": ["llm", "llms", "large language models"],
    "RAG": ["rag", "retrieval augmented generation",
            "retrieval-augmented generation"],
    "Docker": ["docker"],
    "Kubernetes": ["kubernetes", "k8s"],
    "Semantic Search": ["semantic search"],
    "Vector Database": ["vector database", "vector databases",
                        "vector db"],
    "Vector Embeddings": ["vector embeddings"],
    "Vector Search": ["vector search"],
    "FastAPI": ["fastapi", "fast api"],
    "Flask": ["flask"],
    "Django": ["django"],
    "SQLAlchemy": ["sqlalchemy", "sql alchemy"],
    "Alembic": ["alembic"],
    "Pytest": ["pytest"],
    "AWS": ["aws", "amazon web services"],
    "Azure": ["azure", "microsoft azure"],
    "Google Cloud Platform": ["gcp", "google cloud platform", "google cloud"],
    "ChromaDB": ["chromadb"],
    "Pinecone": ["pinecone"],
    "Prompt Engineering": ["prompt engineering"],
    "API Integration": ["api integration"],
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
    "Problem Solving": ["problem solving", "problem-solving", "critical thinking"],
    "English Proficiency": ["english proficiency", "advanced english", "upper-intermediate english", "english level"],
    "JWT": ["jwt", "oauth", "jwt/oauth"],
    "WebSocket": ["websocket", "websockets", "realtime", "long-lived websocket"],
    "Testing": ["unit test", "integration test", "end-to-end test", "regression test", "test as a habit", "testing scripts"],
}


def normalize_skill(skill):
    cleaned = re.sub(r"\s+", " ", str(skill or "").strip().lower())
    return SKILL_ALIASES.get(cleaned, cleaned)


def validate_skills(job_description, ai_skills):

    # First, normalize skills extracted by the LLM
    validated_skills = {
        normalize_skill(skill) for skill in ai_skills
    }

    text = job_description.lower()

    # Then, catch explicitly mentioned skills the LLM missed
    for skill, variations in SKILL_TAXONOMY.items():

        for variation in variations:

            pattern = r"(?<!\w)" + re.escape(variation) + r"(?!\w)"

            match = re.search(pattern, text)
            if skill == "Go" and variation == "go" and match:
                context = text[max(0, match.start() - 80):match.end() + 80]
                if not re.search(r"\b(programming|language|experience|developer|engineer|java|node|python|rust|typescript)\b", context):
                    continue
            if match:
                validated_skills.add(skill)
                break

    return sorted(validated_skills)
