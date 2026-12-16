import React, { useState } from "react";

export function VerdictBadge({ status }) {
  if (status === "READY_FOR_REVIEW") {
    return <span className="badge badge-ready">READY_FOR_REVIEW</span>;
  }
  if (status === "NOT_READY") {
    return <span className="badge badge-blocked">NOT_READY</span>;
  }
  if (status === "NEEDS_MORE_INFO") {
    return <span className="badge badge-info">NEEDS_MORE_INFO</span>;
  }
  return <span className="badge badge-neutral">PENDING</span>;
}

export default function TraceViewer({ trace, isStreaming }) {
  const [expandedSteps, setExpandedSteps] = useState({});

  const toggleRaw = (stepNum) => {
    setExpandedSteps((prev) => ({ ...prev, [stepNum]: !prev[stepNum] }));
  };

  if (!trace || trace.length === 0) {
    return (
      <div className="card-box">
        <h3>Sense–Think–Act Execution Trace</h3>
        <p style={{ margin: 0, color: "var(--muted)", fontSize: "0.85rem" }}>
          {isStreaming
            ? "Starting agent loop and waiting for Step 1..."
            : "No execution trace loaded yet. Click 'Run Audit' to execute the agent loop."}
        </p>
      </div>
    );
  }

  return (
    <div className="card-box">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
        <h3 style={{ margin: 0 }}>Sense–Think–Act Execution Trace ({trace.length} steps)</h3>
        {isStreaming && <span className="badge badge-info">Streaming steps...</span>}
      </div>
      <div className="trace-list">
        {trace.map((item) => {
          const isFailed =
            !item.parse_ok ||
            !item.validation_ok ||
            (item.check || "").startsWith("FAILED");
          const isPassed = (item.check || "").startsWith("PASSED");
          const showRaw = !!expandedSteps[item.step];

          return (
            <div
              key={item.step}
              className={`trace-step ${isFailed ? "blocked" : isPassed ? "passed" : ""}`}
            >
              <div className="trace-step-head">
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span className="step-title">Step {item.step}</span>
                  <span className="badge badge-neutral mono">
                    {item.action || "parse_error"}
                  </span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span
                    className={`badge ${
                      isFailed
                        ? "badge-blocked"
                        : isPassed
                        ? "badge-ready"
                        : "badge-neutral"
                    }`}
                  >
                    {item.check}
                  </span>
                  <button
                    type="button"
                    className="filter-chip"
                    onClick={() => toggleRaw(item.step)}
                  >
                    {showRaw ? "Hide JSON" : "Raw JSON"}
                  </button>
                </div>
              </div>

              <div className="obs-box">
                <strong style={{ color: "var(--accent)", fontSize: "0.76rem" }}>
                  TOOL OBSERVATION:{" "}
                </strong>
                {item.observation}
              </div>

              {showRaw && (
                <pre className="raw-json mono">{item.raw_reply}</pre>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
