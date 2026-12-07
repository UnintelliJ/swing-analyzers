import { useEffect, useState } from "react";
import { api, type BundleExport, type ClaudeStatus, type ProgressReview } from "../api";
import { formatDateTime } from "../format";
import ConfirmButton from "./ConfirmButton";

interface Props {
  profileId: number;
  reviews: ProgressReview[];
  claude: ClaudeStatus | undefined;
  onChanged: () => Promise<void>;
}

const DIRECTION = { better: "▲ Better", worse: "▼ Worse", steady: "■ Steady", new: "● New" } as const;
const ACTION = { keep: "Keep", start: "Start", stop: "Stop" } as const;

/** Claude's review of the golfer's progress across sessions. */
export default function ProgressReviewPanel({ profileId, reviews, claude, onChanged }: Props) {
  const [selected, setSelected] = useState<number | null>(reviews[0]?.id ?? null);
  const [handoff, setHandoff] = useState<BundleExport>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const current = reviews.find((r) => r.id === selected) ?? reviews[0];

  useEffect(() => { if (selected === null && reviews[0]) setSelected(reviews[0].id); }, [reviews, selected]);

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

  const r = current?.review;
  return (
    <section className="card review-panel">
      <div className="section-head">
        <h2>Coach's review</h2>
        {reviews.length > 1 && (
          <select value={current?.id} onChange={(e) => setSelected(Number(e.target.value))} aria-label="Review">
            {reviews.map((x) => (
              <option key={x.id} value={x.id}>
                {x.source === "claude_code" ? "Claude Code" : "Claude"} · {formatDateTime(x.created_at)}
              </option>
            ))}
          </select>
        )}
      </div>

      {!current && <p className="muted small">Claude reads every session and your drill list, then tells you what's working and what to focus on next.</p>}
      {current?.status === "running" && <p className="muted small"><span className="spinner" aria-hidden="true" />Claude is reviewing your sessions…</p>}
      {current?.status === "failed" && <p className="error small">{current.error}</p>}

      {r && (
        <div className="review">
          <p className="headline">{r.headline}</p>
          <div className="focus">
            <span className="label">Focus for the next two weeks</span>
            <strong>{r.focus_next.name}</strong>
            <p className="small">{r.focus_next.why}</p>
          </div>
          {r.trends.length > 0 && (
            <ul className="review-trends small">
              {r.trends.map((t, i) => (
                <li key={i}>
                  <span className={`change-badge ${t.direction === "new" ? "steady" : t.direction}`}>{DIRECTION[t.direction]}</span>{" "}
                  <strong>{t.subject}</strong> <span className="muted">{t.note}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="review-columns small">
            {r.working.length > 0 && <div><h3>Working</h3><ul>{r.working.map((w) => <li key={w}>{w}</li>)}</ul></div>}
            {r.not_working.length > 0 && <div><h3>Not working yet</h3><ul>{r.not_working.map((w) => <li key={w}>{w}</li>)}</ul></div>}
          </div>
          {r.drills.length > 0 && (
            <>
              <h3>Drills</h3>
              <ul className="small drill-decisions">
                {r.drills.map((d) => (
                  <li key={d.drill_key}>
                    <span className={`pill decision-${d.action}`}>{ACTION[d.action]}</span>{" "}
                    <strong>{current!.drill_names[d.drill_key] ?? d.drill_key}</strong> <span className="muted">{d.reason}</span>
                    {d.action === "start" && (
                      <button className="link-button" onClick={() => run(() => api.assignDrill(profileId, d.drill_key, r.focus_next.fault_key || null))}>
                        {" "}Add to my drills
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
          <h3>Next two weeks</h3>
          <ol className="plan small">{r.plan.map((p) => <li key={p}>{p}</li>)}</ol>
          {r.film_next.length > 0 && <p className="small"><strong>Film next: </strong>{r.film_next.join(" ")}</p>}
          {r.caveats.length > 0 && <ul className="caveats small muted">{r.caveats.map((c) => <li key={c}>{c}</li>)}</ul>}
          <div className="report-meta small muted">
            {current!.model && <span>{current!.model}</span>}
            {current!.cost_usd !== null && <span>cost ${current!.cost_usd.toFixed(2)}</span>}
            <ConfirmButton label="Delete review" prompt="Delete this review?" className="link-button"
              onConfirm={() => run(async () => { await api.deleteReview(current!.id); setSelected(null); })} />
          </div>
        </div>
      )}

      <div className="deep-actions">
        <button className="button primary small" disabled={busy || !claude?.available}
          title={claude?.available ? undefined : claude?.setup_hint}
          onClick={() => run(async () => { const x = await api.startReview(profileId); setSelected(x.id); })}>
          Review my progress with Claude
        </button>
        <span className="small muted">{claude?.available ? "a few cents" : "needs an API key"}</span>
        <button className="button ghost small" disabled={busy} onClick={() => run(async () => setHandoff(await api.exportReview(profileId)))}>
          Review in Claude Code
        </button>
      </div>
      {handoff && (
        <div className="handoff small">
          <p>Ready. In Claude Code, in this project, run <code>{handoff.command}</code>. It imports the review itself.</p>
          <button className="button ghost small" disabled={busy}
            onClick={() => run(async () => { const x = await api.importReview(profileId); setSelected(x.id); setHandoff(undefined); })}>
            Import review
          </button>
        </div>
      )}
      {error && <p className="error small">{error}</p>}
    </section>
  );
}
