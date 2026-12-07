import { useState } from "react";
import { api, type AssignedDrill, type Catalog } from "../api";
import { formatDate, formatValue } from "../format";
import ConfirmButton from "./ConfirmButton";
import DrillCard from "./DrillCard";

interface Props {
  profileId: number;
  drills: AssignedDrill[];
  catalog: Catalog;
  onChanged: () => Promise<void>;
}

const VERDICT = {
  better: { icon: "▲", text: "Working" },
  worse: { icon: "▼", text: "Getting worse" },
  steady: { icon: "■", text: "No change yet" },
} as const;

/** The golfer's drill list, with a before/after check of whether each one is moving its fault. */
export default function DrillTracker({ profileId, drills, catalog, onChanged }: Props) {
  const [adding, setAdding] = useState("");
  const [error, setError] = useState<string>();
  const active = drills.filter((d) => d.status === "active");
  const past = drills.filter((d) => d.status !== "active");
  const activeKeys = new Set(active.map((d) => d.drill.key));

  async function run(action: () => Promise<unknown>) {
    setError(undefined);
    try {
      await action();
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  function faultFor(drillKey: string): string | null {
    // The first fault that lists this drill, so the before/after check knows what to measure.
    return catalog.faults.find((f) => f.drills.includes(drillKey))?.key ?? null;
  }

  return (
    <section className="card drill-tracker">
      <div className="section-head">
        <h2>My drills</h2>
        <select value={adding} aria-label="Add a drill" onChange={(e) => {
          const key = e.target.value;
          setAdding("");
          if (key) void run(() => api.assignDrill(profileId, key, faultFor(key)));
        }}>
          <option value="">Add a drill…</option>
          {catalog.drills.filter((d) => !activeKeys.has(d.key)).map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
        </select>
      </div>
      {error && <p className="error small">{error}</p>}
      {active.length === 0 && (
        <p className="muted small">
          No drills yet. Add one here, or use "Add to my drills" on a drill in any swing's coaching.
        </p>
      )}
      <div className="assigned-list">
        {active.map((d) => (
          <div key={d.id} className="assigned">
            <DrillCard drill={d.drill} custom={d.custom}
              reason={d.fault_name ? `For ${d.fault_name.toLowerCase()} · started ${formatDate(d.assigned_at)}` : `Started ${formatDate(d.assigned_at)}`} />
            <Effects drill={d} />
            <div className="assigned-actions small">
              <span className="muted">
                Practised {d.practice_count} time{d.practice_count === 1 ? "" : "s"}
                {d.last_practiced && `, last ${formatDate(d.last_practiced)}`}
              </span>
              <button className="button ghost small" onClick={() => run(() => api.logPractice(d.id))}>Practised today</button>
              <button className="button ghost small" onClick={() => run(() => api.setDrillStatus(d.id, "done"))}>Done</button>
              <ConfirmButton label="Drop" confirmLabel="Drop" prompt="Drop this drill?"
                onConfirm={() => run(() => api.setDrillStatus(d.id, "dropped"))} />
            </div>
          </div>
        ))}
      </div>
      {past.length > 0 && (
        <details className="past-drills small">
          <summary>Finished and dropped ({past.length})</summary>
          <ul>
            {past.map((d) => (
              <li key={d.id}>
                <strong>{d.drill.name}</strong> <span className="muted">· {d.status} · practised {d.practice_count}×</span>{" "}
                <button className="link-button" onClick={() => run(() => api.setDrillStatus(d.id, "active"))}>Restart</button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function Effects({ drill }: { drill: AssignedDrill }) {
  if (drill.effects.length === 0) return null;
  return (
    <ul className="effects small">
      {drill.effects.map((e) => (
        <li key={e.metric_key}>
          <span className="effect-label">{e.label}</span>{" "}
          {e.before !== null ? formatValue(e.before, e.unit) : "–"} → {e.after !== null ? formatValue(e.after, e.unit) : "–"}
          {e.typical && <span className="muted"> (typical {formatValue(e.typical.low, e.unit)} to {formatValue(e.typical.high, e.unit)})</span>}{" "}
          {e.verdict ? (
            <span className={`change-badge ${e.verdict}`}><span aria-hidden="true">{VERDICT[e.verdict].icon}</span> {VERDICT[e.verdict].text}</span>
          ) : (
            <span className="muted">· film {Math.max(0, 3 - e.after_swings)} more swing{3 - e.after_swings === 1 ? "" : "s"} to tell</span>
          )}
        </li>
      ))}
    </ul>
  );
}
