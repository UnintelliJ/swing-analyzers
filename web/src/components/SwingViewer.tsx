import { useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref } from "react";
import type { CameraView, Catalog, GuideKind, Handedness, Phase, PoseData } from "../api";
import { COLORS, drawSkeleton, jointIndex, mean, type Frame, type Point } from "../overlay";
import PhaseTimeline from "./PhaseTimeline";

export interface ViewerHandle {
  seek: (frame: number) => void;
}

interface Props {
  ref?: Ref<ViewerHandle>;
  videoUrl: string;
  pose: PoseData;
  catalog: Catalog;
  phases: Phase[];
  start: number;
  end: number; // exclusive
  handedness: Handedness;
  realFps: number; // real-time fps (differs from the file's for slowed-down slo-mo exports)
  view: CameraView | null;
  highlight: string[]; // phase keys to emphasise (from the selected metric or fault)
  focusJoints: number[]; // joints to ring (from the selected fault or observation)
  guides: GuideKind[]; // guide lines the selected fault asks for
  markers: { x: number; y: number; n: number }[]; // Claude's pinned points (normalized)
  markerFrame: number | null; // the frame those points were placed on
}


const SPEEDS = [1, 0.5, 0.25, 0.1];


// Guides shown by the "Guide lines" toggle when no fault is selected.
const DEFAULT_GUIDES: Record<CameraView, GuideKind[]> = {
  face_on: ["head_box", "head_line", "hip_lines"],
  dtl: ["head_box", "spine_line", "butt_line"],
};

export default function SwingViewer(props: Props) {
  const { ref, videoUrl, pose, catalog, phases, start, end, handedness, realFps, view, highlight, focusJoints, guides,
    markers, markerFrame } = props;
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [frame, setFrame] = useState(start);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(0.5);
  const [showSkeleton, setShowSkeleton] = useState(true);
  const [showTrail, setShowTrail] = useState(true);
  const [showGhost, setShowGhost] = useState(true);
  const [showGuides, setShowGuides] = useState(false);
  const fps = pose.video_fps;
  const last = end - 1;

  const joints = useMemo(() => jointIndex(catalog.joints), [catalog.joints]);
  const lead = handedness === "right" ? "left" : "right";
  const trail = lead === "left" ? "right" : "left";
  const frameAt = useCallback((f: number): Frame | undefined => pose.frames[f - pose.start], [pose]);
  const phaseFrame = useCallback((key: string) => phases.find((p) => p.key === key)?.frame, [phases]);

  // --- seeking and frame tracking -------------------------------------------

  const seek = useCallback((target: number) => {
    const v = video.current;
    if (!v) return;
    const clamped = Math.max(start, Math.min(last, Math.round(target)));
    v.pause();
    // Aim for the middle of the frame so float error can't land on its neighbour.
    v.currentTime = (clamped + 0.5) / fps;
    setFrame(clamped);
  }, [fps, start, last]);

  useImperativeHandle(ref, () => ({ seek }), [seek]);

  useEffect(() => {
    const v = video.current;
    if (!v) return;
    let handle = 0;
    // Frame-accurate callbacks where supported; timeupdate (~4 Hz) otherwise.
    const supportsFrameCallback = "requestVideoFrameCallback" in HTMLVideoElement.prototype;
    const onFrame = (_: number, meta: VideoFrameCallbackMetadata) => {
      const f = Math.round(meta.mediaTime * fps);
      setFrame(f);
      if (!v.paused && f >= last) {
        v.currentTime = (start + 0.5) / fps; // loop the swing
      }
      handle = v.requestVideoFrameCallback(onFrame);
    };
    const onTime = () => setFrame(Math.floor(v.currentTime * fps + 1e-3));
    if (supportsFrameCallback) handle = v.requestVideoFrameCallback(onFrame);
    else v.addEventListener("timeupdate", onTime);
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    v.addEventListener("play", onPlay);
    v.addEventListener("pause", onPause);
    return () => {
      if (supportsFrameCallback) v.cancelVideoFrameCallback(handle);
      else v.removeEventListener("timeupdate", onTime);
      v.removeEventListener("play", onPlay);
      v.removeEventListener("pause", onPause);
    };
  }, [fps, start, last]);

  useEffect(() => {
    if (video.current) video.current.playbackRate = speed;
  }, [speed]);

  const togglePlay = useCallback(() => {
    const v = video.current;
    if (!v) return;
    if (v.paused) {
      if (frame >= last) v.currentTime = (start + 0.5) / fps;
      v.playbackRate = speed;
      void v.play();
    } else {
      v.pause();
    }
  }, [frame, last, start, fps, speed]);

  const jumpPhase = useCallback((direction: 1 | -1) => {
    const frames = phases.map((p) => p.frame).sort((a, b) => a - b);
    const next = direction > 0 ? frames.find((f) => f > frame) : [...frames].reverse().find((f) => f < frame);
    if (next !== undefined) seek(next);
  }, [phases, frame, seek]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      if (e.key === " ") { e.preventDefault(); togglePlay(); }
      else if (e.key === "ArrowRight") { e.preventDefault(); e.shiftKey ? jumpPhase(1) : seek(frame + 1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); e.shiftKey ? jumpPhase(-1) : seek(frame - 1); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [togglePlay, jumpPhase, seek, frame]);

  useEffect(() => { seek(start); }, [seek, start]);

  // --- drawing ---------------------------------------------------------------

  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, pose.width, pose.height);
    const scale = pose.height / 900; // line widths that look the same at any resolution
    const address = phaseFrame("P1");
    const current = frameAt(frame);

    if (showGhost && address !== undefined && frame !== address) {
      const ghost = frameAt(address);
      const shift = anchorShift(ghost, current, joints, lead);
      if (ghost) {
        drawSkeleton(ctx, ghost, catalog.skeleton, () => COLORS.ghost, scale * 2, shift, [6 * scale, 6 * scale]);
      }
    }

    const activeGuides = new Set<GuideKind>([...guides, ...(showGuides && view ? DEFAULT_GUIDES[view] : [])]);
    if (activeGuides.size > 0 && address !== undefined) {
      const p2 = phaseFrame("P2");
      drawGuides(ctx, activeGuides, {
        address: frameAt(address),
        p2: p2 !== undefined ? frameAt(p2) : undefined,
        shift: anchorShift(frameAt(address), current, joints, lead),
        joints, lead, trail, scale,
        showCheckpoint: p2 !== undefined && frame >= p2,
      });
    }

    if (showTrail && address !== undefined) {
      const top = phaseFrame("P4") ?? Infinity;
      const impact = phaseFrame("P7") ?? Infinity;
      ctx.lineWidth = 3 * scale;
      ctx.lineCap = "round";
      let previous: Point | undefined;
      for (let f = Math.max(address, start); f <= frame; f++) {
        const hands = mean(frameAt(f), [joints.left_wrist, joints.right_wrist]);
        if (hands && previous) {
          ctx.strokeStyle = f <= top ? COLORS.backswing : f <= impact ? COLORS.downswing : COLORS.follow;
          ctx.beginPath();
          ctx.moveTo(previous[0], previous[1]);
          ctx.lineTo(hands[0], hands[1]);
          ctx.stroke();
        }
        previous = hands ?? previous;
      }
    }

    if (showSkeleton && current) {
      const sideOf = (index: number) => catalog.joints[index].split("_")[0];
      drawSkeleton(ctx, current, catalog.skeleton, (a, b) => {
        const sa = sideOf(a), sb = sideOf(b);
        if (sa === lead && sb === lead) return COLORS.lead;
        if (sa === trail && sb === trail) return COLORS.trail;
        return COLORS.centre;
      }, scale * 3.5);
      for (const [index, point] of current.entries()) {
        if (!point || index < 11 && index !== 0) continue; // skip face detail
        ctx.globalAlpha = point[2] < 0.5 ? 0.35 : 1;
        ctx.fillStyle = COLORS.centre;
        ctx.beginPath();
        ctx.arc(point[0], point[1], 4.5 * scale, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
      }
    }

    if (current && focusJoints.length > 0) {
      // Rings around the body parts the selected fault is about.
      ctx.save();
      ctx.strokeStyle = COLORS.focus;
      ctx.shadowColor = COLORS.focus;
      ctx.shadowBlur = 12 * scale;
      ctx.lineWidth = 3 * scale;
      for (const index of focusJoints) {
        const point = current[index];
        if (!point) continue;
        ctx.beginPath();
        ctx.arc(point[0], point[1], 13 * scale, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.restore();
    }

    // Claude's points belong to one frame: the body moves, so only draw them there.
    if (markerFrame === frame) {
      for (const m of markers) {
        const x = m.x * pose.width, y = m.y * pose.height;
        ctx.strokeStyle = COLORS.marker;
        ctx.fillStyle = COLORS.marker;
        ctx.lineWidth = 4 * scale;
        ctx.beginPath();
        ctx.arc(x, y, 26 * scale, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(x, y, 5 * scale, 0, Math.PI * 2);
        ctx.fill();
        ctx.font = `700 ${26 * scale}px system-ui, sans-serif`;
        ctx.fillText(String(m.n), x + 30 * scale, y - 18 * scale);
      }
    }
  }, [frame, pose, catalog, joints, lead, trail, view, guides, focusJoints, markers, markerFrame, showGhost,
      showGuides, showTrail, showSkeleton, frameAt, phaseFrame, start]);

  const currentPhase = [...phases].reverse().find((p) => p.frame <= frame);
  const aspect = pose.width / pose.height;

  return (
    <div className="viewer">
      <div className="stage" style={{ aspectRatio: `${pose.width} / ${pose.height}`, width: `min(100%, calc(70vh * ${aspect}))` }}>
        <video ref={video} src={videoUrl} muted playsInline preload="auto" onClick={togglePlay} />
        <canvas ref={canvas} width={pose.width} height={pose.height} />
        <div className="stage-label">
          {currentPhase ? <><strong>{currentPhase.key}</strong> {currentPhase.label}</> : "Before address"}
        </div>
      </div>

      <PhaseTimeline phases={phases} start={start} end={end} frame={frame} highlight={highlight} onSeek={seek} />

      <div className="controls">
        <div className="control-group">
          <button className="icon-button" onClick={() => jumpPhase(-1)} title="Previous phase (Shift+←)">⏮</button>
          <button className="icon-button" onClick={() => seek(frame - 1)} title="Back one frame (←)">◀︎</button>
          <button className="icon-button play" onClick={togglePlay} title="Play / pause (Space)">{playing ? "❚❚" : "▶︎"}</button>
          <button className="icon-button" onClick={() => seek(frame + 1)} title="Forward one frame (→)">▶︎</button>
          <button className="icon-button" onClick={() => jumpPhase(1)} title="Next phase (Shift+→)">⏭</button>
          <span className="muted small frame-readout">
            frame {frame - start + 1}/{end - start} · {(((frame - start) / (realFps || fps)) * 1000).toFixed(0)} ms
          </span>
        </div>
        <div className="control-group">
          <div className="segmented" role="group" aria-label="Playback speed">
            {SPEEDS.map((s) => (
              <button key={s} className={s === speed ? "active" : ""} onClick={() => setSpeed(s)}>{s}×</button>
            ))}
          </div>
        </div>
        <div className="control-group toggles">
          <Toggle label="Skeleton" checked={showSkeleton} onChange={setShowSkeleton} />
          <Toggle label="Hand path" checked={showTrail} onChange={setShowTrail} />
          <Toggle label="Address ghost" checked={showGhost} onChange={setShowGhost} />
          <Toggle label="Guide lines" checked={showGuides} onChange={setShowGuides} />
        </div>
      </div>
      {showTrail && (
        <div className="legend small">
          <span><i style={{ background: COLORS.backswing }} />Backswing</span>
          <span><i style={{ background: COLORS.downswing }} />Downswing</span>
          <span><i style={{ background: COLORS.lead }} />Lead side</span>
          <span><i style={{ background: COLORS.trail }} />Trail side</span>
          {(showGuides || guides.length > 0) && <span><i style={{ background: COLORS.guide }} />Address guides</span>}
        </div>
      )}
    </div>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

/** How far the lead foot moved between two frames: cancels handheld camera drift for the ghost. */
function anchorShift(from: Frame | undefined, to: Frame | undefined, joints: Record<string, number>, lead: string): Point {
  const foot = [`${lead}_ankle`, `${lead}_heel`, `${lead}_foot_index`].map((n) => joints[n]);
  const a = mean(from, foot);
  const b = mean(to, foot);
  return a && b ? [b[0] - a[0], b[1] - a[1]] : [0, 0];
}

interface GuideContext {
  address: Frame | undefined;
  p2: Frame | undefined;
  shift: Point;
  joints: Record<string, number>;
  lead: string;
  trail: string;
  scale: number;
  showCheckpoint: boolean;
}

/** Reference lines taken from the address position, moved with the lead foot to cancel camera drift. */
function drawGuides(ctx: CanvasRenderingContext2D, kinds: Set<GuideKind>, g: GuideContext) {
  const { address, joints: j, shift, scale } = g;
  if (!address) return;
  const at = (p: Point): Point => [p[0] + shift[0], p[1] + shift[1]];
  const head = mean(address, [j.nose, j.left_ear, j.right_ear]);
  const shoulders = mean(address, [j.left_shoulder, j.right_shoulder]);
  const hips = mean(address, [j.left_hip, j.right_hip]);
  const ankles = mean(address, [j.left_ankle, j.right_ankle]);
  const knees = mean(address, [j.left_knee, j.right_knee]);
  const shin = knees && ankles ? Math.hypot(knees[0] - ankles[0], knees[1] - ankles[1]) : 120 * scale;

  ctx.save();
  ctx.strokeStyle = COLORS.guide;
  ctx.fillStyle = COLORS.guide;
  ctx.lineWidth = 2.5 * scale;
  ctx.setLineDash([10 * scale, 7 * scale]);
  ctx.font = `600 ${13 * scale}px system-ui, sans-serif`;
  const line = (a: Point, b: Point, label?: string) => {
    const [pa, pb] = [at(a), at(b)];
    ctx.beginPath();
    ctx.moveTo(pa[0], pa[1]);
    ctx.lineTo(pb[0], pb[1]);
    ctx.stroke();
    if (label) ctx.fillText(label, pa[0] + 5 * scale, pa[1] + 14 * scale);
  };

  if (kinds.has("head_box") && head) {
    const c = at(head);
    ctx.beginPath();
    ctx.arc(c[0], c[1], 0.32 * shin, 0, Math.PI * 2);
    ctx.stroke();
  }
  if (kinds.has("head_line") && head && shoulders) {
    line([head[0], head[1] - 0.7 * shin], [head[0], shoulders[1] + 0.3 * shin], "head");
  }
  if (kinds.has("hip_lines") && ankles && shoulders) {
    for (const side of [g.lead, g.trail]) {
      const hip = address[j[`${side}_hip`]];
      if (hip) line([hip[0], shoulders[1]], [hip[0], ankles[1]], side === g.lead ? "lead hip" : "trail hip");
    }
  }
  if (kinds.has("spine_line") && hips && shoulders) {
    const dx = shoulders[0] - hips[0], dy = shoulders[1] - hips[1];
    line([hips[0] - 0.25 * dx, hips[1] - 0.25 * dy], [shoulders[0] + 0.6 * dx, shoulders[1] + 0.6 * dy]);
    const tip = at([shoulders[0] + 0.6 * dx, shoulders[1] + 0.6 * dy]);
    ctx.fillText("address spine", tip[0] + 6 * scale, tip[1]);
  }
  if (kinds.has("butt_line") && hips && shoulders && knees) {
    // Toes point toward the ball, so the backside is on the heel side of the hip joints.
    const toes = mean(address, [j.left_foot_index, j.right_foot_index]);
    const heels = mean(address, [j.left_heel, j.right_heel]);
    const towardBall = toes && heels && toes[0] !== heels[0] ? Math.sign(toes[0] - heels[0]) : 1;
    const x = hips[0] - towardBall * 0.35 * shin;
    line([x, shoulders[1]], [x, knees[1]], "butt line");
  }
  if (kinds.has("hand_checkpoint") && g.p2 && g.showCheckpoint) {
    const hands = mean(g.p2, [j.left_wrist, j.right_wrist]);
    if (hands) {
      const c = at(hands);
      ctx.beginPath();
      ctx.arc(c[0], c[1], 0.22 * shin, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillText("hands at P2", c[0] + 0.25 * shin, c[1]);
    }
  }
  ctx.restore();
}
