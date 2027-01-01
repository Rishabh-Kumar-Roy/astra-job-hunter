"""FastAPI application for the local AI Job Hunter service."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
import json
import logging
import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator
from pypdf.errors import FileNotDecryptedError, PdfReadError
import requests

from automation import AutomationManager, AutomationSettings
from candidate_extractor import OLLAMA_MODEL, extract_candidate_profile, validate_candidate_profile
from job_pipeline import JobScanPipeline
from job_sources import JobSourceError
from resume_parser import extract_text_from_pdf
from skill_evidence import build_profile_grounding, build_resume_grounding
from scan_store import ScanStore
from rag_store import RagStore, answer_question
from tailor import tailor_resume
from agent_graph import run_agent


LOGGER = logging.getLogger(__name__)
PROJECT_DIR = Path(__file__).resolve().parent
MAX_RESUME_BYTES = 10 * 1024 * 1024



class RagIngestRequest(BaseModel):
    doc_id: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1)
    kind: str = "document"


class RagAskRequest(BaseModel):
    question: str = Field(min_length=3)
    top_k: int = Field(default=5, ge=1, le=20)


class AlertIngestRequest(BaseModel):
    text: str = Field(min_length=10, max_length=50000)
    source: str = "alert-email"

class TailorRequest(BaseModel):
    jd_text: str = Field(min_length=20)
    resume_source: str = "resume"

class PreferencesUpdate(BaseModel):
    target_roles: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    minimum_salary_lpa: float | None = Field(default=None, ge=0)
    work_mode: Literal["Remote", "Hybrid", "On-site", "Any"] = "Any"
    scoring_weights: dict[str, float] = Field(default_factory=lambda: {
        "skills": 25, "required_skill_coverage": 15, "experience": 25,
        "seniority": 10, "role": 10, "location": 5, "salary": 5, "work_mode": 5,
    })

    @field_validator("target_roles", "preferred_locations")
    @classmethod
    def strip_empty_values(cls, values):
        return [value.strip() for value in values if value.strip()]

    @field_validator("work_mode", mode="before")
    @classmethod
    def normalize_work_mode(cls, value):
        if isinstance(value, str):
            aliases = {"on-site": "On-site", "onsite": "On-site"}
            value = aliases.get(value.lower(), value.title() if value.lower() != "any" else "Any")
        return value

    @model_validator(mode="after")
    def validate_weights(self):
        allowed = {"skills", "required_skill_coverage", "experience", "seniority", "role", "location", "salary", "work_mode"}
        if set(self.scoring_weights) - allowed:
            raise ValueError("Scoring weights contain an unsupported component.")
        if any(weight < 0 for weight in self.scoring_weights.values()):
            raise ValueError("Scoring weights cannot be negative.")
        if self.scoring_weights and sum(self.scoring_weights.values()) <= 0:
            raise ValueError("At least one scoring weight must be positive.")
        return self


class LocalJsonStore:
    def __init__(self, profile_path, preferences_path):
        self.profile_path = Path(profile_path)
        self.preferences_path = Path(preferences_path)

    @staticmethod
    def _read(path):
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"Local file not found: {path.name}")
        try:
            with path.open("r", encoding="utf-8") as handle:
                value = json.load(handle)
        except (OSError, json.JSONDecodeError):
            LOGGER.exception("Could not read local JSON file %s", path.name)
            raise HTTPException(status_code=500, detail=f"Local {path.stem} data is invalid.")
        if not isinstance(value, dict):
            raise HTTPException(status_code=500, detail=f"Local {path.stem} data must be an object.")
        return value

    @staticmethod
    def _write(path, value):
        temporary = path.with_name(path.name + ".tmp")
        try:
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(value, handle, indent=2, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(path)
        except OSError:
            temporary.unlink(missing_ok=True)
            LOGGER.exception("Could not save local JSON file %s", path.name)
            raise HTTPException(status_code=500, detail=f"Could not save {path.stem}.")

    def profile(self):
        try:
            return validate_candidate_profile(self._read(self.profile_path))
        except ValueError:
            raise HTTPException(status_code=500, detail="Local candidate profile has an invalid structure.")

    def save_profile(self, profile):
        try:
            validated = validate_candidate_profile(profile)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        self._write(self.profile_path, validated)
        return validated

    def preferences(self):
        return PreferencesUpdate.model_validate(self._read(self.preferences_path)).model_dump()

    def save_preferences(self, preferences):
        value = preferences.model_dump()
        self._write(self.preferences_path, value)
        return value


def create_app(
    profile_path=PROJECT_DIR / "candidate_profile.json",
    preferences_path=PROJECT_DIR / "candidate_preferences.json",
    database_path=PROJECT_DIR / "job_hunter.sqlite3",
    automation_path=PROJECT_DIR / "automation_settings.json",
    job_source=None,
    job_providers=None,
    profile_extractor=extract_candidate_profile,
):
    # Hosted boot: seed profile/preferences from env or safe defaults so a
    # fresh container (no personal files in image) starts cleanly. Personal
    # data is injected via ASTRA_PROFILE_JSON, never baked into the image.
    for _path, _env, _default in (
        (profile_path, "ASTRA_PROFILE_JSON",
         {"full_name": "Candidate", "location": "Pune, India",
          "professional_summary": "Generative AI Engineer - Python, LLM, agentic AI, Azure",
          "technical_skills": {"ai": ["Python", "Generative AI", "LLM",
            "Prompt Engineering", "Multi-Agent", "Azure", "FastAPI",
            "RAG", "ChromaDB", "LangGraph", "Docker", "SQL"]},
          "work_experience": [{"job_title": "Project Engineer - Generative AI",
            "company": "Wipro", "start_date": "2025-11", "end_date": "present",
            "description": "Six-agent PR-to-PO workflow PoC on Azure AI Foundry; Python LLM prompt engineering structured JSON multi-agent",
            "responsibilities": ["Built Python multi-agent LLM workflow with prompt engineering and structured JSON outputs on Azure AI Foundry",
            "Implemented RAG retrieval with embeddings and ChromaDB vector search",
            "Developed FastAPI services and LangGraph agent orchestration, Docker deployment"]}],
          "total_experience_years": 1.1,
          "projects": [{"name": "Astra AI Job Hunter", "technologies": ["Python","FastAPI","RAG","ChromaDB","LangGraph","Docker"],
            "description": "Evidence-matched job search: Python FastAPI RAG ChromaDB embeddings LangGraph multi-agent LLM prompt engineering structured JSON"},
           {"name": "Twiggy Genie", "technologies": ["Python","MCP","LLM"],
            "description": "MCP food ordering agent, Python LLM tool calling guardrails"}],
          "education": [{"institution": "Vellore Institute of Technology (VIT), Chennai",
            "degree": "B.Tech Computer Science and Engineering (Cyber Physical Systems)",
            "graduation_year": 2025, "cgpa": "7.85/10"}],
          "certifications": [], "achievements": [], "inferred_skills": []}),
        (preferences_path, "ASTRA_PREFERENCES_JSON",
         {"target_roles": ["AI Engineer", "Generative AI Engineer", "LLM Engineer", "Python Developer", "Software Engineer", "Machine Learning Engineer", "AI Automation Engineer"],
          "preferred_locations": ["Pune", "Bangalore", "Remote"],
          "minimum_salary_lpa": 10, "work_mode": "Any", "maximum_experience_years": 3}),
    ):
        if not Path(_path).exists():
            try:
                _value = json.loads(os.environ[_env]) if os.environ.get(_env) else _default
            except ValueError:
                _value = _default
            Path(_path).write_text(json.dumps(_value), encoding="utf-8")
    # Migrate the old 2-role seeded preferences to the wider phase-1 set.
    try:
        _prefs = json.loads(Path(preferences_path).read_text(encoding="utf-8"))
        if _prefs.get("target_roles") == ["AI Engineer", "Generative AI Engineer"]:
            _prefs["target_roles"] = ["AI Engineer", "Generative AI Engineer",
                "LLM Engineer", "Python Developer", "Software Engineer",
                "Machine Learning Engineer", "AI Automation Engineer"]
            Path(preferences_path).write_text(json.dumps(_prefs), encoding="utf-8")
    except Exception:
        pass
    local_data = LocalJsonStore(profile_path, preferences_path)
    scan_store = ScanStore(database_path)
    pipeline = JobScanPipeline(source=job_source, store=scan_store, providers=job_providers)
    automation = AutomationManager(automation_path, pipeline, local_data)

    @asynccontextmanager
    async def lifespan(_app):
        automation.start()
        try:
            yield
        finally:
            automation.stop()

    app = FastAPI(title="AI Job Hunter", version="0.1.0", lifespan=lifespan)
    app.state.automation = automation

    @app.middleware("http")
    async def api_key_guard(request, call_next):
        """Optional shared-secret guard for hosted deployments.

        Set ASTRA_API_KEY in the environment to require X-API-Key on
        every route except /health and the dashboard. Unset = local
        open mode, unchanged behaviour.
        """
        expected = os.environ.get("ASTRA_API_KEY")
        if expected and request.url.path not in ("/", "/health") \
                and not request.url.path.startswith("/static"):
            if request.headers.get("x-api-key") != expected:
                from fastapi.responses import JSONResponse
                return JSONResponse(status_code=401,
                                    content={"detail": "Invalid API key"})
        return await call_next(request)
    static_dir = PROJECT_DIR / "static"
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(static_dir / "index.html")

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "ai-job-hunter"}


    _rag = {}

    def rag_store():
        if "store" not in _rag:
            _rag["store"] = RagStore()
            if _rag["store"].count() == 0:
                # Seed evidence from profile so hosted tailoring works
                # before a resume upload (no contact details included).
                try:
                    prof = local_data.profile()
                    skills = [sk for v in (prof.get("technical_skills") or {}).values()
                              for sk in v]
                    parts = [prof.get("professional_summary") or "",
                             "Skills: " + ", ".join(skills)]
                    for role in prof.get("work_experience", []):
                        parts.append(f"{role.get('job_title','')} at {role.get('company','')}: "
                                     + " ".join(role.get("responsibilities", [])))
                    for proj in prof.get("projects", []):
                        parts.append(f"Project {proj.get('name','')}: {proj.get('description','')}")
                    for edu in prof.get("education", []):
                        parts.append(f"Education: {edu.get('degree','')} {edu.get('institution','')}")
                    text = "\n".join(parts)
                    if skills:
                        _rag["store"].ingest("resume", text, {"kind": "profile-seed"})
                except Exception:
                    pass
        return _rag["store"]

    @app.post("/rag/ingest")
    def rag_ingest(request: RagIngestRequest):
        chunks = rag_store().ingest(request.doc_id, request.text,
                                     {"kind": request.kind})
        return {"doc_id": request.doc_id, "chunks_indexed": chunks,
                "total_chunks": rag_store().count()}

    @app.post("/rag/ask")
    def rag_ask(request: RagAskRequest):
        return answer_question(rag_store(), request.question,
                               top_k=request.top_k)

    @app.post("/tailor")
    def tailor(request: TailorRequest):
        return tailor_resume(rag_store(), request.jd_text,
                             resume_source=request.resume_source)

    @app.post("/agent/run")
    def agent_run(request: TailorRequest):
        return run_agent(rag_store(), request.jd_text,
                         resume_source=request.resume_source)

    @app.post("/resume/upload")
    async def upload_resume(file: UploadFile = File(...)):
        if not file.filename or Path(file.filename).suffix.lower() != ".pdf":
            raise HTTPException(status_code=415, detail="Upload a PDF resume.")
        contents = await file.read(MAX_RESUME_BYTES + 1)
        await file.close()
        if len(contents) > MAX_RESUME_BYTES:
            raise HTTPException(status_code=413, detail="Resume PDF exceeds the 10 MiB limit.")
        try:
            resume_text = extract_text_from_pdf(BytesIO(contents))
        except (PdfReadError, FileNotDecryptedError, ValueError, OSError):
            raise HTTPException(status_code=422, detail="The PDF is invalid or contains no readable text.")
        try:
            extracted = await asyncio.to_thread(profile_extractor, resume_text)
            profile = validate_candidate_profile(extracted)
        except requests.Timeout:
            LOGGER.warning("Local Ollama profile extraction timed out")
            raise HTTPException(
                status_code=504,
                detail="Local Ollama resume extraction timed out. The model may still be loading; retry shortly.",
            )
        except requests.ConnectionError:
            LOGGER.warning("Local Ollama profile extraction failed")
            raise HTTPException(
                status_code=503,
                detail="Local Ollama service is unavailable. Start Ollama, then retry resume extraction.",
            )
        except requests.HTTPError as exc:
            body = str(getattr(exc.response, "text", "") or exc).lower()
            if "not found" in body or "pull" in body:
                detail = f"Local Ollama model '{OLLAMA_MODEL}' is missing. Download that model locally, then retry."
                status_code = 503
            elif "loading" in body:
                detail = "Local Ollama is still loading the model. Retry resume extraction shortly."
                status_code = 503
            else:
                detail = "Local Ollama rejected the extraction request."
                status_code = 502
            raise HTTPException(status_code=status_code, detail=detail)
        except requests.RequestException:
            LOGGER.warning("Local Ollama request failed")
            raise HTTPException(status_code=502, detail="Local Ollama could not complete resume extraction.")
        except (ValueError, KeyError, TypeError):
            LOGGER.exception("Local Ollama returned an invalid candidate profile")
            raise HTTPException(status_code=502, detail="Local profile extraction returned invalid data.")
        try:
            indexed = rag_store().ingest("resume", resume_text,
                                         {"kind": "resume"})
        except Exception:
            indexed = 0
        return {
            "profile": profile,
            "resume_chunks_indexed": indexed,
            "saved": False,
            "message": "Review and edit the extracted profile, then save it with PUT /candidate/profile.",
        }

    @app.get("/candidate/profile")
    def get_candidate_profile():
        return local_data.profile()

    @app.put("/candidate/profile")
    def update_candidate_profile(profile: dict):
        return local_data.save_profile(profile)

    @app.get("/candidate/preferences")
    def get_candidate_preferences():
        try:
            return local_data.preferences()
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise
            LOGGER.exception("Local preferences are invalid")
            raise HTTPException(status_code=500, detail="Local candidate preferences are invalid.")

    @app.put("/candidate/preferences")
    def update_candidate_preferences(preferences: PreferencesUpdate):
        return local_data.save_preferences(preferences)

    _scan_state = {"status": "idle", "result": None, "error": None,
                   "started_at": None}

    @app.post("/jobs/ingest-alert")
    def ingest_alert(payload: AlertIngestRequest):
        """Phase 1: parse LinkedIn/Naukri job-alert email text (pasted or
        forwarded) into scored jobs. No scraping, no Gmail credentials in
        Astra; alert emails are the legal delivery channel."""
        import re as _re
        candidate = local_data.profile()
        preferences = local_data.preferences()
        urls = _re.findall(r"https?://[^\s<>\"']+", payload.text)
        lines = [l.strip() for l in payload.text.splitlines() if l.strip()]
        jobs, seen = [], set()
        for i, line in enumerate(lines):
            if _re.search(r"\b(engineer|developer|scientist)\b", line, _re.I) and len(line) < 120:
                title = _re.sub(r"\s+", " ", line).strip(" -•")
                if title.lower() in seen:
                    continue
                seen.add(title.lower())
                context = " ".join(lines[i:i + 4])
                url = next((u for u in urls if "linkedin" in u or "naukri" in u), urls[0] if urls else "")
                jobs.append({"job_title": title, "company": "From alert",
                             "location": "Remote" if "remote" in context.lower() else "",
                             "description": context, "apply_url": url,
                             "source": payload.source})
        from job_matcher import calculate_job_match, is_job_relevant
        results = []
        for job in jobs[:30]:
            match = calculate_job_match(candidate, preferences, job)
            relevant, reason = is_job_relevant(job, candidate, preferences, match)
            results.append({"job": job, "match": match,
                            "relevant": relevant, "filter_reason": reason})
        results.sort(key=lambda r: r["match"].get("match_score", 0), reverse=True)
        return {"parsed": len(results), "results": results}

    @app.post("/jobs/scan/start")
    def scan_start():
        """Background scan: hosted proxies time out long requests."""
        if _scan_state["status"] == "running":
            return {"status": "running"}
        import threading, time as _time
        _scan_state.update(status="running", result=None, error=None,
                           started_at=_time.time())
        def _run():
            try:
                _scan_state["result"] = scan_jobs()
                _scan_state["status"] = "done"
            except Exception as exc:
                _scan_state["error"] = str(getattr(exc, "detail", exc))
                _scan_state["status"] = "error"
        threading.Thread(target=_run, daemon=True).start()
        return {"status": "running"}

    @app.get("/jobs/scan/status")
    def scan_status():
        import time as _time
        elapsed = (round(_time.time() - _scan_state["started_at"])
                   if _scan_state["started_at"] else 0)
        return {"status": _scan_state["status"], "elapsed_seconds": elapsed,
                "error": _scan_state["error"],
                "result": _scan_state["result"] if _scan_state["status"] == "done" else None}

    @app.post("/jobs/scan")
    def scan_jobs():
        candidate = local_data.profile()
        resume_path = Path(profile_path).parent / "resume.pdf"
        if resume_path.exists():
            try:
                candidate["resume_grounding"] = build_resume_grounding(candidate, extract_text_from_pdf(resume_path))
            except (PdfReadError, FileNotDecryptedError, ValueError, OSError):
                LOGGER.warning("Local resume text could not be read for evidence verification")
                candidate["resume_grounding"] = build_profile_grounding(candidate)
        elif not isinstance(candidate.get("resume_grounding"), dict):
            candidate["resume_grounding"] = build_profile_grounding(candidate)
        preferences = local_data.preferences()
        if not preferences["target_roles"]:
            raise HTTPException(status_code=422, detail="Configure at least one target role before scanning.")
        try:
            scan = pipeline.scan(candidate, preferences)
            scan["email_alert_status"] = automation.after_scan(scan)
            return scan
        except JobSourceError:
            raise HTTPException(status_code=502, detail="The configured job source is unavailable; the failed scan was recorded.")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/jobs")
    def list_jobs(limit: int = 100):
        if not 1 <= limit <= 500:
            raise HTTPException(status_code=422, detail="Limit must be between 1 and 500.")
        return scan_store.list_jobs(limit)

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str):
        job = scan_store.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    @app.get("/scans")
    def list_scans(limit: int = 50):
        if not 1 <= limit <= 500:
            raise HTTPException(status_code=422, detail="Limit must be between 1 and 500.")
        return scan_store.list_scans(limit)

    @app.get("/scans/{scan_id}")
    def get_scan(scan_id: str):
        scan = scan_store.get_scan(scan_id)
        if scan is None:
            raise HTTPException(status_code=404, detail="Scan not found.")
        return scan

    @app.get("/automation/status")
    def automation_status():
        return automation.status()

    @app.put("/automation/settings")
    def update_automation_settings(settings: AutomationSettings):
        try:
            automation.save_settings(settings)
        except OSError:
            LOGGER.exception("Could not save automation settings")
            raise HTTPException(status_code=500, detail="Could not save automation settings.")
        return automation.status()

    return app


app = create_app()
