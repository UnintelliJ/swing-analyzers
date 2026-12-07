import { useRef } from "react";
import type { Phase } from "../api";

interface Props {
  phases: Phase[];
  start: number;
  end: number; // exclusive
  frame: number;
  highlight: string[];
  onSeek: (frame: number) => void;
}

/** Scrubbable bar for one swing with a marker per phase. */
export default function PhaseTimeline({ phases, start, end, frame, highlight, onSeek }: Props) {
  const track = useRef<HTMLDivElement>(null);
  const span = Math.max(1, end - 1 - start);
  const fraction = (f: number) => (f - start) / span;
  const percent = (f: number) => `${fraction(f) * 100}%`;
  const rows = stackRows(phases.map((p) => fraction(p.frame)));
  const rowCount = Math.max(1, ...rows.map((r) => r + 1));

  function frameAtPointer(clientX: number): number {
    const rect = track.current!.getBoundingClientRect();
    const fraction = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    return Math.round(start + fraction * span);
  }

  return (
    <div className="timeline" style={{ paddingBottom: `${0.4 + rowCount * 1.5}rem` }}>
      <div
        ref={track}
        className="timeline-track"
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          onSeek(frameAtPointer(e.clientX));
        }}
        onPointerMove={(e) => {
          if (e.buttons === 1) onSeek(frameAtPointer(e.clientX));
        }}
      >
        <div className="timeline-fill" style={{ width: percent(frame) }} />
        <div className="timeline-cursor" style={{ left: percent(frame) }} />
      </div>
      <div className="timeline-markers">
        {phases.map((p, i) => (
          <button
            key={p.key}
            className={`phase-marker${highlight.includes(p.key) ? " highlighted" : ""}${p.frame <= frame ? " passed" : ""}`}
            style={{ left: percent(p.frame), top: `${rows[i] * 1.5}rem`, ["--row" as string]: rows[i] }}
            onClick={() => onSeek(p.frame)}
            title={`${p.key} · ${p.label}: ${p.description}`}
          >
            {p.key}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Row per marker so labels closer than MIN_GAP (fraction of the bar) don't overlap. */
const MIN_GAP = 0.07;

function stackRows(positions: number[]): number[] {
  const lastInRow: number[] = [];
  return positions.map((x) => {
    let row = 0;
    while (lastInRow[row] !== undefined && x - lastInRow[row] < MIN_GAP) row++;
    lastInRow[row] = x;
    return row;
  });
}
