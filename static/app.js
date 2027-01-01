const DEFAULT_WEIGHTS = {
  skills: 25,
  required_skill_coverage: 15,
  experience: 25,
  seniority: 10,
  role: 10,
  location: 5,
  salary: 5,
  work_mode: 5,
};

const WEIGHT_LABELS = {
  skills: "Skill evidence",
  required_skill_coverage: "Required skills",
  role: "Role fit",
  experience: "Experience",
  seniority: "Seniority",
  location: "Location",
  salary: "Salary",
  work_mode: "Work mode",
};

const emptyProfile = {
  full_name: null,
  location: null,
  professional_summary: null,
  work_experience: [],
  technical_skills: {},
  projects: [],
  education: [],
  certifications: [],
  achievements: [],
};

const state = { profile: null, preferences: null, scans: [], currentScan: null, currentSourceNote: "" };
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function safeURL(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" ? url.href : "";
  } catch {
    return "";
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  let data;
  try { data = await response.json(); } catch { data = {}; }
  if (!response.ok) {
    const error = new Error(data.detail || `Request failed (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  return data;
}

let noticeTimer;
function notice(message, kind = "success") {
  const element = $("#notice");
  element.textContent = message;
  element.className = `notice${kind === "success" ? "" : ` ${kind}`}`;
  element.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { element.hidden = true; }, 5500);
}

function activateView(name) {
  $$(".view").forEach((view) => view.classList.toggle("active", view.id === `view-${name}`));
  $$(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.view === name));
  const labels = { overview: "Overview", profile: "My profile", preferences: "Preferences", history: "Scan history" };
  $("#current-section").textContent = labels[name] || "Overview";
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function commaValues(value) {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function renderWeights(weights = DEFAULT_WEIGHTS) {
  $("#weight-fields").innerHTML = Object.entries(WEIGHT_LABELS).map(([key, label]) => `
    <div class="weight-input"><label for="weight-${key}">${label}</label>
    <input id="weight-${key}" type="number" min="0" max="100" step="1" value="${Number(weights[key] ?? DEFAULT_WEIGHTS[key])}"></div>
  `).join("");
}

async function loadProfile() {
  try {
    state.profile = await api("/candidate/profile");
    $("#profile-json").value = JSON.stringify(state.profile, null, 2);
    $("#profile-state").textContent = "Loaded";
    $("#profile-state").classList.add("saved");
  } catch (error) {
    state.profile = { ...emptyProfile };
    $("#profile-json").value = JSON.stringify(state.profile, null, 2);
    $("#profile-state").textContent = error.status === 404 ? "Profile needed" : "Could not load";
    $("#profile-state").classList.remove("saved");
  }
}

async function loadPreferences() {
  try {
    state.preferences = await api("/candidate/preferences");
  } catch {
    state.preferences = { target_roles: [], preferred_locations: [], minimum_salary_lpa: null, work_mode: "Any", scoring_weights: DEFAULT_WEIGHTS };
  }
  const preferences = state.preferences;
  $("#roles").value = (preferences.target_roles || []).join(", ");
  $("#locations").value = (preferences.preferred_locations || []).join(", ");
  $("#salary").value = preferences.minimum_salary_lpa ?? "";
  $("#work-mode").value = preferences.work_mode || "Any";
  renderWeights({ ...DEFAULT_WEIGHTS, ...(preferences.scoring_weights || {}) });
}

async function loadAutomation() {
  try {
    const settings = await api("/automation/status");
    $("#daily-enabled").checked = settings.daily_scans_enabled;
    $("#daily-time").value = settings.daily_scan_time || "08:00";
    $("#daily-timezone").value = settings.timezone || "Asia/Kolkata";
    $("#email-enabled").checked = settings.email_alerts_enabled;
    $("#email-threshold").value = settings.minimum_match_score ?? 70;
    $("#automation-state").textContent = settings.scheduler_active ? "Daily scan active" : settings.daily_scans_enabled ? "Starts with the API" : "Disabled";
    $("#automation-state").classList.toggle("saved", settings.scheduler_active);
    $("#smtp-state").textContent = settings.smtp_configured
      ? "SMTP is configured. Alerts send only when enabled and a result meets the score threshold."
      : "SMTP is not configured. Set the SMTP environment variables before enabling email alerts.";
  } catch (error) {
    $("#automation-state").textContent = "Could not load";
    notice(error.message, "error");
  }
}

function formatDate(value) {
  if (!value) return "Date unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function scoreLabel(score) {
  return score == null ? "Unscored" : `${Math.round(score)}`;
}

function skillChips(skills = [], missing = false) {
  if (!skills.length) return `<span class="muted-note">${missing ? "No assessed gaps" : "No resume evidence found"}</span>`;
  return skills.map((skill) => `<span class="skill-chip${missing ? " missing" : ""}">${escapeHTML(skill)}</span>`).join("");
}

function eligibilityState(item) {
  const value = item?.match?.eligibility;
  return value === "ELIGIBLE" || value === "NEEDS_VERIFICATION" || value === "INELIGIBLE"
    ? value : "LEGACY_UNKNOWN";
}

function renderJobCard(item) {
  const job = item.job || {};
  const match = item.match || {};
  const score = match.match_score;
  const title = escapeHTML(job.job_title || match.job_title || "Untitled role");
  const company = escapeHTML(job.company || match.company || "Company unavailable");
  const jobJSON = escapeHTML(JSON.stringify(item));
  const sourceURL = safeURL(job.source_url);
  const sourceRecords = job.source_records || job.sources || [];
  const sourceNames = [...new Set(sourceRecords.map((record) => record.source).filter(Boolean))];
  if (!sourceNames.length && job.source) sourceNames.push(job.source);
  const applicationURL = safeURL(job.application_url) || sourceRecords.map((record) => safeURL(record.application_url)).find(Boolean);
  const salary = job.salary_display || (job.minimum_salary != null || job.maximum_salary != null
    ? `${job.salary_currency || ""} ${job.minimum_salary ?? "?"}–${job.maximum_salary ?? "?"} ${job.salary_period || ""}`.trim()
    : "Salary not listed");
  return `
    <article class="job-card" data-job='${jobJSON}'>
      <div class="job-card-top">
        <div><button class="job-title-button" data-open-job>${title}</button><p class="job-company">${company}</p></div>
        <div class="match-badge">${scoreLabel(score)}${score == null ? "" : "%"}<small>${escapeHTML(eligibilityState(item))}</small></div>
      </div>
      <div class="job-meta"><span>⌖ ${escapeHTML(job.location || "Location not listed")}</span><span>◷ ${escapeHTML(job.employment_type || "Type not listed")}</span><span>Experience: ${job.minimum_experience == null && job.maximum_experience == null ? "not listed" : job.minimum_experience != null && job.maximum_experience != null ? `${escapeHTML(job.minimum_experience)}–${escapeHTML(job.maximum_experience)} yrs` : job.minimum_experience != null ? `${escapeHTML(job.minimum_experience)}+ yrs` : `up to ${escapeHTML(job.maximum_experience)} yrs`}</span><span>＄ ${escapeHTML(salary)}</span></div>
      <div class="skill-row">${skillChips(match.matched_skills || [])}${(match.missing_skills || []).slice(0, 4).map((skill) => `<span class="skill-chip missing">Missing: ${escapeHTML(skill)}</span>`).join("")}</div>
      <div class="job-card-footer"><span class="source-label">Source: ${escapeHTML(sourceNames.join(", ") || "Unknown")}${match.evidence_coverage_ratio != null ? ` · ${Math.round(match.evidence_coverage_ratio * 100)}% score coverage` : ""}</span>
        <div class="card-actions"><button class="text-button" data-open-job>View match</button>${applicationURL ? `<a class="text-button" href="${escapeHTML(applicationURL)}" target="_blank" rel="noopener noreferrer">Apply ↗</a>` : ""}</div>
      </div>
    </article>`;
}

function renderResults(results, sourceNote = "") {
  state.currentScan = results;
  if (sourceNote) state.currentSourceNote = sourceNote;
  const container = $("#job-results");
  const search = ($("#job-search")?.value || "").trim().toLowerCase();
  const mode = ($("#job-mode-filter")?.value || "").toLowerCase().replace(/[^a-z]/g, "");
  const minInput = $("#job-min-score")?.value || "";
  const minimumScore = Number(minInput);
  const sortBy = $("#job-sort")?.value || "score";
  const filtered = results.filter((item) => {
    const job = item.job || {};
    const text = [job.job_title, job.company, job.location].join(" ").toLowerCase();
    const jobMode = String(job.work_mode || "").toLowerCase().replace(/[^a-z]/g, "");
    return (!search || text.includes(search))
      && (!mode || jobMode.includes(mode))
      && (!minInput || (item.match?.match_score ?? -1) >= minimumScore);
  }).sort((a, b) => {
    if (sortBy === "date") return String(b.job?.date_posted || b.job?.date_discovered || "").localeCompare(String(a.job?.date_posted || a.job?.date_discovered || ""));
    if (sortBy === "experience") return (a.job?.minimum_experience ?? Infinity) - (b.job?.minimum_experience ?? Infinity);
    return (b.match?.match_score ?? -1) - (a.match?.match_score ?? -1);
  });
  const eligible = filtered.filter((item) => eligibilityState(item) === "ELIGIBLE");
  const verification = filtered.filter((item) => eligibilityState(item) === "NEEDS_VERIFICATION");
  const legacy = filtered.filter((item) => eligibilityState(item) === "LEGACY_UNKNOWN");
  $("#stat-jobs").textContent = String(eligible.length);
  $("#verification-count").textContent = `${verification.length} job${verification.length === 1 ? "" : "s"}`;
  $("#legacy-count").textContent = `${legacy.length} job${legacy.length === 1 ? "" : "s"}`;
  const hasOlderScores = results.some((item) => (item.match?.scoring_version || 1) < 4);
  const versionNote = hasOlderScores ? " · Saved scores use earlier matching logic; run a new scan for updated scores." : "";
  $("#results-source-note").textContent = `${state.currentSourceNote || (results.length ? "Ranked by resume compatibility" : "No listings matched this scan")}${versionNote}`;
  if (!eligible.length) {
    container.className = "job-list empty-state";
    container.innerHTML = `<div class="empty-illustration" aria-hidden="true">⌕</div><h3>No eligible jobs found</h3><p>${verification.length ? "Some jobs need evidence checks before eligibility can be confirmed. Review them below." : "No jobs in this scan meet all confirmed mandatory requirements."}</p>`;
  } else {
    container.className = "job-list";
    container.innerHTML = eligible.map(renderJobCard).join("");
  }
  const verifyContainer = $("#verification-results");
  verifyContainer.className = verification.length ? "job-list" : "job-list empty-state";
  verifyContainer.innerHTML = verification.length ? verification.map(renderJobCard).join("") : "<p>No jobs need verification.</p>";
  const legacyContainer = $("#legacy-results");
  legacyContainer.className = legacy.length ? "job-list" : "job-list empty-state";
  legacyContainer.innerHTML = legacy.length
    ? `<p class="field-help">These saved results predate eligibility decisions. They remain viewable for history, but are not recommendations. Run a fresh scan to evaluate them.</p>${legacy.map(renderJobCard).join("")}`
    : "<p>No legacy results in this scan.</p>";
}

function visibleScanResults(scan) {
  // New scan responses expose categories explicitly. Keep the fallback for
  // older API responses, while never adding ineligible diagnostics to cards.
  if (Array.isArray(scan?.eligible_results)
      || Array.isArray(scan?.verification_results)
      || Array.isArray(scan?.legacy_results)) {
    return [
      ...(scan.eligible_results || []),
      ...(scan.verification_results || []),
      ...(scan.legacy_results || []),
    ];
  }
  return scan?.results || [];
}

function bindJobFilters() {
  ["#job-search", "#job-mode-filter", "#job-min-score", "#job-sort"].forEach((selector) => {
    const control = $(selector);
    control?.addEventListener("input", () => {
      if (state.currentScan) renderResults(state.currentScan);
    });
    control?.addEventListener("change", () => {
      if (state.currentScan) renderResults(state.currentScan);
    });
  });
}

function formatScanSummary(summary = {}) {
  if (!summary || !Object.keys(summary).length) return "Source diagnostics unavailable for this saved scan";
  const sourceCounts = (summary.providers || []).map((provider) =>
    `${provider.source}: ${provider.fetched}${provider.status === "failed" ? " failed" : provider.status === "cached" ? " cached" : ""}`
  ).join(" · ");
  return `${summary.eligible_jobs ?? 0} eligible · ${summary.jobs_needing_verification ?? 0} need verification · ${summary.ineligible_jobs ?? 0} ineligible · ${summary.total_jobs_fetched ?? 0} fetched · ${summary.duplicates_removed ?? 0} duplicates merged · ${summary.jobs_rejected_by_relevance ?? 0} irrelevant filtered · ${summary.ranked_out_by_display_limit ?? 0} below top 10${sourceCounts ? ` · ${sourceCounts}` : ""}`;
}

function statusText(value) {
  const labels = {
    meets: "Meets", does_not_meet: "Does not meet", insufficient_evidence: "Needs verification",
    ELIGIBLE: "Eligible", NEEDS_VERIFICATION: "Needs verification", INELIGIBLE: "Ineligible", LEGACY_UNKNOWN: "Legacy — eligibility unavailable",
    complete: "Complete", partial: "Partial source results", failed: "Source unavailable",
  };
  return labels[value] || "Unknown";
}

async function loadHistory() {
  try {
    state.scans = await api("/scans?limit=100");
  } catch (error) {
    state.scans = [];
    notice(error.message, "error");
  }
  $("#stat-scans").textContent = String(state.scans.length);
  const container = $("#scan-history");
  if (!state.scans.length) {
    container.className = "history-list empty-state";
    container.innerHTML = "<p>No scans saved yet.</p>";
    $("#stat-latest").textContent = "Not yet scanned";
    $("#stat-latest-date").textContent = "Run a scan to see matches";
    return;
  }
  const latest = state.scans[0];
  $("#stat-latest").textContent = `${latest.result_count} listing${latest.result_count === 1 ? "" : "s"}`;
  $("#stat-latest-date").textContent = formatDate(latest.started_at);
  container.className = "history-list";
  container.innerHTML = state.scans.map((scan) => `
    <article class="history-row">
      <div class="history-main"><strong>${escapeHTML(formatDate(scan.started_at))}</strong><small>${escapeHTML(scan.result_count)} listings · ${escapeHTML(scan.source_errors?.length || 0)} source issues${scan.diagnostics?.providers?.length ? ` · ${escapeHTML(scan.diagnostics.providers.map((item) => `${item.source} ${item.status}`).join(", "))}` : ""}</small></div>
      <div class="history-right"><span class="history-status ${escapeHTML(scan.status)}">${escapeHTML(statusText(scan.status))}</span><button class="button button-secondary" data-open-scan="${escapeHTML(scan.scan_id)}">View results</button></div>
    </article>`).join("");
}

async function openJob(item) {
  const job = item.job || {};
  const match = item.match || {};
  const details = $("#job-detail-content");
  const evidenceHTML = Object.entries(match.skill_evidence || {}).map(([skill, entries]) => `
    <div class="evidence-item"><strong>${escapeHTML(skill)}</strong>${entries.map((entry) => `<br>${escapeHTML((entry.evidence_level || entry.source).replaceAll("_", " "))}: ${escapeHTML(entry.description)}`).join("")}</div>
  `).join("") || `<p>No supporting skill evidence was found in the saved resume.</p>`;
  const breakdown = Object.entries(match.score_breakdown || {}).map(([key, value]) => `
    <li>${escapeHTML(WEIGHT_LABELS[key] || key)}: ${escapeHTML(value)} of ${escapeHTML(match.score_weights?.[key] ?? 0)} weighted points</li>
  `).join("") || "<li>Insufficient assessed data to calculate a score.</li>";
  const deductionHTML = (match.score_deductions || []).map((item) => `
    <li>${escapeHTML(item.reason)} (${escapeHTML(item.points_lost)} points deducted)</li>
  `).join("");
  const statusText = (value) => value === "meets" ? "Meets" : value === "does_not_meet" ? "Does not meet" : ["insufficient_evidence", "needs_verification"].includes(value) ? "Needs verification" : "Unknown / not assessed";
  const compatibility = [
    ["Experience", match.experience_status ? statusText(match.experience_status) : "Unknown / not assessed"],
    ["Backend professional experience", match.backend_experience_required ? statusText(match.backend_experience_status) : "Not required by extracted job text"],
    ["Seniority level (separate from years)", match.seniority_matched == null ? "Unknown / not assessed" : match.seniority_matched ? "Compatible level" : "Level mismatch"],
    ["Location", match.location_matched == null ? "Unknown / not assessed" : match.location_matched ? "Compatible" : "Not compatible"],
    ["Salary", match.salary_matched == null ? "Unknown / not assessed" : match.salary_matched ? "Compatible" : "Not compatible"],
    ["Work mode", match.work_mode_matched == null ? "Unknown / not assessed" : match.work_mode_matched ? "Compatible" : "Not compatible"],
  ].map(([label, value]) => `<li>${escapeHTML(label)}: ${escapeHTML(value)}</li>`).join("");
  const sourceRecords = job.source_records || job.sources || [{ source: job.source, source_url: job.source_url, application_url: job.application_url }];
  const sourceNames = [...new Set(sourceRecords.map((record) => record.source).filter(Boolean))];
  const sourceLinks = sourceRecords.map((record) => {
    const listing = safeURL(record.source_url);
    const application = safeURL(record.application_url);
    return `${application ? `<a class="button button-primary" href="${escapeHTML(application)}" target="_blank" rel="noopener noreferrer">Apply via ${escapeHTML(record.source || "source")} ↗</a>` : ""}${listing ? `<a class="button button-secondary" href="${escapeHTML(listing)}" target="_blank" rel="noopener noreferrer">View on ${escapeHTML(record.source || "source")} ↗</a>` : ""}`;
  }).join("");
  const missingProfessionalHTML = (match.listed_but_unproven_skills || []).length
    ? `<p>Listed but not demonstrated through professional work: ${escapeHTML(match.listed_but_unproven_skills.join(", "))}</p>` : "";
  const inferredHTML = (match.inferred_skills || []).length
    ? `<p>Model-inferred only (not counted as resume evidence): ${escapeHTML(match.inferred_skills.join(", "))}</p>` : "";
  const skillStatusHTML = (match.skill_requirement_details || [])
    .filter((item) => !["mentioned", "professional_experience_alternative"].includes(item.requirement))
    .map((item) => `<li><strong>${escapeHTML(item.skill)}</strong>: ${escapeHTML(statusText(item.eligibility_status || item.status))}${item.requirement === "professional_experience" ? ` · dated professional use: ${item.professional_experience_years == null ? "not established" : `${escapeHTML(item.professional_experience_years)} years`}` : ""}</li>`)
    .join("");
  const alternativeGroups = (match.professional_skill_groups || []).map((group) =>
    `<li>${escapeHTML(group.skills.join(" / "))}: ${escapeHTML(statusText(group.status))}</li>`
  ).join("");
  const backendYearsText = match.backend_experience_required
    ? match.candidate_backend_experience_years == null ? "No dated backend work evidence found." : `${escapeHTML(match.candidate_backend_experience_years)} years documented in backend work history.`
    : "";
  details.innerHTML = `
    <div class="detail-content">
      <p class="eyebrow">${escapeHTML(sourceNames.join(" · ") || "JOB LISTING")}</p>
      <h2 id="dialog-title">${escapeHTML(job.job_title || match.job_title || "Untitled role")}</h2>
      <p class="detail-company">${escapeHTML(job.company || match.company || "Company unavailable")} · ${escapeHTML(job.location || "Location not listed")}</p>
      <div class="detail-score-row"><strong>${match.match_score == null ? "—" : `${Math.round(match.match_score)}%`}</strong><span>Eligibility: <b>${escapeHTML(eligibilityState(item))}</b><br>${escapeHTML(match.eligibility_explanation || (eligibilityState(item) === "LEGACY_UNKNOWN" ? "This saved result predates eligibility decisions and is not confirmed eligible. Run a fresh scan." : ""))}<br>${escapeHTML(match.score_basis || "Weighted compatibility score; not a hiring probability.")}<br>Score dimensions assessed: ${Math.round((match.evidence_coverage_ratio || 0) * 100)}%</span></div>
      ${match.requirement_diagnostics ? `<p class="field-help">Requirements extracted: ${escapeHTML(match.requirement_diagnostics.mandatory_extracted)} mandatory, ${escapeHTML(match.requirement_diagnostics.preferred_extracted)} preferred, ${escapeHTML(match.requirement_diagnostics.mentioned_not_classified_as_required)} mentioned. ${escapeHTML(match.requirement_diagnostics.needs_verification)} mandatory requirement(s) need evidence verification.</p>` : ""}
      ${match.eligibility_requirements?.length ? `<section class="detail-section"><h3>Mandatory requirements</h3><ul>${match.eligibility_requirements.map((item) => `<li><strong>${escapeHTML(item.requirement_name)}</strong>: ${escapeHTML(statusText(item.status))} — ${escapeHTML(item.reason)}${item.source_text ? `<br><small>JD: “${escapeHTML(item.source_text)}”</small>` : ""}</li>`).join("")}</ul></section>` : ""}
      <section class="detail-section"><h3>Why this role matches</h3><ul>${breakdown}</ul>${deductionHTML ? `<h4>Points deducted</h4><ul>${deductionHTML}</ul>` : ""}</section>
      <section class="detail-section"><h3>Skills already evidenced</h3><div class="skill-row">${skillChips(match.matched_skills || [])}</div>${evidenceHTML}</section>
      <section class="detail-section"><h3>Skill evidence</h3><p>Mandatory requirements needing evidence</p><div class="skill-row">${skillChips(match.missing_required_skills || [], true)}</div>${missingProfessionalHTML}${skillStatusHTML ? `<p>Requirement evidence status</p><ul>${skillStatusHTML}</ul>` : ""}<p>Other skill gaps</p><div class="skill-row">${skillChips((match.missing_skills || []).filter((skill) => !(match.missing_required_skills || []).includes(skill) && !(match.missing_preferred_skills || []).includes(skill)), true)}</div><p>Missing preferred skills: ${escapeHTML((match.missing_preferred_skills || []).join(", ") || "None identified")}</p><p>Skills mentioned but not classified as requirements: ${escapeHTML((job.other_skills || []).join(", ") || "None")}</p>${inferredHTML}${alternativeGroups ? `<p>Alternative professional skill groups</p><ul>${alternativeGroups}</ul>` : ""}</section>
      <section class="detail-section"><h3>Compatibility checks</h3><ul>${compatibility}</ul><p>Total professional experience documented: ${match.candidate_total_experience_years == null ? "Insufficient dated work history" : `${escapeHTML(match.candidate_total_experience_years)} years`}.</p>${backendYearsText ? `<p>${backendYearsText}</p>` : ""}<p>Experience requirement: ${job.minimum_experience == null && job.maximum_experience == null ? match.backend_experience_required ? "Backend professional experience required; no numeric threshold extracted" : "Not listed" : job.minimum_experience != null && job.maximum_experience != null ? `${escapeHTML(job.minimum_experience)}–${escapeHTML(job.maximum_experience)} years` : job.minimum_experience != null ? `${escapeHTML(job.minimum_experience)}+ years` : `Up to ${escapeHTML(job.maximum_experience)} years`}${job.experience_requirement_preferred ? " (preferred)" : ""}. Salary: ${job.minimum_salary == null && job.maximum_salary == null ? job.salary_display ? escapeHTML(job.salary_display) : "Not listed" : escapeHTML(`${job.salary_currency || ""} ${job.minimum_salary ?? "?"}–${job.maximum_salary ?? "?"} ${job.salary_period || ""}`)}.</p></section>
      <section class="detail-section"><h3>Job description</h3><p class="detail-description">${escapeHTML(job.job_description || "Description not provided by the source.")}</p></section>
      <div class="detail-actions">${sourceLinks}</div>
    </div>`;
  $("#job-dialog").showModal();
}

async function openScan(scanId) {
  try {
    const scan = await api(`/scans/${encodeURIComponent(scanId)}`);
    activateView("overview");
    const issueCount = scan.source_errors?.length || 0;
    const diagnostics = scan.diagnostics || {};
    const summaryText = diagnostics.providers?.length ? formatScanSummary(diagnostics) : "Saved scan source diagnostics unavailable";
    renderResults(visibleScanResults(scan), `${statusText(scan.status)} · ${formatDate(scan.started_at)} · ${summaryText}${issueCount ? ` · ${issueCount} source issue(s)` : ""}`);
    if (issueCount) notice(scan.source_errors.join("; "), "warning");
  } catch (error) {
    notice(error.message, "error");
  }
}

async function runScan() {
  const button = $("#scan-button");
  button.disabled = true;
  button.innerHTML = '<span aria-hidden="true">◌</span> Scanning… 0s';
  const started = Date.now();
  const timer = setInterval(() => { button.innerHTML = '<span aria-hidden="true">◌</span> Scanning… ' + Math.round((Date.now()-started)/1000) + 's (44 company boards + sources)'; }, 1000);
  try {
    await api("/jobs/scan/start", { method: "POST" });
    let scan = null;
    for (let i = 0; i < 180; i++) {
      await new Promise(r => setTimeout(r, 5000));
      const st = await api("/jobs/scan/status");
      if (st.status === "done") { scan = st.result; break; }
      if (st.status === "error") throw new Error(st.error || "Scan failed");
    }
    if (!scan) throw new Error("Scan still running after 15 minutes; check Scan history later.");
    const summary = scan.summary || {};
    // The POST response keeps `results` backward-compatible as eligible-only;
    // include persisted verification/legacy categories for the dashboard.
    renderResults(visibleScanResults(scan), formatScanSummary(summary));
    await loadHistory();
    activateView("overview");
    const alertMessage = scan.email_alert_status === "sent" ? " Email alert sent." : scan.email_alert_status === "delivery_failed" ? " Email alert delivery failed; scan results are saved." : "";
    const failed = (summary.providers || []).filter((item) => item.status === "failed");
    const failureMessage = failed.length ? ` ${failed.map((item) => `${item.source} failed`).join(", ")}; other providers continued.` : "";
    const verificationCount = summary.jobs_needing_verification ?? (scan.verification_results || []).length;
    const visibleCount = (summary.final_jobs_displayed ?? scan.result_count ?? 0) + verificationCount;
    const noticeText = scan.result_count
      ? `Scan complete. ${summary.final_jobs_displayed ?? scan.result_count} confirmed eligible listing${(summary.final_jobs_displayed ?? scan.result_count) === 1 ? "" : "s"} shown${verificationCount ? `; ${verificationCount} more need evidence verification` : ""}.${failureMessage}${alertMessage}`
      : verificationCount
        ? `No confirmed-eligible listings. ${verificationCount} relevant listing${verificationCount === 1 ? " needs" : "s need"} evidence verification.${failureMessage}${alertMessage}`
        : `No relevant listings passed the current role and location filters.${failureMessage}${alertMessage}`;
    notice(noticeText, visibleCount ? failed.length ? "warning" : "success" : "warning");
  } catch (error) {
    notice(error.message, "error");
    await loadHistory();
  } finally {
    clearInterval(timer);
    button.disabled = false;
    button.innerHTML = '<span aria-hidden="true">⌕</span> Scan jobs';
  }
}

async function saveProfile() {
  let profile;
  try { profile = JSON.parse($("#profile-json").value); }
  catch { notice("Profile JSON is not valid. Check commas and brackets, then save again.", "error"); return; }
  try {
    state.profile = await api("/candidate/profile", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(profile),
    });
    $("#profile-json").value = JSON.stringify(state.profile, null, 2);
    $("#profile-state").textContent = "Saved";
    $("#profile-state").classList.add("saved");
    notice("Reviewed candidate profile saved.");
  } catch (error) { notice(error.message, "error"); }
}

async function savePreferences(event) {
  event.preventDefault();
  const weights = Object.fromEntries(Object.keys(WEIGHT_LABELS).map((key) => [key, Number($(`#weight-${key}`).value || 0)]));
  const salaryText = $("#salary").value.trim();
  const preferences = {
    target_roles: commaValues($("#roles").value),
    preferred_locations: commaValues($("#locations").value),
    minimum_salary_lpa: salaryText ? Number(salaryText) : null,
    work_mode: $("#work-mode").value,
    scoring_weights: weights,
  };
  try {
    state.preferences = await api("/candidate/preferences", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(preferences),
    });
    renderWeights({ ...DEFAULT_WEIGHTS, ...(state.preferences.scoring_weights || {}) });
    notice("Job preferences saved.");
  } catch (error) { notice(error.message, "error"); }
}

async function saveAutomation(event) {
  event.preventDefault();
  const settings = {
    daily_scans_enabled: $("#daily-enabled").checked,
    daily_scan_time: $("#daily-time").value || "08:00",
    timezone: $("#daily-timezone").value.trim(),
    email_alerts_enabled: $("#email-enabled").checked,
    minimum_match_score: Number($("#email-threshold").value || 70),
  };
  try {
    await api("/automation/settings", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(settings),
    });
    await loadAutomation();
    const state = $("#automation-state").textContent;
    notice(settings.email_alerts_enabled && !$("#smtp-state").textContent.startsWith("SMTP is configured")
      ? "Automation settings saved. Add SMTP environment settings before email alerts can be delivered."
      : `Automation settings saved. ${state}.`);
  } catch (error) { notice(error.message, "error"); }
}

async function uploadResume(file) {
  const input = $("#resume-file");
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  try {
    notice("Reading PDF and extracting a draft profile…", "warning");
    const response = await api("/resume/upload", { method: "POST", body: form });
    $("#profile-json").value = JSON.stringify(response.profile, null, 2);
    $("#profile-state").textContent = "Review draft";
    $("#profile-state").classList.remove("saved");
    activateView("profile");
    notice("Profile draft ready. Review it and choose Save reviewed profile to keep changes.");
  } catch (error) { notice(error.message, "error"); }
  finally { input.value = ""; }
}

async function initialize() {
  bindJobFilters();
  $(".main-nav").addEventListener("click", (event) => {
    const button = event.target.closest("[data-view]");
    if (button) activateView(button.dataset.view);
  });
  document.addEventListener("click", (event) => {
    const go = event.target.closest("[data-go]");
    if (go) activateView(go.dataset.go);
    const jobButton = event.target.closest("[data-open-job]");
    if (jobButton) {
      const article = jobButton.closest("[data-job]");
      try { openJob(JSON.parse(article.dataset.job)); } catch { notice("Could not open this listing.", "error"); }
    }
    const scanButton = event.target.closest("[data-open-scan]");
    if (scanButton) openScan(scanButton.dataset.openScan);
  });
  $("#scan-button").addEventListener("click", runScan);
  $("#save-profile").addEventListener("click", saveProfile);
  $("#preferences-form").addEventListener("submit", savePreferences);
  $("#automation-form").addEventListener("submit", saveAutomation);
  $("#resume-file").addEventListener("change", (event) => uploadResume(event.target.files[0]));
  $("#close-dialog").addEventListener("click", () => $("#job-dialog").close());
  $("#job-dialog").addEventListener("click", (event) => {
    if (event.target === $("#job-dialog")) $("#job-dialog").close();
  });
  const health = await api("/health").catch(() => null);
  if (!health) {
    $(".topbar-right").innerHTML = '<span class="connection-indicator" style="background:#c76852"></span> API unavailable';
  }
  await Promise.all([loadProfile(), loadPreferences(), loadHistory(), loadAutomation()]);
  if (state.scans.length) {
    try {
      const latest = await api(`/scans/${encodeURIComponent(state.scans[0].scan_id)}`);
      renderResults(visibleScanResults(latest), `Last scan · ${formatDate(latest.started_at)} · ${formatScanSummary(latest.diagnostics || {})}`);
    } catch { /* history remains accessible if a saved scan cannot be read */ }
  }
}

document.addEventListener("DOMContentLoaded", initialize);

// Evidence-grounded tailoring panel
document.getElementById('tailor-button')?.addEventListener('click', async () => {
  const out = document.getElementById('tailor-output');
  const jd = document.getElementById('tailor-jd').value.trim();
  if (jd.length < 20) { out.textContent = 'Paste a fuller JD first.'; return; }
  out.textContent = 'Running agent...';
  try {
    const r = await fetch('/agent/run', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({jd_text: jd})});
    const d = await r.json();
    out.textContent = (d.warning ? '⚠ ' + d.warning + '\n\n' : '') +
      'Evidence coverage: ' + d.evidence_coverage_pct + '%\n' +
      'Proven: ' + d.proven_skills.join(', ') + '\n' +
      'Weak: ' + d.weak_skills.join(', ') + '\n' +
      'Missing: ' + d.missing_skills.join(', ') + '\n\n' +
      'Tailored bullets (cited):\n' + d.tailored_bullets.join('\n') + '\n\n' +
      'Learning plan:\n' + d.learning_plan.map(x => '- ' + x.skill + ': ' + x.action).join('\n');
  } catch (e) { out.textContent = 'Error: ' + e.message; }
});

// Alert-mail ingest panel
document.getElementById('alert-button')?.addEventListener('click', async () => {
  const out = document.getElementById('alert-output');
  const text = document.getElementById('alert-text').value.trim();
  if (text.length < 20) { out.textContent = 'Paste the full alert email text first.'; return; }
  out.textContent = 'Parsing alert jobs...';
  try {
    const r = await fetch('/jobs/ingest-alert', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({text, source:'alert-email'})});
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Ingest failed');
    out.innerHTML = '<p><strong>' + d.parsed + ' job(s) parsed</strong> — scored against your profile:</p>' +
      d.results.map(x => '<div class="job-card"><strong>' + escapeHTML(x.job.job_title) + '</strong> · ' +
        Math.round(x.match.match_score || 0) + '% · ' + (x.relevant ? 'relevant' : 'filtered: ' + escapeHTML(x.filter_reason || '')) +
        (x.job.apply_url ? ' · <a href="' + escapeHTML(x.job.apply_url) + '" target="_blank" rel="noopener noreferrer">Open / apply ↗</a>' : '') +
        '</div>').join('');
  } catch (e) { out.textContent = 'Error: ' + e.message; }
});
