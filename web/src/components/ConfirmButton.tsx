import { useEffect, useState } from "react";

interface Props {
  label: string;
  prompt: string;
  confirmLabel?: string;
  className?: string;
  disabled?: boolean;
  onConfirm: () => Promise<unknown>;
}

/**
 * A destructive button that asks for confirmation inline.
 *
 * window.confirm() can't be used: embedded browsers (like the app's own
 * browser pane) return false without showing anything, which made every
 * Delete silently do nothing.
 */
export default function ConfirmButton({ label, prompt, confirmLabel = "Delete", className = "button ghost small",
  disabled, onConfirm }: Props) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  // Back out on its own if left unanswered.
  useEffect(() => {
    if (!asking || busy) return;
    const timer = setTimeout(() => setAsking(false), 6000);
    return () => clearTimeout(timer);
  }, [asking, busy]);

  if (!asking) {
    return (
      <span className="confirm">
        <button className={className} disabled={disabled} onClick={() => { setError(undefined); setAsking(true); }}>
          {label}
        </button>
        {error && <span className="error small">{error}</span>}
      </span>
    );
  }

  async function confirm() {
    setBusy(true);
    try {
      await onConfirm();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      setAsking(false);
    }
  }

  return (
    <span className="confirm asking" role="group" aria-label={prompt}>
      <span className="small">{prompt}</span>
      <button className="button danger small" disabled={busy} onClick={confirm} autoFocus>
        {busy ? "Deleting…" : confirmLabel}
      </button>
      <button className="button ghost small" disabled={busy} onClick={() => setAsking(false)}>Cancel</button>
    </span>
  );
}
