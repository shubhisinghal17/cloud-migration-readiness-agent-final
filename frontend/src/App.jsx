import React, { useEffect, useMemo, useState } from "react";
import AppEditorPanel from "./components/AppEditorPanel.jsx";
import TraceViewer, { VerdictBadge } from "./components/TraceViewer.jsx";

const REQUIRED_GATES = [
  { id: "inspect_app_overview", label: "Overview" },
  { id: "inspect_dependencies", label: "Dependencies" },
  { id: "inspect_database", label: "Database" },
  { id: "inspect_security", label: "Security" },
  { id: "estimate_cloud_cost", label: "Cloud Cost" },
];

const DEFAULT_CUSTOM_SPEC = {
  name: "Realtime Checkout Service",
  owner: "E-Commerce",
  runtime: "Python 3.11",
  framework: "FastAPI",
  dependencies: ["fastapi@0.110.0", "pydantic@2.7.0"],
  database: { type: "PostgreSQL", version: "16.1", managed_cloud_supported: true },
  security: {
    auth_standard: "OIDC / OAuth2",
    data_classification: "Confidential",
    tls_version: "1.3",
    hardcoded_secrets: false,
  },
  infrastructure: {
    vcpu: 4,
    memory_gb: 8,
    instances: 2,
    db_storage_gb: 150,
    environment: "production",
  },
};

function formatUsd(val) {
  if (val === null || val === undefined) return "N/A";
  return `$${Number(val).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default function App() {
  const [health, setHealth] = useState({ ollama_available: false, model_installed: false, model: "qwen3:8b" });
  const [apps, setApps] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [auditResults, setAuditResults] = useState({});
  const [mode, setMode] = useState("mock");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [simulateRecovery, setSimulateRecovery] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [isPortfolioRunning, setIsPortfolioRunning] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [showCustomModal, setShowCustomModal] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => {});

    fetch("/api/apps")
      .then((r) => r.json())
      .then((data) => {
        const list = data.apps || [];
        setApps(list);
        const seeded = {};
        for (const item of list) {
          if (item.saved_audit) {
            seeded[item.app_id] = {
              app_id: item.app_id,
              spec: item.spec,
              ground_truth: item.ground_truth,
              summary: item.saved_audit.summary,
              trace: item.saved_audit.trace,
            };
          }
        }
        setAuditResults(seeded);
        if (list.length > 0) setSelectedId(list[0].app_id);
      })
      .catch((err) => setErrorMsg(`Failed to load apps from API: ${err.message}`));
  }, []);

  const selectedApp = useMemo(
    () => apps.find((a) => a.app_id === selectedId) || null,
    [apps, selectedId]
  );

  const selectedAudit = selectedId ? auditResults[selectedId] : null;

  const getAppVerdict = (item) => {
    const res = auditResults[item.app_id];
    const assessed = res?.summary?.assessment?.status;
    return assessed || item.ground_truth?.expected_status || null;
  };

  const getAppCostBreakdown = (item) => {
    const res = auditResults[item.app_id];
    if (res?.summary?.cost_estimate) return res.summary.cost_estimate;
    if (item.cost_estimate) return item.cost_estimate;
    return null;
  };

  const getAppMonthlyCost = (item) => {
    const breakdown = getAppCostBreakdown(item);
    return breakdown ? breakdown.total_monthly_usd : null;
  };

  const filteredApps = useMemo(() => {
    return apps.filter((item) => {
      const verdict = getAppVerdict(item);
      if (statusFilter !== "ALL" && verdict !== statusFilter) return false;
      const q = search.trim().toLowerCase();
      if (!q) return true;
      return (
        item.app_id.toLowerCase().includes(q) ||
        item.name.toLowerCase().includes(q) ||
        item.owner.toLowerCase().includes(q) ||
        (item.spec?.runtime || "").toLowerCase().includes(q)
      );
    });
  }, [apps, auditResults, search, statusFilter]);

  const kpis = useMemo(() => {
    let ready = 0;
    let blocked = 0;
    let incomplete = 0;
    let readyCost = 0;
    for (const item of apps) {
      const v = getAppVerdict(item);
      if (v === "READY_FOR_REVIEW") {
        ready += 1;
        const c = getAppMonthlyCost(item);
        if (c !== null) readyCost += c;
      } else if (v === "NOT_READY") {
        blocked += 1;
      } else if (v === "NEEDS_MORE_INFO") {
        incomplete += 1;
      }
    }
    return { total: apps.length, ready, blocked, incomplete, readyCost };
  }, [apps, auditResults]);

  const runStreamAudit = (appId) => {
    setErrorMsg("");
    setIsStreaming(true);
    setAuditResults((prev) => ({
      ...prev,
      [appId]: {
        ...(prev[appId] || {}),
        app_id: appId,
        summary: null,
        trace: [],
      },
    }));

    const url = `/api/audit/${encodeURIComponent(appId)}/stream?mode=${mode}&simulate_recovery=${simulateRecovery && mode === "mock"}`;
    const es = new EventSource(url);

    es.addEventListener("step", (evt) => {
      const stepObj = JSON.parse(evt.data);
      setAuditResults((prev) => {
        const current = prev[appId] || { app_id: appId, trace: [] };
        return {
          ...prev,
          [appId]: {
            ...current,
            trace: [...(current.trace || []), stepObj],
          },
        };
      });
    });

    es.addEventListener("done", (evt) => {
      const payload = JSON.parse(evt.data);
      setAuditResults((prev) => ({ ...prev, [appId]: payload }));
      setIsStreaming(false);
      es.close();
    });

    es.addEventListener("error", (evt) => {
      let msg = "Audit stream failed.";
      try {
        if (evt.data) msg = JSON.parse(evt.data).message || msg;
      } catch {}
      setErrorMsg(msg);
      setIsStreaming(false);
      es.close();
    });
  };

  const runPortfolioAudit = async () => {
    setErrorMsg("");
    setIsPortfolioRunning(true);
    try {
      const resp = await fetch("/api/audit/portfolio", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode, save_report: true }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      setAuditResults((prev) => {
        const next = { ...prev };
        for (const r of data.results || []) {
          next[r.app_id] = {
            ...(next[r.app_id] || {}),
            app_id: r.app_id,
            summary: r.summary,
            trace: r.trace,
          };
        }
        return next;
      });
    } catch (err) {
      setErrorMsg(`Portfolio audit failed: ${err.message}`);
    } finally {
      setIsPortfolioRunning(false);
    }
  };

  const handleOverrideSubmit = async (appId, specOverride) => {
    setErrorMsg("");
    setIsStreaming(true);
    try {
      const resp = await fetch(`/api/audit/${encodeURIComponent(appId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode, spec_override: specOverride }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = await resp.json();
      setAuditResults((prev) => ({ ...prev, [appId]: payload }));
      setIsEditing(false);
    } catch (err) {
      setErrorMsg(`In-memory re-audit failed: ${err.message}`);
    } finally {
      setIsStreaming(false);
    }
  };

  const handleCustomSubmit = async (appId, spec) => {
    setErrorMsg("");
    setIsStreaming(true);
    try {
      const resp = await fetch("/api/audit/custom", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ app_id: appId, mode, spec }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = await resp.json();
      setApps((prev) => {
        const exists = prev.some((a) => a.app_id === appId);
        const entry = {
          app_id: appId,
          name: spec.name || "Custom Workload",
          owner: spec.owner || "Engineering",
          spec,
          ground_truth: payload.ground_truth,
          cost_estimate: payload.summary?.cost_estimate || null,
        };
        return exists ? prev.map((a) => (a.app_id === appId ? entry : a)) : [entry, ...prev];
      });
      setAuditResults((prev) => ({ ...prev, [appId]: payload }));
      setSelectedId(appId);
      setShowCustomModal(false);
    } catch (err) {
      setErrorMsg(`Custom audit failed: ${err.message}`);
    } finally {
      setIsStreaming(false);
    }
  };

  const activeSpec = selectedAudit?.spec || selectedApp?.spec;
  const activeSummary = selectedAudit?.summary;
  const activeAssessment = activeSummary?.assessment;
  const activeCost = activeSummary?.cost_estimate || selectedApp?.cost_estimate;
  const completedGates = new Set(activeSummary?.inspected_dimensions || []);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <h1>Cloud Migration Readiness Review Agent</h1>
          <p>
            Sense–Think–Act pre-migration triage console · Deterministic 5-gate verification &amp; cost estimation
          </p>
        </div>

        <div className="topbar-controls">
          <div className="health-pill" title="Local Ollama inference availability">
            <span className={`dot ${health.ollama_available && health.model_installed ? "online" : ""}`} />
            {health.ollama_available
              ? health.model_installed
                ? `Ollama Ready (${health.model})`
                : `Ollama Online (${health.model} missing)`
              : "Ollama Offline (Mock Ready)"}
          </div>

          <div className="mode-toggle" role="group" aria-label="Execution mode">
            <button
              type="button"
              className={mode === "mock" ? "active" : ""}
              onClick={() => setMode("mock")}
            >
              Deterministic Mock
            </button>
            <button
              type="button"
              className={mode === "live" ? "active" : ""}
              onClick={() => setMode("live")}
            >
              Live {health.model}
            </button>
          </div>

          <button
            type="button"
            className="btn"
            onClick={() => setShowCustomModal(true)}
          >
            + Custom Workload
          </button>

          <button
            type="button"
            className="btn btn-primary"
            disabled={isPortfolioRunning || isStreaming}
            onClick={runPortfolioAudit}
          >
            {isPortfolioRunning ? "Auditing Portfolio..." : `Run All ${apps.length} Apps`}
          </button>
        </div>
      </header>

      {errorMsg && <div className="error-banner">{errorMsg}</div>}

      <section className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Total Workloads</div>
          <div className="kpi-value">{kpis.total}</div>
          <div className="kpi-sub">Portfolio inventory</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Ready for Review</div>
          <div className="kpi-value" style={{ color: "var(--ready)" }}>{kpis.ready}</div>
          <div className="kpi-sub">All 5 gates passed</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Not Ready (Blocked)</div>
          <div className="kpi-value" style={{ color: "var(--blocked)" }}>{kpis.blocked}</div>
          <div className="kpi-sub">Legacy / security blockers</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Needs More Info</div>
          <div className="kpi-value" style={{ color: "var(--info)" }}>{kpis.incomplete}</div>
          <div className="kpi-sub">Missing / Unknown fields</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Ready Run-Rate</div>
          <div className="kpi-value" style={{ color: "var(--accent)" }}>
            {formatUsd(kpis.readyCost)}
          </div>
          <div className="kpi-sub">Est. monthly ({formatUsd(kpis.readyCost * 12)}/yr)</div>
        </div>
      </section>

      <main className="workspace-grid">
        <section className="panel">
          <div className="panel-header">
            <h2>Application Portfolio ({filteredApps.length})</h2>
          </div>

          <div className="filters-bar">
            <input
              className="search-input"
              placeholder="Search ID, app name, owner, runtime..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            {["ALL", "READY_FOR_REVIEW", "NOT_READY", "NEEDS_MORE_INFO"].map((status) => (
              <button
                key={status}
                type="button"
                className={`filter-chip ${statusFilter === status ? "active" : ""}`}
                onClick={() => setStatusFilter(status)}
              >
                {status === "ALL" ? "All" : status.replaceAll("_", " ")}
              </button>
            ))}
          </div>

          <div className="app-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Workload</th>
                  <th>Verdict</th>
                  <th>Est. / Mo</th>
                  <th>
                    {statusFilter === "NEEDS_MORE_INFO"
                      ? "Missing Info to Refine Cost"
                      : statusFilter === "NOT_READY"
                      ? "Extra Infra Info for Real Cost"
                      : statusFilter === "READY_FOR_REVIEW"
                      ? "Cost Confidence"
                      : "Missing / Extra Infra Info Needed"}
                  </th>
                </tr>
              </thead>
              <tbody>
                {filteredApps.map((item) => {
                  const verdict = getAppVerdict(item);
                  const costObj = getAppCostBreakdown(item);
                  const cost = costObj?.total_monthly_usd ?? null;
                  const isMinimum = costObj?.is_minimum_estimate;
                  const missingItems = costObj?.missing_cost_info || [];
                  const extraInfraItems = costObj?.extra_infra_info_needed || [];
                  return (
                    <tr
                      key={item.app_id}
                      className={`app-row ${selectedId === item.app_id ? "selected" : ""}`}
                      onClick={() => {
                        setSelectedId(item.app_id);
                        setIsEditing(false);
                      }}
                    >
                      <td className="mono" style={{ fontWeight: 600, whiteSpace: "nowrap" }}>{item.app_id}</td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{item.name}</div>
                        <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
                          {item.owner} · {item.spec?.runtime || <em>runtime: null</em>}
                        </div>
                      </td>
                      <td><VerdictBadge status={verdict} /></td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        <div className="mono" style={{ fontWeight: 600 }}>
                          {cost !== null ? (isMinimum ? `Min. ${formatUsd(cost)}` : formatUsd(cost)) : "N/A"}
                        </div>
                        {verdict === "NEEDS_MORE_INFO" && (
                          <div className="cost-sublabel info">Min. cost (could change)</div>
                        )}
                        {verdict === "NOT_READY" && (
                          <div className="cost-sublabel blocked">Minimum baseline</div>
                        )}
                        {verdict === "READY_FOR_REVIEW" && (
                          <div className="cost-sublabel ready">Full estimate</div>
                        )}
                      </td>
                      <td style={{ minWidth: 210 }}>
                        {verdict === "NEEDS_MORE_INFO" && missingItems.length > 0 ? (
                          <ul className="cost-context-list info">
                            {missingItems.map((txt, idx) => (
                              <li key={idx}>{txt}</li>
                            ))}
                          </ul>
                        ) : verdict === "NOT_READY" && extraInfraItems.length > 0 ? (
                          <ul className="cost-context-list blocked">
                            {extraInfraItems.map((txt, idx) => (
                              <li key={idx}>{txt}</li>
                            ))}
                          </ul>
                        ) : (
                          <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                            Complete technical &amp; sizing specs
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        <section className="panel">
          {!selectedApp ? (
            <div className="detail-body">Select an application from the portfolio table.</div>
          ) : (
            <>
              <div className="panel-header">
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <h2 className="mono">{selectedApp.app_id}</h2>
                    <span style={{ fontWeight: 600 }}>{activeSpec?.name || selectedApp.name}</span>
                    <VerdictBadge status={activeAssessment?.status || selectedApp.ground_truth?.expected_status} />
                  </div>
                  <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 2 }}>
                    Owner: {activeSpec?.owner || selectedApp.owner}
                  </div>
                </div>

                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
                  {mode === "mock" && (
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: "0.78rem", color: "var(--muted)", cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={simulateRecovery}
                        onChange={(e) => setSimulateRecovery(e.target.checked)}
                      />
                      Guardrail recovery demo
                    </label>
                  )}
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setIsEditing((v) => !v)}
                  >
                    {isEditing ? "Close Editor" : "Edit Fields & Re-Audit"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={isStreaming}
                    onClick={() => runStreamAudit(selectedApp.app_id)}
                  >
                    {isStreaming ? "Auditing..." : "Run Audit"}
                  </button>
                </div>
              </div>

              <div className="detail-body">
                {isEditing && (
                  <div className="card-box">
                    <h3>In-Memory Spec Sandbox (Test Fixing Missing Fields / Blockers)</h3>
                    <AppEditorPanel
                      initialAppId={selectedApp.app_id}
                      initialSpec={activeSpec}
                      isSubmitting={isStreaming}
                      onSubmit={handleOverrideSubmit}
                      onCancel={() => setIsEditing(false)}
                    />
                  </div>
                )}

                <div>
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 6 }}>
                    INSPECTION &amp; COST GATES ({completedGates.size}/5)
                  </div>
                  <div className="gates-row">
                    {REQUIRED_GATES.map((g) => (
                      <div key={g.id} className={`gate-pill ${completedGates.has(g.id) ? "done" : ""}`}>
                        {completedGates.has(g.id) ? "✓ " : "○ "}
                        {g.label}
                      </div>
                    ))}
                  </div>
                </div>

                {activeAssessment && (
                  <div className="card-box">
                    <h3>Final Assessment</h3>
                    <p style={{ margin: "0 0 8px", fontSize: "0.88rem" }}>
                      {activeAssessment.rationale}
                    </p>
                    {activeAssessment.missing_or_unknown_fields?.length > 0 && (
                      <div style={{ fontSize: "0.82rem", color: "var(--info)" }}>
                        <strong>Missing / Unknown Fields:</strong>{" "}
                        <span className="mono">
                          {activeAssessment.missing_or_unknown_fields.join(", ")}
                        </span>
                      </div>
                    )}
                  </div>
                )}

                <div className="card-box">
                  <h3>Deterministic Cloud Cost Estimate</h3>
                  {activeCost ? (
                    <>
                      {activeCost.estimate_type === "MINIMUM_ESTIMATE" && (
                        <div className="cost-banner cost-banner-info">
                          <strong>Minimum Estimated Cost — Could Change:</strong>{" "}
                          {activeCost.cost_note}
                        </div>
                      )}
                      {activeCost.estimate_type === "MINIMUM_BASELINE" && (
                        <div className="cost-banner cost-banner-blocked">
                          <strong>Minimum Baseline Cost:</strong>{" "}
                          {activeCost.cost_note}
                        </div>
                      )}

                      <div className="cost-grid">
                        <div className="cost-stat">
                          <div className="label">
                            {activeCost.estimate_type === "MINIMUM_ESTIMATE"
                              ? "Min. Cost / Mo (May Change)"
                              : activeCost.estimate_type === "MINIMUM_BASELINE"
                              ? "Min. Baseline / Mo"
                              : "Monthly Estimate"}
                          </div>
                          <div className="val" style={{ color: "var(--accent)" }}>
                            {activeCost.is_minimum_estimate ? "Min. " : ""}
                            {formatUsd(activeCost.total_monthly_usd)}
                          </div>
                        </div>
                        <div className="cost-stat">
                          <div className="label">Compute / DB Split</div>
                          <div className="val" style={{ fontSize: "0.92rem" }}>
                            {formatUsd(activeCost.compute_monthly_usd)} / {formatUsd(activeCost.database_monthly_usd)}
                          </div>
                        </div>
                        <div className="cost-stat">
                          <div className="label">Monthly Range</div>
                          <div className="val" style={{ fontSize: "0.92rem" }}>
                            {formatUsd(activeCost.range_monthly_usd?.[0])}–{formatUsd(activeCost.range_monthly_usd?.[1])}
                          </div>
                        </div>
                        <div className="cost-stat">
                          <div className="label">Annual ({activeCost.environment})</div>
                          <div className="val" style={{ fontSize: "0.92rem" }}>
                            {formatUsd(activeCost.annual_usd)}
                          </div>
                        </div>
                      </div>

                      {activeCost.missing_cost_info?.length > 0 && (
                        <div className="cost-detail-list">
                          <div className="cost-detail-title info">
                            Missing Information Needed to Estimate Cost Better:
                          </div>
                          <ul>
                            {activeCost.missing_cost_info.map((line, i) => (
                              <li key={i}>{line}</li>
                            ))}
                          </ul>
                          {activeCost.used_floor_defaults && Object.keys(activeCost.used_floor_defaults).length > 0 && (
                            <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 6 }}>
                              Minimum floor defaults applied for missing fields:{" "}
                              <span className="mono">
                                {Object.entries(activeCost.used_floor_defaults)
                                  .map(([k, v]) => `${k}=${v}`)
                                  .join(", ")}
                              </span>
                            </div>
                          )}
                        </div>
                      )}

                      {activeCost.extra_infra_info_needed?.length > 0 && (
                        <div className="cost-detail-list">
                          <div className="cost-detail-title blocked">
                            Extra Infrastructure Information Needed for Real Estimated Cost:
                          </div>
                          <ul>
                            {activeCost.extra_infra_info_needed.map((line, i) => (
                              <li key={i}>{line}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </>
                  ) : (
                    <p style={{ margin: 0, fontSize: "0.84rem", color: "var(--muted)" }}>
                      No cost breakdown available yet. Run an audit to compute the cost estimate.
                    </p>
                  )}
                </div>

                <TraceViewer trace={selectedAudit?.trace} isStreaming={isStreaming} />
              </div>
            </>
          )}
        </section>
      </main>

      {showCustomModal && (
        <div className="modal-backdrop" onClick={() => setShowCustomModal(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <h2 style={{ marginTop: 0, marginBottom: 12 }}>Submit Custom Workload for Triage</h2>
            <AppEditorPanel
              initialAppId={`CUSTOM-${String(apps.length + 1).padStart(2, "0")}`}
              initialSpec={DEFAULT_CUSTOM_SPEC}
              isNewCustom
              isSubmitting={isStreaming}
              onSubmit={handleCustomSubmit}
              onCancel={() => setShowCustomModal(false)}
            />
          </div>
        </div>
      )}
    </div>
  );
}
