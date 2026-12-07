// Drawing pose overlays on a 2D canvas (shared by the swing viewer and compare).
import type { PoseData } from "./api";

export type Point = [number, number];
export type Frame = PoseData["frames"][number];

export const COLORS = {
  lead: "#4ade80",
  trail: "#38bdf8",
  centre: "#f8fafc",
  ghost: "rgba(255, 255, 255, 0.55)",
  backswing: "#60a5fa",
  downswing: "#fb923c",
  follow: "rgba(226, 232, 240, 0.7)",
  guide: "#facc15",
  focus: "#fbbf24",
  marker: "#f43f5e",
};

export function jointIndex(names: string[]): Record<string, number> {
  return Object.fromEntries(names.map((name, i) => [name, i]));
}

export function mean(frame: Frame | undefined, indexes: number[]): Point | undefined {
  if (!frame) return undefined;
  const points = indexes.map((i) => frame[i]).filter((p): p is [number, number, number] => !!p);
  if (points.length === 0) return undefined;
  return [points.reduce((s, p) => s + p[0], 0) / points.length, points.reduce((s, p) => s + p[1], 0) / points.length];
}

export function drawSkeleton(
  ctx: CanvasRenderingContext2D,
  frame: Frame,
  edges: [number, number][],
  color: (a: number, b: number) => string,
  width: number,
  shift: Point = [0, 0],
  dash: number[] = [],
) {
  ctx.lineWidth = width;
  ctx.lineCap = "round";
  ctx.setLineDash(dash);
  for (const [a, b] of edges) {
    const pa = frame[a], pb = frame[b];
    if (!pa || !pb) continue;
    ctx.globalAlpha = Math.min(pa[2], pb[2]) < 0.5 ? 0.4 : 1;
    ctx.strokeStyle = color(a, b);
    ctx.beginPath();
    ctx.moveTo(pa[0] + shift[0], pa[1] + shift[1]);
    ctx.lineTo(pb[0] + shift[0], pb[1] + shift[1]);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  ctx.setLineDash([]);
}
