import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { Progress, Trend } from "../api";
import { formatValue, OUTCOME_LABELS } from "../format";

interface Props {
  trend: Trend;
  sessions: Progress["sessions"];
}

const HEIGHT = 176;
const M = { top: 10, right: 12, bottom: 28, left: 46 };
const LOW_CONFIDENCE = 0.45;

/** One metric across every swing: dots per swing, a median line per session, the typical band. */
export default function TrendChart({ trend, sessions }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const navigate = useNavigate();

  const points = trend.points;
  const n = points.length;
  const plotW = Math.max(10, width - M.left - M.right);
  const plotH = HEIGHT - M.top - M.bottom;
  const step = plotW / Math.max(n, 1);
  const x = (i: number) => M.left + (i + 0.5) * step;

  const values = points.map((p) => p.value);
  let lo = Math.min(...values, trend.typical?.low ?? Infinity);
  let hi = Math.max(...values, trend.typical?.high ?? -Infinity);
  const pad = (hi - lo || 1) * 0.08;
  lo -= pad;
  hi += pad;
  const y = (v: number) => M.top + plotH - ((v - lo) / (hi - lo)) * plotH;
  const ticks = niceTicks(lo, hi, 4);

  // Contiguous index ranges per session (points are chronological).
  const spans = sessions
    .map((s) => {
      const idx = points.flatMap((p, i) => (p.session_id === s.id ? [i] : []));
      return idx.length ? { session: s, first: idx[0], last: idx[idx.length - 1] } : null;
    })
    .filter((s): s is NonNullable<typeof s> => s !== null);

  const sessionLabel = (id: number) => {
    const s = sessions.find((x) => x.id === id);
    if (!s) return "";
    const date = new Date(s.started_at).toLocaleDateString(undefined, { month: "short", day: "numeric" });
    return s.location ? `${s.location} · ${date}` : date;
  };

  function pick(clientX: number) {
    const rect = box.current!.getBoundingClientRect();
    const i = Math.round((clientX - rect.left - M.left) / step - 0.5);
    setHover(Math.max(0, Math.min(n - 1, i)));
  }

  const hovered = hover !== null ? points[hover] : null;

  return (
    <article className="card trend">
      <header className="trend-head">
        <div>
          <h3>{trend.label}</h3>
          <p className="small muted">{trend.sign_note || trend.description}</p>
        </div>
        <ChangeBadge trend={trend} />
      </header>
      <div className="trend-plot" ref={box}>
        {width > 0 && (
          <svg width={width} height={HEIGHT} role="img" tabIndex={0}
            aria-label={`${trend.label} across ${n} swings. Use the arrow keys to read each swing.`}
            onPointerMove={(e) => pick(e.clientX)} onPointerLeave={() => setHover(null)}
            onClick={() => hovered && navigate(`/swings/${hovered.swing_id}`)}
            onKeyDown={(e) => {
              if (e.key === "ArrowRight") setHover((h) => Math.min(n - 1, (h ?? -1) + 1));
              else if (e.key === "ArrowLeft") setHover((h) => Math.max(0, (h ?? n) - 1));
              else if (e.key === "Enter" && hovered) navigate(`/swings/${hovered.swing_id}`);
              else if (e.key === "Escape") setHover(null);
            }}
            onBlur={() => setHover(null)}>
            {trend.typical && (
              <g>
                <rect className="band" x={M.left} width={plotW}
                  y={y(Math.min(hi, trend.typical.high))}
                  height={Math.max(0, y(Math.max(lo, trend.typical.low)) - y(Math.min(hi, trend.typical.high)))} />
                <text className="band-label" x={M.left + plotW - 4} y={y(Math.min(hi, trend.typical.high)) + 12}
                  textAnchor="end">typical</text>
              </g>
            )}
            {ticks.map((t) => (
              <g key={t}>
                <line className="grid" x1={M.left} x2={M.left + plotW} y1={y(t)} y2={y(t)} />
                <text className="tick" x={M.left - 6} y={y(t) + 4} textAnchor="end">{tickLabel(t, trend.unit)}</text>
              </g>
            ))}
            <line className="axis" x1={M.left} x2={M.left + plotW} y1={M.top + plotH} y2={M.top + plotH} />
            {spans.map((s, i) => (
              <g key={s.session.id}>
                {i > 0 && <line className="axis" x1={x(s.first) - step / 2} x2={x(s.first) - step / 2}
                  y1={M.top} y2={M.top + plotH} />}
                <text className="tick" x={(x(s.first) + x(s.last)) / 2} y={HEIGHT - 8} textAnchor="middle">
                  {truncate(sessionLabel(s.session.id), Math.max(4, Math.floor((x(s.last) - x(s.first) + step) / 6.5)))}
                </text>
              </g>
            ))}
            {trend.sessions.map((m) => {
              const s = spans.find((sp) => sp.session.id === m.session_id);
              return s ? <line key={m.session_id} className="median" x1={x(s.first) - step * 0.35}
                x2={x(s.last) + step * 0.35} y1={y(m.median)} y2={y(m.median)} /> : null;
            })}
            {hover !== null && <line className="crosshair" x1={x(hover)} x2={x(hover)} y1={M.top} y2={M.top + plotH} />}
            {points.map((p, i) => (
              <circle key={p.swing_id} cx={x(i)} cy={y(p.value)} r={hover === i ? 6 : 4}
                className={`dot${p.confidence < LOW_CONFIDENCE ? " unsure" : ""}`} />
            ))}
          </svg>
        )}
        {hovered && (
          <div className="chart-tooltip" style={{ left: Math.min(Math.max(x(hover!), 70), width - 70), top: 4 }}>
            <strong>{formatValue(hovered.value, trend.unit)}</strong>
            <span>{sessionLabel(hovered.session_id)}</span>
            <span>{[hovered.club, hovered.outcome && OUTCOME_LABELS[hovered.outcome]].filter(Boolean).join(" · ")}</span>
            {hovered.confidence < LOW_CONFIDENCE && <span>low confidence</span>}
            <span className="hint">click to open</span>
          </div>
        )}
      </div>
      <button className="link-button small" onClick={() => setTable(!table)}>{table ? "Hide table" : "Table"}</button>
      {table && (
        <table className="mini-table small">
          <thead><tr><th>Session</th><th>Median</th><th>Swings</th></tr></thead>
          <tbody>
            {trend.sessions.map((m) => (
              <tr key={m.session_id}>
                <td>{sessionLabel(m.session_id)}</td>
                <td>{formatValue(m.median, trend.unit)}</td>
                <td>{m.swings}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </article>
  );
}

const VERDICT_TEXT = { better: "Better", worse: "Worse", steady: "Steady" } as const;
const VERDICT_ICON = { better: "▲", worse: "▼", steady: "■" } as const;

export function ChangeBadge({ trend }: { trend: Trend }) {
  const c = trend.change;
  if (!c) return <span className="change-badge none small">one session</span>;
  return (
    <span className={`change-badge ${c.verdict} small`}
      title={`Latest session median ${formatValue(c.recent, trend.unit)} vs ${formatValue(c.baseline, trend.unit)} before`}>
      <span aria-hidden="true">{VERDICT_ICON[c.verdict]}</span> {VERDICT_TEXT[c.verdict]}
    </span>
  );
}

function useWidth(ref: React.RefObject<HTMLDivElement | null>): number {
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}

function niceTicks(lo: number, hi: number, count: number): number[] {
  const raw = (hi - lo) / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= raw) ?? raw;
  const ticks = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) ticks.push(Number(t.toFixed(6)));
  return ticks;
}

function tickLabel(value: number, unit: Trend["unit"]): string {
  const digits = unit === "ratio" ? 1 : Math.abs(value) < 10 && value % 1 !== 0 ? 1 : 0;
  return value.toFixed(digits);
}

function truncate(text: string, max: number): string {
  return text.length <= max ? text : `${text.slice(0, Math.max(1, max - 1))}…`;
}
