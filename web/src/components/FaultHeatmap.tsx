import type { Progress } from "../api";

interface Props {
  progress: Progress;
}

/** Share of swings each fault was confidently flagged in, per session (one sequential hue). */
export default function FaultHeatmap({ progress }: Props) {
  const { faults, sessions } = progress;
  if (faults.length === 0) return <p className="muted small">No faults flagged in this view.</p>;
  const label = (s: Progress["sessions"][number]) =>
    `${s.location ?? "Session"} · ${new Date(s.started_at).toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;

  return (
    <div className="heatmap-wrap">
      <table className="heatmap">
        <thead>
          <tr>
            <th scope="col">Fault</th>
            {sessions.map((s) => <th key={s.id} scope="col">{label(s)}</th>)}
            <th scope="col">All</th>
          </tr>
        </thead>
        <tbody>
          {faults.map((f) => (
            <tr key={f.key}>
              <th scope="row">{f.name}</th>
              {sessions.map((s) => {
                const cell = f.by_session.find((c) => c.session_id === s.id);
                const rate = cell && cell.swings ? cell.with_fault / cell.swings : 0;
                return (
                  <td key={s.id}>
                    <span className={`heat-cell bin-${bin(rate)}`}
                      title={cell ? `${f.name}: ${cell.with_fault} of ${cell.swings} swings in ${label(s)}` : undefined}>
                      {cell ? `${cell.with_fault}/${cell.swings}` : "–"}
                    </span>
                  </td>
                );
              })}
              <td><span className={`heat-cell bin-${bin(f.overall)}`}>{Math.round(f.overall * 100)}%</span></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="heat-legend small muted" aria-hidden="true">
        <span>Fewer swings</span>
        {[1, 2, 3, 4, 5].map((b) => <span key={b} className={`heat-swatch bin-${b}`} />)}
        <span>more</span>
      </div>
    </div>
  );
}

/** 0 = never; 1-5 = up to 20 / 40 / 60 / 80 / 100% of swings. */
function bin(rate: number): number {
  if (rate <= 0) return 0;
  return Math.min(5, Math.ceil(rate * 5));
}
