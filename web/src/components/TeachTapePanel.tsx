import { useState } from "react";
import { api, type Tape } from "../api";

interface Props {
  swingId: number;
  reportId: number | null; // which analysis the tape explains (null = rule-based)
  reportLabel: string;
}

/** Render a teach tape for this swing and get it to a phone. */
export default function TeachTapePanel({ swingId, reportId, reportLabel }: Props) {
  const [tape, setTape] = useState<Tape>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [revealed, setRevealed] = useState(false);

  async function render() {
    setBusy(true);
    setError(undefined);
    setRevealed(false);
    try {
      setTape(await api.renderTape(swingId, reportId));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card tape">
      <h2>Teach tape</h2>
      <p className="muted small">
        A short video to send to a phone: the swing at full speed and in slow motion, a freeze-frame on what to fix,
        then the drills. Uses the <strong>{reportLabel}</strong> report.
      </p>
      <button className="button primary small" disabled={busy} onClick={render}>
        {busy ? "Rendering…" : tape ? "Render again" : "Make teach tape"}
      </button>
      {error && <p className="error small">{error}</p>}
      {tape && !busy && (
        <div className="tape-result">
          <video src={tape.url} controls playsInline preload="metadata" />
          <p className="small muted">
            {tape.filename} · {Math.round(tape.duration_s)} s · {(tape.size_bytes / 1024 / 1024).toFixed(1)} MB
          </p>
          <div className="tape-actions">
            <button className="button ghost small" onClick={async () => {
              try { await api.revealTape(tape.filename); setRevealed(true); }
              catch (e) { setError(e instanceof Error ? e.message : String(e)); }
            }}>Show in Finder</button>
            <a className="button ghost small" href={tape.url} download={tape.filename}>Download</a>
          </div>
          {revealed && (
            <p className="small muted">
              It's selected in Finder. Right-click → Share → AirDrop to send it to your phone, or drag it into Messages.
            </p>
          )}
        </div>
      )}
    </section>
  );
}
