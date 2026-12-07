import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type CameraView, type Recording } from "../api";
import ConfirmButton from "../components/ConfirmButton";
import { formatDate, OUTCOME_LABELS, VIEW_LABELS } from "../format";
import { useResource } from "../useResource";

const CLUBS = ["Driver", "3 wood", "5 wood", "Hybrid", "4 iron", "5 iron", "6 iron", "7 iron", "8 iron", "9 iron",
  "Pitching wedge", "Gap wedge", "Sand wedge", "Lob wedge"];

export default function SessionPage() {
  const sessionId = Number(useParams().sessionId);
  const detail = useResource(() => api.session(sessionId), [sessionId]);
  const navigate = useNavigate();

  // Poll while anything is still being analyzed.
  const busy = detail.data?.recordings.some((r) => r.status === "pending" || r.status === "processing");
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => void detail.reload(), 1200);
    return () => clearInterval(timer);
  }, [busy, detail]);

  if (detail.error) return <p className="error">{detail.error}</p>;
  const d = detail.data;
  if (!d) return <p className="muted">Loading…</p>;


  return (
    <>
      <nav className="crumbs">
        <Link to="/">Golfers</Link> / <Link to={`/profiles/${d.profile.id}`}>{d.profile.name}</Link> / Session
      </nav>
      <div className="page-head">
        <div>
          <h1>{formatDate(d.session.started_at)}</h1>
          {d.session.location && <p className="muted">{d.session.location}</p>}
        </div>
        <ConfirmButton label="Delete session" prompt="Delete this session and its videos?"
          onConfirm={async () => { await api.deleteSession(sessionId); navigate(`/profiles/${d.profile.id}`); }} />
      </div>

      <UploadPanel sessionId={sessionId} onUploaded={detail.reload} />

      <h2 className="section-title">Videos</h2>
      {d.recordings.length === 0 && <p className="muted">Upload a swing video to get started.</p>}
      <div className="list">
        {d.recordings.map((r) => <RecordingRow key={r.id} recording={r} onChange={detail.reload} />)}
      </div>
    </>
  );
}

function UploadPanel({ sessionId, onUploaded }: { sessionId: number; onUploaded: () => Promise<void> }) {
  const [files, setFiles] = useState<File[]>([]);
  const [cameraView, setCameraView] = useState("auto");
  const [club, setClub] = useState("");
  const [slowMo, setSlowMo] = useState("");
  const [status, setStatus] = useState<string>();
  const [error, setError] = useState<string>();
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  async function upload(event: React.FormEvent) {
    event.preventDefault();
    setError(undefined);
    try {
      for (const [i, file] of files.entries()) {
        setStatus(`Uploading ${i + 1} of ${files.length}: ${file.name}`);
        await api.upload(sessionId, file, { cameraView, club, fpsOverride: slowMo });
        await onUploaded();
      }
      setFiles([]);
      if (input.current) input.current.value = "";
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setStatus(undefined);
    }
  }

  return (
    <section className="card">
      <h2>Add swing videos</h2>
      <form className="form" onSubmit={upload}>
        <label
          className={`dropzone${dragging ? " dragging" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            setFiles(Array.from(e.dataTransfer.files));
          }}
        >
          <input ref={input} type="file" accept="video/*,.mov,.mp4,.m4v" multiple
            onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
          {files.length === 0 ? (
            <span><strong>Choose videos</strong> or drop them here. One clip can hold several swings.</span>
          ) : (
            <span>{files.map((f) => f.name).join(", ")}</span>
          )}
        </label>
        <div className="form-row three">
          <label>
            Camera angle
            <select value={cameraView} onChange={(e) => setCameraView(e.target.value)}>
              <option value="auto">Detect automatically</option>
              <option value="face_on">Face-on</option>
              <option value="dtl">Down the line</option>
            </select>
          </label>
          <label>
            Club
            <input list="clubs" value={club} onChange={(e) => setClub(e.target.value)} placeholder="Optional" maxLength={40} />
            <datalist id="clubs">{CLUBS.map((c) => <option key={c} value={c} />)}</datalist>
          </label>
          <label>
            Filmed in slow-mo at
            <input type="number" min={1} max={2000} value={slowMo} onChange={(e) => setSlowMo(e.target.value)}
              placeholder="fps, only if exported slowed" />
          </label>
        </div>
        <details className="tips">
          <summary>Filming tips</summary>
          <ul>
            <li>Put the phone on a tripod or prop it up at about hand height. Don't hand-hold if you can help it.</li>
            <li>Keep your whole body and the club in frame from address to finish.</li>
            <li>Use slow-mo (120 or 240 fps) if you can. At 30 fps the downswing is only about 8 frames.</li>
            <li><strong>Face-on</strong>: camera facing your chest. <strong>Down the line</strong>: camera behind your hands, looking at the target.</li>
          </ul>
        </details>
        {error && <p className="error">{error}</p>}
        <div className="form-actions">
          {status && <span className="muted small">{status}</span>}
          <button className="button primary" disabled={files.length === 0 || !!status}>
            Upload {files.length > 1 ? `${files.length} videos` : "video"}
          </button>
        </div>
      </form>
    </section>
  );
}

function RecordingRow({ recording: r, onChange }: { recording: Recording; onChange: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);

  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    try {
      await action();
      await onChange();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="list-row recording">
      <div className="recording-main">
        <div className="recording-title">
          <strong>{r.original_name}</strong>
          <StatusBadge recording={r} />
        </div>
        <p className="muted small">
          {r.camera_view && `${VIEW_LABELS[r.camera_view]}${r.view_detected ? " (detected)" : ""}`}
          {r.club && ` · ${r.club}`}
          {r.effective_fps && ` · ${frameRateLabel(r)}`}
        </p>
        {(r.status === "processing" || r.status === "pending") && (
          <div className="progress"><div style={{ width: `${Math.round((r.progress ?? 0) * 100)}%` }} /></div>
        )}
        {r.error && <p className="error small">{r.error}</p>}
        {r.swings.length > 0 && (
          <div className="swing-chips">
            {r.swings.map((s) => (
              <Link key={s.id} to={`/swings/${s.id}`} className="chip">
                Swing {s.index + 1}
                {s.shot_outcome && <span className="chip-note">{OUTCOME_LABELS[s.shot_outcome]}</span>}
              </Link>
            ))}
          </div>
        )}
      </div>
      <div className="row-actions">
        {(r.status === "failed" || r.status === "analyzed") && (
          <select className="small-select" aria-label="Camera angle" disabled={busy} value=""
            onChange={(e) => e.target.value &&
              act(() => api.reanalyze(r.id, { cameraView: e.target.value as "auto" | CameraView }))}>
            <option value="">Change angle…</option>
            <option value="auto">Detect automatically</option>
            <option value="face_on">Face-on</option>
            <option value="dtl">Down the line</option>
          </select>
        )}
        {(r.status === "failed" || r.status === "analyzed") && (
          <select className="small-select" aria-label="Frame rate" disabled={busy} value=""
            onChange={(e) => e.target.value &&
              act(() => api.reanalyze(r.id, { realFps: e.target.value === "auto" ? "auto" : Number(e.target.value) }))}>
            <option value="">Frame rate…</option>
            <option value="auto">Detect slow-mo automatically</option>
            {r.video_fps && <option value={r.video_fps}>Normal speed ({Math.round(r.video_fps)} fps)</option>}
            <option value="120">Slow-mo filmed at 120 fps</option>
            <option value="240">Slow-mo filmed at 240 fps</option>
          </select>
        )}
        {(r.status === "failed" || r.status === "analyzed") && (
          <button className="button ghost small" disabled={busy} onClick={() => act(() => api.reanalyze(r.id))}>
            {r.status === "failed" ? "Retry" : "Re-analyze"}
          </button>
        )}
        <ConfirmButton label="Delete" prompt={`Delete ${r.original_name}?`} disabled={busy}
          onConfirm={() => act(() => api.deleteRecording(r.id))} />
      </div>
    </div>
  );
}

/** "30 fps", "120 fps (slow-mo 4× detected)" or "240 fps (set by you)". */
function frameRateLabel(r: Recording): string {
  const fps = `${Math.round(r.effective_fps!)} fps`;
  if (r.fps_override !== null) return r.fps_override === r.video_fps ? `${fps} (normal speed, set by you)` : `${fps} (set by you)`;
  if (r.slowmo_factor > 1) return `${fps} (slow-mo ${r.slowmo_factor.toFixed(0)}× detected)`;
  return fps;
}

function StatusBadge({ recording: r }: { recording: Recording }) {
  const text = {
    pending: "Waiting",
    processing: `Analyzing ${Math.round((r.progress ?? 0) * 100)}%`,
    analyzed: `${r.swings.length} swing${r.swings.length === 1 ? "" : "s"}`,
    failed: "Failed",
  }[r.status];
  return <span className={`badge ${r.status}`}>{text}</span>;
}
