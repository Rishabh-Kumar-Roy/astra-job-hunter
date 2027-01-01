# Project Status

## Current phase

Original MVP phases 1–6, the previous matching audit, and the resume-grounded matching/multi-source discovery improvements are complete.

## Completed work

- Inspected the tracked-looking project files, local prototype modules, and `.gitignore`.
- Identified the existing local profile and preferences as user data; they remain local and are not included in this document or test fixtures.
- Audited skill extraction, normalization, evidence collection, gap analysis, and job scoring.
- Replaced profile-dependent test behavior with safe, isolated unit tests for matching and skill evidence.
- Integrated normalized skill evidence into job matching, including work and project evidence.
- Committed the tested Phase 1 slice as `46a4c1e` (`Stabilize skill evidence matching`).
- Confirmed the documented, no-key Himalayas API search can return real remote listings available in India. Its terms require source attribution, unchanged application links, and using listings only in an app we operate; the adapter preserves these requirements.
- Added source normalization and deduplication, an India-filtered job source adapter, explainable score coverage for unknown data, and SQLite scan history.
- Added explicit scan history status for complete, partial, and failed source scans; the full suite now passes 9 tests.
- Added initial setup and project usage notes in `README.md`.
- Added FastAPI endpoints for health, resume upload, profile/preferences reads and writes, job scans/list/detail, and scan history/detail.
- Resume upload extracts text and returns a validated profile for review without saving or overwriting the resume or candidate profile.
- Added local-Ollama error handling and Pydantic validation for preferences; installed FastAPI, Uvicorn, and multipart support in `.venv`.
- Confirmed a local resume upload against Ollama returned a structured profile (9 top-level fields, 7 skill categories) and `saved: false`; no profile values were printed or persisted.
- The complete API and pipeline suite passes 17 tests; Pylance reports no errors in the changed API modules.
- Confirmed the live Himalayas adapter returned 20 India-eligible listings with both original listing and application URLs present.
- Added a responsive, same-origin dashboard for profile review, preferences, job scanning/results, job details, and scan history. It uses system fonts and no external assets or frontend packages.
- Verified browser startup, preference navigation and data loading, JavaScript syntax, and a narrow mobile viewport with no horizontal overflow.
- Added optional daily scheduling controls and SMTP alert delivery. Both features default off; SMTP secrets remain in environment variables.
- Added scheduler lifecycle and settings API coverage, SMTP delivery tests with a mocked client, and safe threshold filtering for email alerts.
- The complete suite passes 23 tests; `node --check static/app.js`, `git diff --check`, and Pylance checks pass.
- Daily scans and email alerts remain disabled until explicitly enabled in the local dashboard; scheduled scans run only while the API process is running.
- Restarted the committed API and verified the dashboard connects and displays the automation controls, defaults, and SMTP configuration status. No automation settings were enabled or changed.
- Final setup and run instructions are in `README.md`; API binds to loopback by default.
- Found the 100% score cause: the source description used `Experience: 5+ yrs`, which the parser did not recognize, and the feed seniority array was discarded. With experience unknown, the weighted matcher omitted that dimension and normalized remaining points to 100.
- Added experience range/minimum/maximum/preferred parsing, skill classification, seniority detection, score caps for mandatory experience and significant level gaps, plus point-level deduction reasons in job detail.
- Added synthetic coverage for all requested matching cases, experience boundary formats, preferred-versus-mandatory requirements, and the reported 5+ year regression. The full suite passes 34 tests.
- Verified against the live RxCloud API record: `Experience: 5+ yrs` is extracted, seniority metadata is retained, and matching with the local profile marks both experience and seniority incompatible with a 53.24 score.
- Verified the saved 59-result scan can be loaded and all links remain present. All 59 entries also scored successfully in a read-only in-memory re-evaluation; the immutable saved snapshot was not changed.
- Matching audit committed as `f21fea9` (`Improve job matching experience and seniority scoring`); the working tree is clean.
- Audited the high-score bug path: any skill mention in work history was credited, LLM-structured responsibilities were treated as source quotes, and total employment years satisfied backend-specific experience.
- Added resume-PDF quote grounding for listed/work/project skill evidence; current local profile facts were checked without changing the profile. Work paraphrases no longer prove professional backend or per-skill tenure unless corroborated in source text.
- Added explicit `meets` / `does_not_meet` / `insufficient_evidence` requirement states and evidence-sensitive score caps.
- Added independent Himalayas, Remotive, Arbeitnow, and Jobicy adapters plus configured public Greenhouse/Lever/Ashby company boards, local caching, relevance/location/seniority filtering, cross-source link-preserving deduplication, provider diagnostics, and a top-10 recommendation limit.
- A live temporary-store pipeline run fetched 397 listings from four providers (Himalayas 60, Remotive 12, Arbeitnow 300, Jobicy 25), merged 2 cross-source duplicates, rejected 369 by relevance, ranked out 16 relevant jobs above the top 10 display limit, and returned 10. The dashboard scan also showed these provider counts and retained source links.
- The supplied backend example now reports professional backend experience as `insufficient_evidence` unless a dated, source-grounded work excerpt supports it. The 5+ year RxCloud regression is parsed and cannot score perfectly.
- The live dashboard audit exposed two additional false-positive paths: `What we are looking for in you` was not recognized as a requirements section, and a single shared technology could qualify an unrelated software title. Both are fixed and regression-tested; guarded parsing recognizes a C requirement without tokenizing ordinary occurrences of the letter.
- An isolated live API scan (temporary SQLite DB; existing profile, preferences, and resume read-only) fetched 888 listings: Himalayas 120, Remotive 14, Arbeitnow 300, Jobicy 54, and Official ATS 400. It merged 23 duplicates, rejected 835 by relevance (755 role, 51 seniority, 28 location, 1 salary), and retained 30 relevant matches for review: 13 need evidence verification and 17 fail at least one mandatory requirement. It returned zero confirmed-eligible recommendations; none were promoted without evidence.
- The complete suite passes 86 tests, including the requested evidence/provider scenarios plus regressions for section-heading extraction and unrelated software roles. `compileall`, `node --check static/app.js`, `git diff --check`, and Pylance checks pass.
- End-to-end checks confirmed the current dashboard and health endpoint return HTTP 200. A final browser-to-API scan against the committed code saved 30 current matches: 13 need verification, 17 are ineligible, and none are confirmed eligible. It fetched 888 listings, merged 23 duplicates, rejected 835 as irrelevant, and returned the same per-source counts as the isolated scan. Two dashboard test scans were appended to local history: one from the pre-restart server (older scoring) and the final current-code scan. Earlier scan snapshots, profile, preferences, and resume were not modified.
- Changes are committed as `aba06cd` (`Improve grounded matching and job source coverage`). No remote was pushed.

## Known issues

- The primary job source covers remote listings that accept candidates in India; it does not query local Pune/Bangalore career boards.
- Salary data is preserved with currency and pay period, but not converted to LPA when reliable annualized values are unavailable.
- Image-only PDFs are rejected because OCR is not implemented.
- Scheduled scans run in-process and stop when the API stops; email delivery requires user-provided SMTP environment variables.
- Job requirement parsing is pattern-based, so unusual phrasing or ambiguous description sections may still be classified as unknown or into the wrong requirement category.
- Existing scan snapshots retain their original scores; only newly run scans use the updated matching logic.
- Re-evaluated historical results reflect the current profile/preferences only for the verification run and were not written back to the saved snapshot.
- Provider feeds are remote- or Europe/APAC-focused; comprehensive Pune/Bangalore office coverage is not guaranteed. Free APIs may expose listing pages but not direct ATS application URLs.
- Professional evidence is conservatively sourced from exact PDF excerpts. If the PDF is unavailable, the matcher will not use paraphrased work history to claim professional skill/backend tenure.

## Remaining work

No implementation work remains for this matching/source task. The current scan correctly has no confirmed-eligible roles; 13 target-role listings remain available under **Needs verification**. Requirement parsing and free-source coverage are still pattern/feed dependent. The working tree is clean; profile, preferences, resume, and scan database remain ignored by Git.

## Exact next action

Review the 13 **Needs verification** listings in the dashboard; each detail view shows the missing evidence and the source job description/link.
