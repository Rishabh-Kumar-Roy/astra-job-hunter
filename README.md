# Astra — evidence-matched AI job search

Job sites match keywords. Astra matches **proof**: every JD requirement is
classified proven / weak / missing from retrieved resume evidence, tailored
bullets are built only from cited resume excerpts, and missing skills become
an honest gap list — never invented claims.

Hosted free at https://astra-job-hunter.onrender.com plus local-first FastAPI service + dashboard, ChromaDB RAG over your resume, a
LangGraph tailoring agent, and job discovery from companies' own public ATS
boards (44 verified Greenhouse/Ashby/Lever boards (20 priority boards on hosted free tier)) plus Himalayas, Remotive,
Arbeitnow and Jobicy. No LinkedIn scraping. Hybrid LLM providers: local
Ollama by default, or Gemini / Groq / any OpenAI-compatible endpoint via
environment variables, so it also runs on weaker computers.

## Use it tomorrow (hosted)
Open https://astra-job-hunter.onrender.com (first load may take 30-50s, free tier sleep), click **Scan jobs**, review Eligible then Needs verification, open **View match**, use **Apply** links. Paste a LinkedIn/Naukri job-alert email into the alert panel to score those jobs — Astra never scrapes LinkedIn/Naukri and never asks for a Gmail password. Paste any JD into the tailoring panel for proven/weak/missing skills.

## Quick start

```sh
./start.sh        # creates .venv, installs deps, serves http://localhost:8000
```

Then open the dashboard, upload your resume PDF once (it auto-indexes into
ChromaDB), paste a JD into the tailoring panel, and click **Scan jobs**.

## Requirements

- Python 3.11+
- Optional: Ollama (`ollama pull all-minilm`, `ollama pull qwen3:1.7b`) for
  local embeddings/LLM; without it, Astra falls back gracefully and cloud
  providers can be configured in `.env` (copy `.env.example`).
- Internet access for live job discovery.

## Capabilities

- Extract text from a text-based resume PDF with `resume_parser.py`.
- Extract a reviewable structured candidate profile with local Ollama through the dashboard; uploaded PDFs and extracted drafts are not saved automatically.
- Analyze a pasted job description with `main.py` and local Ollama.
- Search Himalayas, Remotive, Arbeitnow, Jobicy, and configured public Greenhouse/Lever/Ashby boards through independent adapters; normalize, relevance-filter, cross-source deduplicate, rank, and retain a source breakdown in SQLite scan history.
- Run the isolated tests with `python -m unittest discover -v`.

Start the local API from the project directory:

```sh
python -m uvicorn api:app --host 127.0.0.1 --port 8000
```

The API and dashboard listen on loopback by default. Open `http://127.0.0.1:8000/` in your browser. `POST /resume/upload` extracts and returns a reviewable profile without saving the PDF or profile. After reviewing it, save changes with `PUT /candidate/profile`. The API reads the existing ignored local profile and preference JSON files. `POST /jobs/scan` fetches from each configured provider independently, filters irrelevant and clearly seniority-incompatible listings, merges duplicates while keeping each provider's original URLs, and returns a source summary. It displays at most the top 10 relevant results. Without a profile and preferences, the UI explains that they must be provided before scanning; it never substitutes sample data.

Daily scans are off by default. Enable and configure a daily time and timezone under **Job preferences → Scheduled scans and email alerts**. The scheduler runs only while the local API is running. Email alerts also default off and require the UI toggle plus SMTP environment variables: `JOB_HUNTER_SMTP_HOST`, `JOB_HUNTER_SMTP_PORT` (default `587`), `JOB_HUNTER_SMTP_FROM`, and `JOB_HUNTER_SMTP_TO`; optional auth uses `JOB_HUNTER_SMTP_USERNAME` and `JOB_HUNTER_SMTP_PASSWORD`. Use `JOB_HUNTER_SMTP_SSL=true` for SMTP-over-SSL endpoints. Credentials remain in the environment and are not saved in the app's settings JSON. Alerts include only qualifying job titles, companies, scores, and source links.

Do not treat `sample_job.json` as a live listing.

## Job source and score notes

### Integrated job sources

- **Himalayas**: free public remote-jobs API. The adapter preserves the original listing and supplied application URL. Himalayas requires visible attribution, unchanged apply links, display only in an app we operate, and removal of expired listings. Responses are cached locally for six hours.
- **Remotive**: free remote software-jobs API. The adapter preserves the Remotive listing URL and attribution. Public results are delayed by 24 hours; its documentation advises no more than four requests per day, so the adapter caches responses for six hours. It prohibits resubmission to third-party job indexes. The free API supplies a Remotive listing URL, not a direct ATS application URL.
- **Arbeitnow**: free paginated public job-board API. The first page is used per scan and filtered locally; its catalogue is Europe-focused, so many jobs are rejected for location mismatch. The provider asks integrations to link back to Arbeitnow.
- **Jobicy**: free public remote-jobs API queried for APAC engineering roles. The free endpoint returns Jobicy listing URLs; direct ATS application URLs are a separate paid feature and are not used. Responses are cached locally for one hour.
- **Official ATS boards**: public Greenhouse, Lever, and Ashby job-board endpoints. The default inventory is the 33 verified company boards in `ats_boards.json`; override it with `AI_JOB_HUNTER_ATS_BOARDS` JSON or set it to `[]` to disable. These endpoints expose published jobs and preserve the official listing/application URLs. Results are cached for 15 minutes. See the [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html), [Lever Postings API](https://github.com/lever/postings-api/blob/master/README.md), and [Ashby public job posting API](https://developers.ashbyhq.com/docs/public-job-posting-api).

Each scan reports raw provider counts, normalized listings, provider failures, duplicates merged, jobs filtered by reason, and final displayed count. Unknown source salary or location stays unknown. INR annual pay is converted to LPA only when the provider supplies a numeric amount and annual INR period; other currencies remain unconverted. Cross-provider duplicates keep all source listing/application URLs, with one primary source for the card.

Role relevance requires a target-role title match or a supported role synonym; a shared skill by itself (for example, Python on an unrelated kernel or frontend role) is not enough. Matches with mandatory requirements that lack resume evidence appear under **Needs verification** rather than being represented as confirmed eligible recommendations.

Provider responses are cached under `.job_source_cache/`, which is ignored by Git. The cache contains public job data only; it is separate from your local profile/preferences and SQLite scan history.

### Resume evidence and scores

Matching distinguishes resume-listed skills, professional work evidence, project evidence, and model-inferred skills. Only the first three are verified; inferred skills stay visible as unverified and never receive credit. Professional years for a skill or backend engineering are counted only across dated work entries with explicit action-supported evidence. Total employment duration is calculated separately. An unsupported backend experience requirement is marked **Insufficient evidence / not demonstrated**, not treated as satisfied or as proof the candidate lacks the experience.

Default score weights are skill evidence 25, required skill coverage 15, experience 25, seniority 10, role 10, location 5, salary 5, and work mode 5. Professional use receives more credit than project evidence, and project evidence more than a skill that is only listed. Unknown fields remain unknown; limited evidence places a ceiling on scores. Unsupported mandatory backend experience also applies a visible score ceiling with a reason. Scores are compatibility measures, not hiring probabilities.

## Local data

The resume, extracted profile, preferences, environment files, and SQLite scan database are local user data and are ignored by Git. Review `.gitignore` before adding any personal files.

## Project notes

- [PROJECT_STATUS.md](./PROJECT_STATUS.md) records the current phase and next action.
- [ARCHITECTURE.md](./ARCHITECTURE.md) describes the current components and data flow.

## What makes Astra different

Job sites match keywords. Astra matches **proof**. Every JD requirement
is classified proven / weak / missing from retrieved resume evidence
(ChromaDB vector store + Ollama embeddings, `rag_store.py`). Resume
tailoring (`tailor.py`, `POST /tailor`) builds bullets only from cited
resume excerpts — missing skills become an honest gap list with
interview-prep questions, never invented claims. `POST /rag/ingest`
indexes resume/JD text; `POST /rag/ask` answers grounded in retrieved
chunks with citations, falling back to extractive citations when the
local LLM is unavailable.

## Architecture (industry-standard stack)

FastAPI API -> LangGraph agent workflow (parse JD -> retrieve evidence
-> classify proven/weak/missing -> tailor from citations -> learning
plan for gaps -> report) -> ChromaDB vector store with Ollama
embeddings -> SQLite scan history -> dashboard. Containerised with
Docker + docker-compose (healthcheck, persistent volume), CI on GitHub
Actions running the full unittest suite, offline evaluation in
`evaluate.py` (retrieval accuracy + zero-invented-skills check).
Endpoints: `/health`, `/resume/upload`, `/jobs/scan`, `/rag/ingest`,
`/rag/ask`, `/tailor`, `/agent/run`.

## Job sources: why not LinkedIn?

LinkedIn prohibits scraping, so Astra never scrapes it. Instead it
reads companies' own public ATS boards (Greenhouse/Ashby/Lever
official APIs) — 33 verified boards in `ats_boards.json` (Anthropic,
OpenAI, Databricks, Stripe, Perplexity, ElevenLabs, Cloudflare,
MongoDB, GitLab, Vercel, Notion, Linear, Supabase, Canonical and
more), each verified live before inclusion. Full JDs, direct
application links, no terms violation. Add a company by appending one
JSON entry; override with `AI_JOB_HUNTER_ATS_BOARDS`.
Deploy: `deploy/azure-container-apps.sh` (Azure Container Apps).
