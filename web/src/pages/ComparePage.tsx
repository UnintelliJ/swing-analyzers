import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type Catalog, type PoseData, type SwingDetail } from "../api";
import { formatDate, formatRange, formatValue, VIEW_LABELS } from "../format";
import { COLORS, drawSkeleton, jointIndex, mean } from "../overlay";
import { useResource } from "../useResource";

/** Two swings side by side, kept in step by swing phase rather than by clock time. */
export default function ComparePage() {
  const params = useParams();
  const a = Number(params.a), b = Number(params.b);
  const navigate = useNavigate();
  const left = useSwing(a);
  const right = useSwing(b);
  const catalog = useResource(() => api.catalog("golf"), []);
  const [u, setU] = useState(0); // 0 = address, 1 = finish (phase-normalized)
  const [playing, setPlaying] = useState(false);

  const anchors = useMemo(() => {
    if (!left.detail || !right.detail) return [];
    const order = (catalog.data?.phases ?? []).map((p) => p.key);
    const inA = new Map(left.detail.phases.map((p) => [p.key, p.frame]));
    const inB = new Map(right.detail.phases.map((p) => [p.key, p.frame]));
    return order.filter((k) => inA.has(k) && inB.has(k)).map((k) => ({ key: k, a: inA.get(k)!, b: inB.get(k)! }));
  }, [left.detail, right.detail, catalog.data]);

  // Play: advance at a quarter of swing A's real-time speed, segment by segment.
  useEffect(() => {
    if (!playing || anchors.length < 2 || !left.detail) return;
    const fps = left.detail.recording.effective_fps ?? 30;
    let frame = 0, last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      setU((current) => {
        const k = Math.min(anchors.length - 2, Math.floor(current * (anchors.length - 1)));
        const segmentSeconds = Math.max(1, anchors[k + 1].a - anchors[k].a) / fps / 0.25;
        const next = current + dt / segmentSeconds / (anchors.length - 1);
        if (next >= 1) { setPlaying(false); return 1; }
        return next;
      });
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, anchors, left.detail]);

  const error = left.error ?? right.error ?? catalog.error;
  if (error) return <p className="error">{error}</p>;
  if (!left.detail || !right.detail || !left.pose || !right.pose || !catalog.data) return <p className="muted">Loading swings…</p>;
  if (anchors.length < 2) return <p className="error">These swings don't share enough phases to compare.</p>;

  const frameAt = (side: "a" | "b") => {
    const scaled = u * (anchors.length - 1);
    const k = Math.min(anchors.length - 2, Math.floor(scaled));
    const t = scaled - k;
    return Math.round(anchors[k][side] + t * (anchors[k + 1][side] - anchors[k][side]));
  };
  const phaseNow = anchors[Math.round(u * (anchors.length - 1))];
  const phaseLabel = catalog.data.phases.find((p) => p.key === phaseNow.key)?.label;
  const differentViews = left.detail.recording.camera_view !== right.detail.recording.camera_view;

  return (
    <>
      <nav className="crumbs">
        <Link to="/">Golfers</Link> / <Link to={`/profiles/${left.detail.profile.id}`}>{left.detail.profile.name}</Link> / Compare
      </nav>
      <div className="page-head">
        <h1>Compare swings</h1>
        <button className="button ghost small" onClick={() => navigate(`/compare/${b}/${a}`)}>Swap sides</button>
      </div>
      {differentViews && <p className="notice small">These were filmed from different angles, so only some measurements line up.</p>}

      <div className="compare-stages">
        <Stage label="A" detail={left.detail} pose={left.pose} catalog={catalog.data} frame={frameAt("a")} />
        <Stage label="B" detail={right.detail} pose={right.pose} catalog={catalog.data} frame={frameAt("b")} />
      </div>

      <div className="compare-controls">
        <button className="icon-button play" onClick={() => { if (u >= 1) setU(0); setPlaying(!playing); }}
          title="Play both in step (¼ speed)">{playing ? "❚❚" : "▶︎"}</button>
        <input type="range" min={0} max={1000} value={Math.round(u * 1000)} aria-label="Position in the swing"
          onChange={(e) => { setPlaying(false); setU(Number(e.target.value) / 1000); }} />
        <span className="small"><strong>{phaseNow.key}</strong> {phaseLabel}</span>
      </div>
      <div className="phase-jumps">
        {anchors.map((x, i) => (
          <button key={x.key} className={`chip${x.key === phaseNow.key ? " active" : ""}`}
            onClick={() => { setPlaying(false); setU(i / (anchors.length - 1)); }}>{x.key}</button>
        ))}
      </div>

      <MetricDiff a={left.detail} b={right.detail} />
    </>
  );
}

function useSwing(id: number) {
  const detail = useResource(() => api.swing(id), [id]);
  const pose = useResource(async () => {
    const d = await api.swing(id);
    return api.pose(d.recording.id, d.swing.start_frame, d.swing.end_frame);
  }, [id]);
  return { detail: detail.data, pose: pose.data, error: detail.error ?? pose.error };
}

function Stage({ label, detail, pose, catalog, frame }: {
  label: string; detail: SwingDetail; pose: PoseData; catalog: Catalog; frame: number;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const joints = useMemo(() => jointIndex(catalog.joints), [catalog.joints]);
  const lead = detail.profile.handedness === "right" ? "left" : "right";
  const address = detail.phases.find((p) => p.key === "P1")?.frame ?? detail.swing.start_frame;
  const top = detail.phases.find((p) => p.key === "P4")?.frame ?? Infinity;
  const impact = detail.phases.find((p) => p.key === "P7")?.frame ?? Infinity;

  useEffect(() => {
    if (video.current) video.current.currentTime = (frame + 0.5) / pose.video_fps;
  }, [frame, pose.video_fps]);

  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, pose.width, pose.height);
    const scale = pose.height / 900;
    const at = (f: number) => pose.frames[f - pose.start];
    ctx.lineWidth = 3 * scale;
    ctx.lineCap = "round";
    let previous: [number, number] | undefined;
    for (let f = address; f <= frame; f++) {
      const hands = mean(at(f), [joints.left_wrist, joints.right_wrist]);
      if (hands && previous) {
        ctx.strokeStyle = f <= top ? COLORS.backswing : f <= impact ? COLORS.downswing : COLORS.follow;
        ctx.beginPath();
        ctx.moveTo(previous[0], previous[1]);
        ctx.lineTo(hands[0], hands[1]);
        ctx.stroke();
      }
      previous = hands ?? previous;
    }
    const current = at(frame);
    if (current) {
      const side = (i: number) => catalog.joints[i].split("_")[0];
      drawSkeleton(ctx, current, catalog.skeleton, (x, y) => {
        const sx = side(x), sy = side(y);
        return sx === lead && sy === lead ? COLORS.lead : sx === sy && sx !== "nose" ? COLORS.trail : COLORS.centre;
      }, scale * 3.5);
    }
  }, [frame, pose, catalog, joints, lead, address, top, impact]);

  const fps = detail.recording.effective_fps ?? 0;
  return (
    <figure className="compare-stage">
      <figcaption className="small">
        <strong>{label}</strong> · <Link to={`/swings/${detail.swing.id}`}>{formatDate(detail.session.started_at)}</Link>
        {detail.recording.club && ` · ${detail.recording.club}`}
        {detail.recording.camera_view && ` · ${VIEW_LABELS[detail.recording.camera_view]}`}
        {fps > 0 && ` · ${Math.round(fps)} fps`}
      </figcaption>
      <div className="stage" style={{ aspectRatio: `${pose.width} / ${pose.height}` }}>
        <video ref={video} src={api.videoUrl(detail.recording.id)} muted playsInline preload="auto" />
        <canvas ref={canvas} width={pose.width} height={pose.height} />
        <div className="stage-label">{label}</div>
      </div>
    </figure>
  );
}

function MetricDiff({ a, b }: { a: SwingDetail; b: SwingDetail }) {
  const keys = a.metrics.map((m) => m.key).filter((k) => b.metrics.some((m) => m.key === k));
  if (keys.length === 0) return null;
  const distance = (v: number, lo: number, hi: number) => (v < lo ? lo - v : v > hi ? v - hi : 0);
  return (
    <section className="card">
      <h2>Measurements</h2>
      <table className="diff-table small">
        <thead><tr><th>Measurement</th><th>A</th><th>B</th><th>Typical</th><th>Closer to typical</th></tr></thead>
        <tbody>
          {keys.map((k) => {
            const ma = a.metrics.find((m) => m.key === k)!, mb = b.metrics.find((m) => m.key === k)!;
            let closer = "—";
            if (ma.typical) {
              const da = distance(ma.value, ma.typical.low, ma.typical.high);
              const db = distance(mb.value, ma.typical.low, ma.typical.high);
              closer = da === db ? (da === 0 ? "both typical" : "same") : da < db ? "A" : "B";
            }
            return (
              <tr key={k}>
                <td>{ma.label}</td>
                <td className="num">{formatValue(ma.value, ma.unit)}</td>
                <td className="num">{formatValue(mb.value, mb.unit)}</td>
                <td className="muted">{ma.typical ? formatRange(ma.typical.low, ma.typical.high, ma.unit) : "—"}</td>
                <td>{closer}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
