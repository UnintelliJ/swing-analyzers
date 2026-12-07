import { useState } from "react";
import { api, type BundleExport, type ClaudeStatus, type Report } from "../api";
import { formatDateTime } from "../format";
import ConfirmButton from "./ConfirmButton";

interface Props {
  swingId: number;
  reports: Report[];
  claude: ClaudeStatus | undefined;
  selected: number | null; // report id, or null for the rule-based report
  onSelect: (reportId: number | null) => void;
  onChanged: () => Promise<void>;
}

const SOURCE_LABELS = { claude_api: "Claude", claude_code: "Claude Code" } as const;

/** Choose which report to read, and ask Claude for a new one (in-app, or via Claude Code). */
export default function ReportPicker({ swingId, reports, claude, selected, onSelect, onChanged }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [handoff, setHandoff] = useState<BundleExport>();
  const [copied, setCopied] = useState(false);
  const current = reports.find((r) => r.id === selected);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(undefined);
    try {
      await action();
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="report-picker">
      <div className="report-chips" role="tablist" aria-label="Report">
        <button className={`chip${selected === null ? " active" : ""}`} onClick={() => onSelect(null)}>Rules</button>
        {reports.map((r) => (
          <button key={r.id} className={`chip${selected === r.id ? " active" : ""} status-${r.status}`}
            onClick={() => onSelect(r.id)} title={r.error ?? undefined}>
            {r.status === "running" && <span className="spinner" aria-hidden="true" />}
            {SOURCE_LABELS[r.source]} · {formatDateTime(r.created_at)}
            {r.status === "failed" && " ⚠"}
          </button>
        ))}
      </div>

      {current?.status === "running" && (
        <p className="small muted">Claude is looking at the key frames and your history. This usually takes under a minute.</p>
      )}
      {current?.status === "failed" && <p className="error small">{current.error}</p>}
      {current && current.status !== "running" && (
        <div className="report-meta small muted">
          {current.model && <span>{current.model}</span>}
          {current.cost_usd !== null && <span>cost ${current.cost_usd.toFixed(2)}</span>}
          <ConfirmButton label="Delete report" prompt="Delete this report?" className="link-button"
            onConfirm={() => run(async () => { await api.deleteReport(current.id); onSelect(null); })} />
        </div>
      )}

      <div className="deep-actions">
        <button className="button primary small" disabled={busy || !claude?.available}
          onClick={() => run(async () => { const r = await api.startDeepAnalysis(swingId); onSelect(r.id); })}
          title={claude?.available ? undefined : claude?.setup_hint}>
          Deep analysis with Claude
        </button>
        <span className="small muted">{claude?.available ? claude.estimate : "needs an API key"}</span>
        <button className="button ghost small" disabled={busy}
          onClick={() => run(async () => setHandoff(await api.exportForClaudeCode(swingId)))}>
          Analyze in Claude Code
        </button>
      </div>
      {claude && !claude.available && <p className="small muted">{claude.setup_hint}</p>}

      {handoff && (
        <div className="handoff small">
          <p>Ready. In Claude Code, in this project, run:</p>
          <div className="command">
            <code>{handoff.command}</code>
            <button className="button ghost small" onClick={async () => {
              await navigator.clipboard?.writeText(handoff.command).catch(() => undefined);
              setCopied(true);
            }}>{copied ? "Copied" : "Copy"}</button>
          </div>
          <p className="muted">Claude Code imports the result itself. If you edited the analysis by hand, import it here:</p>
          <button className="button ghost small" disabled={busy}
            onClick={() => run(async () => { const r = await api.importFromClaudeCode(swingId); onSelect(r.id); setHandoff(undefined); })}>
            Import analysis
          </button>
        </div>
      )}
      {error && <p className="error small">{error}</p>}
    </div>
  );
}
