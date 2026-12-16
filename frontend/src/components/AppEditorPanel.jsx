import React, { useEffect, useState } from "react";

function toNullableStr(val) {
  const trimmed = (val ?? "").trim();
  return trimmed === "" ? null : trimmed;
}

function toNullableNum(val) {
  if (val === "" || val === null || val === undefined) return null;
  const num = Number(val);
  return Number.isNaN(num) ? null : num;
}

function toTriBool(val) {
  if (val === "true") return true;
  if (val === "false") return false;
  return null;
}

function triBoolStr(val) {
  if (val === true) return "true";
  if (val === false) return "false";
  return "";
}

export default function AppEditorPanel({
  initialAppId,
  initialSpec,
  isNewCustom = false,
  isSubmitting = false,
  onSubmit,
  onCancel,
}) {
  const [appId, setAppId] = useState(initialAppId || "CUSTOM-01");
  const [name, setName] = useState("");
  const [owner, setOwner] = useState("");
  const [runtime, setRuntime] = useState("");
  const [framework, setFramework] = useState("");
  const [depsNull, setDepsNull] = useState(false);
  const [depsText, setDepsText] = useState("");
  const [dbType, setDbType] = useState("");
  const [dbVersion, setDbVersion] = useState("");
  const [dbManaged, setDbManaged] = useState("");
  const [secNull, setSecNull] = useState(false);
  const [tlsVersion, setTlsVersion] = useState("");
  const [authStandard, setAuthStandard] = useState("");
  const [hardcodedSecrets, setHardcodedSecrets] = useState("false");
  const [dataClassification, setDataClassification] = useState("Internal");
  const [vcpu, setVcpu] = useState("");
  const [memoryGb, setMemoryGb] = useState("");
  const [instances, setInstances] = useState("");
  const [dbStorageGb, setDbStorageGb] = useState("");
  const [environment, setEnvironment] = useState("production");

  useEffect(() => {
    const spec = initialSpec || {};
    setAppId(initialAppId || "CUSTOM-01");
    setName(spec.name || "");
    setOwner(spec.owner || "");
    setRuntime(spec.runtime || "");
    setFramework(spec.framework || "");
    setDepsNull(spec.dependencies === null);
    setDepsText(Array.isArray(spec.dependencies) ? spec.dependencies.join(", ") : "");
    const db = spec.database || {};
    setDbType(db.type || "");
    setDbVersion(db.version || "");
    setDbManaged(triBoolStr(db.managed_cloud_supported));

    const sec = spec.security;
    setSecNull(sec === null);
    setTlsVersion(sec?.tls_version || "");
    setAuthStandard(sec?.auth_standard || "");
    setHardcodedSecrets(triBoolStr(sec?.hardcoded_secrets));
    setDataClassification(sec?.data_classification || "Internal");

    const infra = spec.infrastructure || {};
    setVcpu(infra.vcpu ?? "");
    setMemoryGb(infra.memory_gb ?? "");
    setInstances(infra.instances ?? "");
    setDbStorageGb(infra.db_storage_gb ?? "");
    setEnvironment(infra.environment || "production");
  }, [initialAppId, initialSpec]);

  const handleSubmit = (e) => {
    e.preventDefault();
    const dependencies = depsNull
      ? null
      : depsText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);

    const security = secNull
      ? null
      : {
          auth_standard: toNullableStr(authStandard),
          data_classification: toNullableStr(dataClassification),
          tls_version: toNullableStr(tlsVersion),
          hardcoded_secrets: toTriBool(hardcodedSecrets),
        };

    const hasAnyInfra =
      vcpu !== "" || memoryGb !== "" || instances !== "" || dbStorageGb !== "";
    const infrastructure = hasAnyInfra
      ? {
          vcpu: toNullableNum(vcpu),
          memory_gb: toNullableNum(memoryGb),
          instances: toNullableNum(instances),
          db_storage_gb: toNullableNum(dbStorageGb),
          environment,
        }
      : null;

    const spec = {
      name: name.trim() || "Custom Workload",
      owner: owner.trim() || "Engineering",
      runtime: toNullableStr(runtime),
      framework: toNullableStr(framework),
      dependencies,
      database: {
        type: toNullableStr(dbType),
        version: toNullableStr(dbVersion),
        managed_cloud_supported: toTriBool(dbManaged),
      },
      security,
      infrastructure,
    };

    onSubmit(appId.trim() || "CUSTOM-01", spec);
  };

  return (
    <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="form-grid">
        {isNewCustom && (
          <div className="field">
            <label>App ID</label>
            <input value={appId} onChange={(e) => setAppId(e.target.value)} required />
          </div>
        )}
        <div className="field">
          <label>Workload Name</label>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g., Payment Webhook API" />
        </div>
        <div className="field">
          <label>Owner</label>
          <input value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="e.g., Platform Team" />
        </div>
        <div className="field">
          <label>Runtime (leave blank for null)</label>
          <input value={runtime} onChange={(e) => setRuntime(e.target.value)} placeholder="Node.js 20.x, Python 3.11, Go 1.22, Java 21" />
        </div>
        <div className="field">
          <label>Framework (leave blank for null)</label>
          <input value={framework} onChange={(e) => setFramework(e.target.value)} placeholder="FastAPI, Next.js 14, Spring Boot 3.2" />
        </div>
      </div>

      <div className="field">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <label>Dependencies (comma-separated; empty = [])</label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
            <input type="checkbox" checked={depsNull} onChange={(e) => setDepsNull(e.target.checked)} />
            Manifest missing (null)
          </label>
        </div>
        <input
          disabled={depsNull}
          value={depsText}
          onChange={(e) => setDepsText(e.target.value)}
          placeholder="fastapi@0.110.0, pydantic@2.7.0"
        />
      </div>

      <div className="form-grid">
        <div className="field">
          <label>Database Type</label>
          <input value={dbType} onChange={(e) => setDbType(e.target.value)} placeholder="PostgreSQL, MySQL, Oracle Database, Unknown" />
        </div>
        <div className="field">
          <label>Database Version</label>
          <input value={dbVersion} onChange={(e) => setDbVersion(e.target.value)} placeholder="15.4" />
        </div>
        <div className="field">
          <label>Managed Cloud Supported</label>
          <select value={dbManaged} onChange={(e) => setDbManaged(e.target.value)}>
            <option value="">null (Unknown)</option>
            <option value="true">true</option>
            <option value="false">false</option>
          </select>
        </div>
        <div className="field">
          <label>Environment</label>
          <select value={environment} onChange={(e) => setEnvironment(e.target.value)}>
            <option value="production">production (1.25x HA)</option>
            <option value="staging">staging (1.0x)</option>
            <option value="development">development (0.75x)</option>
          </select>
        </div>
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span style={{ fontSize: "0.82rem", fontWeight: 600 }}>Security Posture</span>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.78rem", color: "var(--muted)", cursor: "pointer" }}>
          <input type="checkbox" checked={secNull} onChange={(e) => setSecNull(e.target.checked)} />
          Security profile undocumented (null)
        </label>
      </div>

      {!secNull && (
        <div className="form-grid">
          <div className="field">
            <label>TLS Version</label>
            <input value={tlsVersion} onChange={(e) => setTlsVersion(e.target.value)} placeholder="1.3, 1.2, 1.1, 1.0" />
          </div>
          <div className="field">
            <label>Auth Standard</label>
            <input value={authStandard} onChange={(e) => setAuthStandard(e.target.value)} placeholder="OIDC / OAuth2, mTLS, Basic Auth" />
          </div>
          <div className="field">
            <label>Hardcoded Secrets</label>
            <select value={hardcodedSecrets} onChange={(e) => setHardcodedSecrets(e.target.value)}>
              <option value="">null (Unknown)</option>
              <option value="false">false (Clean)</option>
              <option value="true">true (Detected)</option>
            </select>
          </div>
          <div className="field">
            <label>Data Classification</label>
            <input value={dataClassification} onChange={(e) => setDataClassification(e.target.value)} />
          </div>
        </div>
      )}

      <span style={{ fontSize: "0.82rem", fontWeight: 600 }}>Infrastructure Sizing (for Cost Estimator)</span>
      <div className="form-grid">
        <div className="field">
          <label>vCPU per Instance</label>
          <input type="number" min="1" value={vcpu} onChange={(e) => setVcpu(e.target.value)} placeholder="2" />
        </div>
        <div className="field">
          <label>Memory (GB) per Instance</label>
          <input type="number" min="1" value={memoryGb} onChange={(e) => setMemoryGb(e.target.value)} placeholder="8" />
        </div>
        <div className="field">
          <label>Instance Count</label>
          <input type="number" min="1" value={instances} onChange={(e) => setInstances(e.target.value)} placeholder="2" />
        </div>
        <div className="field">
          <label>DB Storage (GB)</label>
          <input type="number" min="1" value={dbStorageGb} onChange={(e) => setDbStorageGb(e.target.value)} placeholder="100" />
        </div>
      </div>

      <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 6 }}>
        {onCancel && (
          <button type="button" className="btn" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
          {isSubmitting ? "Running Audit..." : isNewCustom ? "Audit Custom Workload" : "Re-Audit In Memory"}
        </button>
      </div>
    </form>
  );
}
