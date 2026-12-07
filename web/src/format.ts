import type { CameraView, Metric, ShotOutcome } from "./api";

export const VIEW_LABELS: Record<CameraView, string> = {
  face_on: "Face-on",
  dtl: "Down the line",
};

export const OUTCOME_LABELS: Record<ShotOutcome, string> = {
  good: "Good",
  slice: "Slice",
  hook: "Hook",
  push: "Push",
  pull: "Pull",
  fat: "Fat",
  thin: "Thin",
  top: "Topped",
  shank: "Shank",
  whiff: "Whiff",
};

export const GROUP_LABELS: Record<Metric["group"], string> = {
  tempo: "Tempo",
  head: "Head",
  body: "Hips & body",
  posture: "Posture",
  arms: "Arms & hands",
};

const UNIT_SUFFIX: Record<Metric["unit"], string> = { cm: " cm", deg: "°", ms: " ms", ratio: ":1" };

export function formatValue(value: number, unit: Metric["unit"]): string {
  const digits = unit === "ratio" ? 1 : unit === "ms" ? 0 : unit === "deg" ? 0 : 1;
  const sign = unit === "cm" && value > 0 ? "+" : "";
  return `${sign}${value.toFixed(digits)}${UNIT_SUFFIX[unit]}`;
}

export function formatRange(low: number, high: number, unit: Metric["unit"]): string {
  const digits = unit === "ratio" ? 1 : 0;
  return `${low.toFixed(digits)} to ${high.toFixed(digits)}${UNIT_SUFFIX[unit]}`;
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function confidenceLabel(confidence: number): "high" | "medium" | "low" {
  if (confidence >= 0.7) return "high";
  if (confidence >= 0.45) return "medium";
  return "low";
}
