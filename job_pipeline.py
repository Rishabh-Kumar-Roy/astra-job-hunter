"""Orchestrate real job discovery, explainable matching, and scan history."""

from __future__ import annotations

import logging

from job_matcher import calculate_job_match, is_job_relevant
from job_sources import JobSourceError, default_job_providers, deduplicate_jobs, enrich_job, generate_search_queries
from scan_store import ScanStore


LOGGER = logging.getLogger(__name__)


class JobScanPipeline:
    def __init__(self, source=None, store=None, providers=None, max_results=10):
        if providers is not None:
            self.providers = list(providers)
        elif source is not None:
            self.providers = [source]
        else:
            self.providers = default_job_providers()
        self.store = store or ScanStore()
        self.max_results = max_results

    def scan(self, candidate, preferences):
        roles = generate_search_queries(candidate, preferences)
        if not roles:
            raise ValueError("At least one target role is required before scanning.")
        fetched_jobs = []
        provider_statuses = []
        source_errors = []
        def _run_provider(provider):
            name = getattr(provider, "name", provider.__class__.__name__)
            try:
                jobs = provider.search(roles=roles, country="IN")
                if not isinstance(jobs, list):
                    raise JobSourceError("provider returned a non-list result")
                partial_errors = list(getattr(provider, "last_errors", []) or [])
                from_cache = bool(getattr(provider, "last_cache_hit", False))
                fetched_count = getattr(provider, "last_fetched_count", len(jobs))
                return ({"source": name,
                    "status": "partial" if partial_errors else "cached" if from_cache and jobs else "success" if jobs else "no_results",
                    "fetched": fetched_count, "normalized": len(jobs),
                    "error": "; ".join(str(e) for e in partial_errors) if partial_errors else None},
                    jobs, [str(e) for e in partial_errors])
            except Exception as exc:
                LOGGER.warning("Job source %s failed (%s)", name, type(exc).__name__)
                message = str(exc) or type(exc).__name__
                return ({"source": name, "status": "failed", "fetched": 0,
                         "error": message}, [], [f"{name}: {message}"])

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=5) as pool:
            for status, jobs, errors in pool.map(_run_provider, self.providers):
                provider_statuses.append(status)
                fetched_jobs.extend(jobs)
                source_errors.extend(errors)
        successful = sum(item["status"] in {"success", "partial", "cached", "no_results"} for item in provider_statuses)
        total_fetched = sum(item["fetched"] for item in provider_statuses)
        total_normalized = len(fetched_jobs)
        if self.providers and successful == 0:
            summary = {
                "total_jobs_fetched": 0,
                "total_jobs_normalized": 0,
                "rejected_by_normalization": 0,
                "fetched_by_source": {item["source"]: item["fetched"] for item in provider_statuses},
                "duplicates_removed": 0,
                "jobs_rejected_by_relevance": 0,
                "rejected_by_reason": {},
                "relevant_jobs_before_limit": 0,
                "ranked_out_by_display_limit": 0,
                "final_jobs_displayed": 0,
                "providers": provider_statuses,
                "successful_providers": 0,
            }
            self.store.save_scan([], source_errors=source_errors, diagnostics=summary)
            raise JobSourceError("All configured job providers failed. See scan history for per-provider errors.")

        unique_jobs = deduplicate_jobs(fetched_jobs)
        duplicates_removed = total_normalized - len(unique_jobs)
        eligible_results = []
        verification_results = []
        ineligible_results = []
        legacy_results = []
        rejected_by_reason = {}
        for job in unique_jobs:
            # Cheap title/location/salary filter first; expensive scoring
            # only for jobs that pass (1186 -> ~60 in live test).
            relevant, reason = is_job_relevant(job, candidate, preferences)
            match = calculate_job_match(candidate, preferences, enrich_job(job)) if relevant else {}
            if not relevant:
                rejected_by_reason[reason] = rejected_by_reason.get(reason, 0) + 1
                continue
            result = {"job": job, "match": match}
            eligibility = match.get("eligibility")
            if eligibility == "ELIGIBLE":
                eligible_results.append(result)
            elif eligibility == "NEEDS_VERIFICATION":
                verification_results.append(result)
            elif eligibility == "INELIGIBLE":
                ineligible_results.append(result)
            else:
                legacy_results.append(result)
        for group in (eligible_results, verification_results, ineligible_results, legacy_results):
            group.sort(key=lambda item: -(item["match"].get("match_score") or 0))
        relevant_jobs_before_limit = sum(
            len(group) for group in (eligible_results, verification_results, ineligible_results, legacy_results)
        )
        eligible_jobs_before_limit = len(eligible_results)
        # The display limit applies only to recommendations.  Persist every
        # categorized match so verification and diagnostic results survive a
        # reload; the UI still renders only explicit ELIGIBLE items as the
        # recommendation list.
        results = eligible_results[:self.max_results]
        stored_results = results + verification_results + ineligible_results + legacy_results
        summary = {
            "total_jobs_fetched": total_fetched,
            "total_jobs_normalized": total_normalized,
            "rejected_by_normalization": total_fetched - total_normalized,
            "fetched_by_source": {item["source"]: item["fetched"] for item in provider_statuses},
            "duplicates_removed": duplicates_removed,
            "jobs_rejected_by_relevance": sum(rejected_by_reason.values()),
            "jobs_rejected_as_irrelevant": rejected_by_reason.get("role_not_relevant", 0),
            "rejected_by_reason": rejected_by_reason,
            "relevant_jobs_before_limit": relevant_jobs_before_limit,
            "eligible_jobs_before_limit": eligible_jobs_before_limit,
            "ranked_out_by_display_limit": max(0, eligible_jobs_before_limit - len(results)),
            "final_jobs_displayed": len(results),
            "total_stored_matches": len(stored_results),
            "eligible_jobs": len(eligible_results),
            "jobs_needing_verification": len(verification_results),
            "ineligible_jobs": len(ineligible_results),
            "legacy_unknown_jobs": len(legacy_results),
            "eligibility_diagnostics": [
                {
                    "job_id": item["job"].get("job_id"),
                    "job_title": item["job"].get("job_title"),
                    "company": item["job"].get("company"),
                    "match_score": item["match"].get("match_score"),
                    "eligibility": item["match"].get("eligibility") or "LEGACY_UNKNOWN",
                    "failed_mandatory_requirements": item["match"].get("failed_mandatory_requirements", []),
                    "unverified_mandatory_requirements": item["match"].get("unverified_mandatory_requirements", []),
                }
                for item in verification_results + ineligible_results + legacy_results
            ],
            "providers": provider_statuses,
            "successful_providers": successful,
        }
        scan_id = self.store.save_scan(
            stored_results, source_errors=source_errors, diagnostics=summary
        )
        return {
            "scan_id": scan_id, "result_count": len(results), "stored_result_count": len(stored_results), "results": results,
            "eligible_results": results,
            "verification_results": verification_results,
            "ineligible_results": ineligible_results,
            "legacy_results": legacy_results,
            "summary": summary,
        }
