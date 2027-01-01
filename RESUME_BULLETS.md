# Astra — honest resume bullets (use after running locally)

- Built Astra, an evidence-grounded AI job-matching platform (Python,
  FastAPI, LangGraph, ChromaDB RAG, Ollama LLMs): every JD requirement
  is classified proven/weak/missing from retrieved resume evidence with
  citations; tailored bullets contain only cited claims, missing skills
  become an honest gap + interview-prep list.
- Integrated 33 verified public company ATS boards (Greenhouse/Ashby)
  plus Himalayas/Remotive/Arbeitnow/Jobicy APIs with deduplication,
  relevance/location/seniority filtering and SQLite scan history —
  no LinkedIn scraping, official sources with direct apply links.
- Dockerised with healthcheck + compose, GitHub Actions CI, offline
  evaluation (retrieval accuracy, zero invented-skill check), 96+ tests.
- Skills this honestly supports: Python, FastAPI, REST APIs, RAG,
  embeddings, vector databases (ChromaDB), LangGraph, LLM integration,
  prompt engineering, Docker, CI/CD basics, Azure deployment (after
  first deploy), SQL/SQLite, Git/GitHub.
