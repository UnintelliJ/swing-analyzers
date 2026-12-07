import { useState } from "react";
import type { Profile, ProfileInput } from "../api";

interface Props {
  initial?: Profile;
  submitLabel: string;
  onSubmit: (input: ProfileInput) => Promise<void>;
  onCancel?: () => void;
}

const numberOrNull = (value: string) => (value.trim() === "" ? null : Number(value));

export default function ProfileForm({ initial, submitLabel, onSubmit, onCancel }: Props) {
  const [name, setName] = useState(initial?.name ?? "");
  const [handedness, setHandedness] = useState(initial?.handedness ?? "right");
  const [height, setHeight] = useState(initial?.height_cm?.toString() ?? "");
  const [handicap, setHandicap] = useState(initial?.handicap?.toString() ?? "");
  const [miss, setMiss] = useState(initial?.typical_miss ?? "");
  const [goals, setGoals] = useState(initial?.goals ?? "");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await onSubmit({
        name,
        handedness,
        height_cm: numberOrNull(height),
        handicap: numberOrNull(handicap),
        typical_miss: miss.trim() || null,
        goals: goals.trim() || null,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form" onSubmit={submit}>
      <div className="form-row">
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} autoFocus />
        </label>
        <label>
          Swings
          <select value={handedness} onChange={(e) => setHandedness(e.target.value as Profile["handedness"])}>
            <option value="right">Right-handed</option>
            <option value="left">Left-handed</option>
          </select>
        </label>
      </div>
      <div className="form-row">
        <label>
          Height (cm)
          <input type="number" min={80} max={250} step="0.5" value={height} onChange={(e) => setHeight(e.target.value)}
            placeholder="Optional, improves distances" />
        </label>
        <label>
          Handicap
          <input type="number" min={-10} max={54} step="0.1" value={handicap} onChange={(e) => setHandicap(e.target.value)}
            placeholder="Optional" />
        </label>
      </div>
      <label>
        Typical miss
        <input value={miss} onChange={(e) => setMiss(e.target.value)} maxLength={200}
          placeholder="e.g. slice with driver, fat irons" />
      </label>
      <label>
        Goals
        <textarea value={goals} onChange={(e) => setGoals(e.target.value)} maxLength={2000} rows={2}
          placeholder="e.g. break 90, stop the slice" />
      </label>
      {error && <p className="error">{error}</p>}
      <div className="form-actions">
        {onCancel && <button type="button" className="button ghost" onClick={onCancel}>Cancel</button>}
        <button className="button primary" disabled={busy}>{busy ? "Saving…" : submitLabel}</button>
      </div>
    </form>
  );
}
