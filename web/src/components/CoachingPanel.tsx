import type { Coaching, Fault, Observation } from "../api";
import { formatValue } from "../format";
import DrillCard from "./DrillCard";

interface Props {
  coaching: Coaching;
  faults: Fault[];
  selectedFault: string | undefined;
  selectedObservation: number | undefined;
  onSelectFault: (fault: Fault) => void;
  onSelectObservation: (observation: Observation, index: number) => void;
  onSelectPhase: (phase: string) => void;
  onAddDrill: (index: number, drillKey: string, faultKey: string | null) => Promise<void>;
}

const SEVERITY_LABELS: Record<Fault["severity"], string> = { mild: "Mild", moderate: "Moderate", severe: "Severe" };
const VERDICT_LABELS = { agree: "Agrees", disagree: "Disagrees", unsure: "Unsure" } as const;

export default function CoachingPanel(props: Props) {
  const { coaching, faults, selectedFault, selectedObservation, onSelectFault, onSelectObservation, onSelectPhase,
    onAddDrill } = props;
  const fromClaude = coaching.source !== "rules";
  const priority = faults.find((f) => f.key === coaching.priority_fault);
  // Claude reports talk about the rule findings in the verdicts section instead of listing them again.
  const others = fromClaude ? [] : faults.filter((f) => f.key !== coaching.priority_fault);

  return (
    <div className="coaching">
      <p className="headline">{coaching.headline}</p>

      {(priority || coaching.priority_name) && (
        <section className="priority">
          <h3>Fix first</h3>
          {priority ? (
            <FaultCard fault={priority} selected={selectedFault === priority.key} onSelect={onSelectFault} expanded />
          ) : (
            <div className="fault severity-moderate">
              <div className="fault-head"><strong>{coaching.priority_name}</strong></div>
              {coaching.priority_phase && (
                <button className="button ghost small show-me" onClick={() => onSelectPhase(coaching.priority_phase!)}>
                  Show me at {coaching.priority_phase}
                </button>
              )}
            </div>
          )}
          {coaching.root_cause && <p className="small why"><strong>Root cause: </strong>{coaching.root_cause}</p>}
          <p className="small why">{coaching.priority_reason}</p>
        </section>
      )}

      {coaching.observations.length > 0 && (
        <section>
          <h3>What Claude sees</h3>
          <ol className="observations">
            {coaching.observations.map((o, i) => (
              <li key={i} className={`observation sev-${o.severity}${selectedObservation === i ? " selected" : ""}`}>
                <div className="observation-head">
                  <span className="marker-number">{i + 1}</span>
                  <span className="pill phase">{o.phase}</span>
                  {o.confidence !== "high" && <span className="pill low-conf">{o.confidence} confidence</span>}
                </div>
                <p className="small">{o.finding}</p>
                {o.phase_frame !== null && (
                  <button className="button ghost small" onClick={() => onSelectObservation(o, i)}>
                    {selectedObservation === i ? "Showing on video ✓" : o.point ? "Show me (marked)" : "Show me"}
                  </button>
                )}
              </li>
            ))}
          </ol>
        </section>
      )}

      {coaching.drills.length > 0 && (
        <section>
          <h3>Drills</h3>
          <div className="drill-list">
            {coaching.drills.map((pick, i) => (
              <DrillCard key={pick.drill.key} drill={pick.reps ? { ...pick.drill, reps: pick.reps } : pick.drill}
                reason={pick.reason} custom={pick.custom} defaultOpen={i === 0}
                onAdd={() => onAddDrill(i, pick.drill.key, pick.fault_key)} />
            ))}
          </div>
        </section>
      )}

      {coaching.practice_plan.length > 0 && (
        <section>
          <h3>Next session</h3>
          <ol className="plan small">{coaching.practice_plan.map((step) => <li key={step}>{step}</li>)}</ol>
        </section>
      )}

      {coaching.rule_verdicts.length > 0 && (
        <section>
          <h3>Second opinion on the rule checks</h3>
          {coaching.rule_verdicts.map((v) => {
            const fault = faults.find((f) => f.key === v.fault_key);
            return (
              <div key={v.fault_key} className="verdict small">
                <span className={`pill verdict-${v.verdict}`}>{VERDICT_LABELS[v.verdict]}</span>{" "}
                {fault ? (
                  <button className="link-button" onClick={() => onSelectFault(fault)}>{v.fault_name}</button>
                ) : <strong>{v.fault_name}</strong>}
                <span className="muted">: {v.note}</span>
              </div>
            );
          })}
        </section>
      )}

      {others.length > 0 && (
        <section>
          <h3>{priority ? "Also flagged" : "Possible issues"}</h3>
          {others.map((f) => (
            <FaultCard key={f.key} fault={f} selected={selectedFault === f.key} onSelect={onSelectFault} />
          ))}
        </section>
      )}

      {coaching.strengths.length > 0 && (
        <section>
          <h3>Going well</h3>
          <ul className="strengths small">{coaching.strengths.map((s) => <li key={s}>{s}</li>)}</ul>
        </section>
      )}

      {coaching.film_next.length > 0 && (
        <section>
          <h3>Film next</h3>
          <ul className="strengths small">{coaching.film_next.map((s) => <li key={s}>{s}</li>)}</ul>
        </section>
      )}

      {coaching.caveats.length > 0 && (
        <section>
          <h3>Keep in mind</h3>
          <ul className="caveats small muted">{coaching.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
        </section>
      )}
    </div>
  );
}

function FaultCard({ fault, selected, onSelect, expanded = false }: {
  fault: Fault;
  selected: boolean;
  onSelect: (fault: Fault) => void;
  expanded?: boolean;
}) {
  return (
    <div className={`fault severity-${fault.severity}${selected ? " selected" : ""}${fault.confident ? "" : " unsure"}`}>
      <div className="fault-head">
        <strong>{fault.name}</strong>
        <span className={`pill sev-${fault.severity}`}>{SEVERITY_LABELS[fault.severity]}</span>
        {!fault.confident && <span className="pill low-conf">possible</span>}
        {fault.matches_outcome && <span className="pill outcome">matches your miss</span>}
      </div>
      <p className="small">{fault.summary}</p>
      <ul className="evidence small muted">
        {fault.evidence.map((e) => (
          <li key={e.metric_key}>
            {e.label}: <strong>{formatValue(e.value, e.unit)}</strong>{" "}
            (flagged {e.direction} {formatValue(e.onset, e.unit)})
          </li>
        ))}
      </ul>
      {!expanded && <p className="small muted">{fault.why_it_matters}</p>}
      <button className="button ghost small show-me" onClick={() => onSelect(fault)}>
        {selected ? "Showing on video ✓" : `Show me at ${fault.phase}`}
      </button>
    </div>
  );
}
