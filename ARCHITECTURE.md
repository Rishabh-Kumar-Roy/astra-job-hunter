# Architecture

## Local MVP

The repository currently contains standalone Python modules:

- `resume_parser.py` extracts text from a PDF using `pypdf`.
- `candidate_extractor.py` sends resume text to local Ollama and writes a structured profile.
- `candidate_profile_manager.py` collects job preferences in a terminal prompt.
- `llm_analyzer.py` extracts requirements from pasted job descriptions through Ollama.
- `skill_validator.py` normalizes extracted skills and scans descriptions for known aliases.
- `skill_evidence.py` separates resume-listed, professionally demonstrated, project-demonstrated, and unverified inferred skills. Production scans ground work/project excerpts against the local source PDF when available.
- `job_matcher.py` scores normalized jobs using evidence tiers, role-scoped experience, seniority, and user preferences.
- `gap_analyzer.py` and `recommendation_engine.py` use a separate manually maintained proficiency profile.
- `semantic_matcher.py` and `embedding_demo.py` call Ollama embeddings.

The sample JSON and Markdown files are development fixtures only. They are not a source of real job listings.

## Data flow

```text
PDF upload -> text extraction -> local Ollama profile extraction -> validated editable profile
                                                       |
Preferences -------------------------------------------+
                                                       v
Public job source adapters -> normalized jobs -> deduplication -> SQLite scan history
                                                       |
Candidate profile -> skill evidence -> explainable ranking and gaps
                                                       v
FastAPI endpoints -> responsive dashboard
```

## Matching and scoring

- `job_sources.py` adapts public Himalayas, Remotive, Arbeitnow, and Jobicy APIs plus configured Greenhouse, Lever, and Ashby public company boards. Each provider returns the same job schema, preserves source URLs, and reports its own failure/count. Rate-sensitive source responses are locally cached within provider refresh windows.
- Job requirements include parsed minimum/range/maximum experience, scoped backend-professional requirements, skills with professional experience expectations, required/preferred skill groups, and source seniority.
- `job_matcher.py` credits listed skills less than project evidence and project evidence less than demonstrated professional work. It derives skill-specific/backend years only from dated roles with explicit action-supported evidence. Total employment years remain separate. Relevance filtering requires title/role compatibility; shared technology alone is insufficient.
- Missing evidence returns `insufficient_evidence`, while an evidenced shortfall returns `does_not_meet`. Mandatory experience and low evidence coverage impose visible score caps and point deductions.
- `jd_requirements.py` extracts education rules, mandatory/preferred skills, alternative groups, and source excerpts. `eligibility_engine.py` produces a separate eligible / needs verification / ineligible decision before compatibility ranking.
- Missing skill evidence is surfaced as needs verification for eligibility; only established failures such as a dated experience shortfall or a confirmed education mismatch block a recommendation. The dashboard separates verification results and offers job search, work-mode, score, and sort controls.
- `job_pipeline.py` runs providers independently, filters irrelevant jobs, deduplicates cross-source copies without losing provider links, ranks results, and returns diagnostics for fetched/normalized/rejected/displayed jobs.
- `scan_store.py` stores normalized jobs, immutable per-scan match snapshots, provider diagnostics, and scan history in SQLite. Its startup migration adds the diagnostics field to an existing database without altering old match snapshots.

## API, dashboard, and automation

Phase 3 exposes profile/preferences management, PDF review, job scanning, job detail, and scan history through FastAPI in `api.py`. The service binds to loopback by default when run with the documented command. The current sources include remote and Europe-heavy feeds; local Pune/Bangalore office coverage remains limited. Phase 4 serves a responsive same-origin dashboard from `static/` with vanilla JavaScript and CSS. It does not load external fonts, scripts, or telemetry.

Phase 5 adds an optional APScheduler daily trigger and SMTP delivery. Scheduling and email alerts default off; only non-secret settings are stored in the ignored local automation JSON file. SMTP credentials stay in environment variables. The scheduler is process-local and runs only while the API is running.

## Design constraints

- Use local Ollama for optional language-model extraction; the core matcher should work without it.
- Keep the core profile, preference, discovery, and ranking logic in Python modules independent of FastAPI.
- Keep persistence behind a small repository/service boundary so SQLite can later be replaced.
- Preserve source listing URLs and application URLs as supplied by the source; never synthesize them.
- Treat missing evidence or preference data as unknown and make score weights explicit.
- Keep personal profile, preference, resume, and environment files out of version control.

The saved scan history is an immutable snapshot: new matching logic does not rewrite old scores. Candidate skill/backend tenure needs parseable dates and source-grounded action evidence. Requirement extraction uses patterns, so unusual wording can remain unknown or be classified incorrectly; reports retain source text for review. Arbeitnow's catalogue is Europe-heavy, and free provider APIs often expose only a listing URL rather than a direct ATS apply URL or comparable salary. A scan can legitimately return zero confirmed-eligible roles while surfacing relevant roles for evidence verification.
