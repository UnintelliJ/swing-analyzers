import type { Metric } from "../api";
import { confidenceLabel, formatRange, formatValue, GROUP_LABELS } from "../format";

interface Props {
  metrics: Metric[];
  selected: string | undefined;
  onSelect: (metric: Metric) => void;
}

const STATUS_TEXT: Record<Metric["status"], string> = {
  within: "Typical",
  below: "Below typical",
  above: "Above typical",
  no_range: "",
};

export default function MetricsPanel({ metrics, selected, onSelect }: Props) {
  const groups = metrics.reduce<Map<Metric["group"], Metric[]>>((map, m) => {
    map.set(m.group, [...(map.get(m.group) ?? []), m]);
    return map;
  }, new Map());

  if (metrics.length === 0) return <p className="muted">No measurements for this swing.</p>;

  return (
    <div className="metrics">
      {[...groups].map(([group, items]) => (
        <section key={group} className="metric-group">
          <h3>{GROUP_LABELS[group]}</h3>
          {items.map((m) => {
            const confidence = confidenceLabel(m.confidence);
            const open = m.key === selected;
            return (
              <div key={m.key} className={`metric ${m.status} conf-${confidence}${open ? " open" : ""}`}>
                <button className="metric-head" onClick={() => onSelect(m)} aria-expanded={open}>
                  <span className="metric-label">{m.label}</span>
                  <span className="metric-value">{formatValue(m.value, m.unit)}</span>
                </button>
                {m.typical && <RangeBar metric={m} />}
                <div className="metric-meta small">
                  {STATUS_TEXT[m.status] && <span className={`pill ${m.status}`}>{STATUS_TEXT[m.status]}</span>}
                  {confidence !== "high" && <span className="pill low-conf">{confidence} confidence</span>}
                  <span className="muted">{m.phases.join(" → ")}</span>
                </div>
                {open && (
                  <div className="metric-detail small">
                    <p>{m.description}</p>
                    {m.sign_note && <p className="muted">{m.sign_note}</p>}
                    {m.typical && (
                      <p className="muted">
                        Typical: {formatRange(m.typical.low, m.typical.high, m.unit)} (rule of thumb, not a validated norm)
                      </p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </section>
      ))}
    </div>
  );
}

function RangeBar({ metric: m }: { metric: Metric }) {
  const { low, high } = m.typical!;
  const pad = Math.max((high - low) * 0.6, 1e-6);
  const min = Math.min(low - pad, m.value - pad * 0.2);
  const max = Math.max(high + pad, m.value + pad * 0.2);
  const at = (v: number) => `${((v - min) / (max - min)) * 100}%`;
  return (
    <div className="range-bar" aria-hidden="true">
      <div className="range-typical" style={{ left: at(low), width: `calc(${at(high)} - ${at(low)})` }} />
      <div className="range-marker" style={{ left: at(m.value) }} />
    </div>
  );
}
