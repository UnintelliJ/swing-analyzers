import { useState } from "react";
import type { Drill } from "../api";

const SETTING_LABELS: Record<Drill["setting"], string> = {
  range: "At the range",
  home: "At home",
  anywhere: "Anywhere",
};

interface Props {
  drill: Drill;
  reason?: string;
  faultNames?: string[];
  defaultOpen?: boolean;
  custom?: boolean; // written by Claude for this swing, not from the library
  onAdd?: () => Promise<void>; // shows "Add to my drills"
}

export default function DrillCard({ drill, reason, faultNames, defaultOpen = false, custom = false, onAdd }: Props) {
  const [open, setOpen] = useState(defaultOpen);
  const [added, setAdded] = useState<"idle" | "adding" | "added" | string>("idle");
  return (
    <article className={`drill${open ? " open" : ""}`} id={`drill-${drill.key}`}>
      <button className="drill-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span>
          <strong>{drill.name}</strong>
          <span className="pill setting">{custom ? "Custom" : SETTING_LABELS[drill.setting]}</span>
        </span>
        <span className="chevron" aria-hidden="true">{open ? "−" : "+"}</span>
      </button>
      <p className="small drill-summary">{drill.summary}</p>
      {reason && <p className="small muted">{reason}</p>}
      {onAdd && (
        <p className="small add-drill">
          {added === "added" ? <span className="muted">✓ On your drill list</span> : (
            <button className="link-button" disabled={added === "adding"} onClick={async () => {
              setAdded("adding");
              try { await onAdd(); setAdded("added"); } catch (e) { setAdded(e instanceof Error ? e.message : String(e)); }
            }}>Add to my drills</button>
          )}
          {added !== "idle" && added !== "adding" && added !== "added" && <span className="error"> {added}</span>}
        </p>
      )}
      {open && (
        <div className="drill-body small">
          <ol>{drill.steps.map((step, i) => <li key={i}>{step}</li>)}</ol>
          <dl>
            <dt>Feel</dt><dd>{drill.feel}</dd>
            <dt>It's working when</dt><dd>{drill.success}</dd>
            <dt>Reps</dt><dd>{drill.reps}</dd>
            {drill.equipment.length > 0 && <><dt>You need</dt><dd>{drill.equipment.join(", ")}</dd></>}
            {faultNames && faultNames.length > 0 && <><dt>Helps with</dt><dd>{faultNames.join(", ")}</dd></>}
          </dl>
        </div>
      )}
    </article>
  );
}
