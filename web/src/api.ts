// Typed client for the FastAPI backend. Shapes mirror swing/api/schemas.py.

export type Handedness = "right" | "left";
export type CameraView = "face_on" | "dtl";
export type RecordingStatus = "pending" | "processing" | "analyzed" | "failed";
export type ShotOutcome =
  | "good" | "slice" | "hook" | "push" | "pull" | "fat" | "thin" | "top" | "shank" | "whiff";

export interface Profile {
  id: number;
  name: string;
  handedness: Handedness;
  height_cm: number | null;
  handicap: number | null;
  typical_miss: string | null;
  goals: string | null;
  created_at: string;
}

export type ProfileInput = Omit<Profile, "id" | "created_at">;

export interface Session {
  id: number;
  profile_id: number;
  sport: "golf" | "hockey";
  started_at: string;
  location: string | null;
  notes: string | null;
}

export interface SessionSummary extends Session {
  recording_count: number;
  swing_count: number;
}

export interface SwingSummary {
  id: number;
  index: number;
  start_frame: number;
  end_frame: number;
  phase_confidence: number;
  shot_outcome: ShotOutcome | null;
  feel_note: string | null;
}

export interface Recording {
  id: number;
  session_id: number;
  original_name: string;
  status: RecordingStatus;
  error: string | null;
  progress: number | null;
  camera_view: CameraView | null;
  view_detected: boolean;
  club: string | null;
  fps_override: number | null;
  video_fps: number | null;
  slowmo_factor: number;
  effective_fps: number | null; // real-time fps used for all timing
  frame_count: number | null;
  width: number | null;
  height: number | null;
  created_at: string;
  swings: SwingSummary[];
}

export interface SessionDetail {
  session: Session;
  profile: Profile;
  recordings: Recording[];
}

export interface Range {
  low: number;
  high: number;
}

export interface MetricDefinition {
  key: string;
  label: string;
  unit: "cm" | "deg" | "ms" | "ratio";
  group: "tempo" | "head" | "body" | "posture" | "arms";
  views: CameraView[];
  description: string;
  sign_note: string;
  typical: Range | null;
  phases: string[];
}

export interface Metric extends MetricDefinition {
  value: number;
  confidence: number;
  status: "within" | "below" | "above" | "no_range";
}

export interface Phase {
  key: string;
  label: string;
  description: string;
  frame: number;
}

export type GuideKind = "head_box" | "head_line" | "hip_lines" | "spine_line" | "butt_line" | "hand_checkpoint";
export type Severity = "mild" | "moderate" | "severe";

export interface Drill {
  key: string;
  name: string;
  summary: string;
  steps: string[];
  feel: string;
  success: string;
  equipment: string[];
  reps: string;
  setting: "range" | "home" | "anywhere";
  faults: string[];
}

export interface FaultDefinition {
  key: string;
  name: string;
  summary: string;
  why_it_matters: string;
  phase: string;
  views: CameraView[];
  focus: string[];
  guides: GuideKind[];
  drills: string[];
  causes: ShotOutcome[];
}

export interface Evidence {
  metric_key: string;
  label: string;
  unit: Metric["unit"];
  value: number;
  onset: number;
  direction: "above" | "below";
}

export interface Fault extends FaultDefinition {
  severity: Severity;
  score: number;
  confidence: number;
  confident: boolean;
  phase_frame: number | null;
  joints: number[];
  evidence: Evidence[];
  matches_outcome: boolean;
}

export interface Observation {
  phase: string;
  phase_frame: number | null;
  finding: string;
  regions: string[];
  joints: number[];
  point: { x: number; y: number } | null;
  severity: "info" | "mild" | "moderate" | "severe";
  confidence: "low" | "medium" | "high";
}

export interface Coaching {
  source: "rules" | "claude_api" | "claude_code";
  headline: string;
  priority_fault: string | null;
  priority_name: string | null;
  priority_phase: string | null;
  priority_reason: string;
  root_cause: string | null;
  drills: { drill: Drill; fault_key: string | null; reason: string; reps: string | null; custom: boolean }[];
  observations: Observation[];
  rule_verdicts: { fault_key: string; fault_name: string; verdict: "agree" | "disagree" | "unsure"; note: string }[];
  practice_plan: string[];
  film_next: string[];
  strengths: string[];
  caveats: string[];
}

export interface Report {
  id: number;
  swing_id: number;
  source: "claude_api" | "claude_code";
  status: "running" | "done" | "failed";
  error: string | null;
  model: string | null;
  created_at: string;
  finished_at: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
  coaching: Coaching | null;
}

export interface ClaudeStatus {
  available: boolean;
  model: string;
  estimate: string;
  setup_hint: string;
}

export interface BundleExport {
  directory: string;
  command: string;
  analysis_file: string;
}

export interface Tape {
  filename: string;
  url: string;
  duration_s: number;
  size_bytes: number;
}

export interface SwingDetail {
  swing: SwingSummary;
  recording: Recording;
  session: Session;
  profile: Profile;
  phases: Phase[];
  metrics: Metric[];
  siblings: number[];
  faults: Fault[];
  coaching: Coaching;
}

/** frames[i] is video frame start + i; each joint is [x, y, visibility] or null. */
export interface PoseData {
  video_fps: number;
  width: number;
  height: number;
  start: number;
  frames: (([number, number, number]) | null)[][];
}

export interface Catalog {
  sport: string;
  phases: { key: string; label: string; description: string }[];
  metrics: MetricDefinition[];
  joints: string[];
  skeleton: [number, number][];
  shot_outcomes: ShotOutcome[];
  camera_views: { key: CameraView; label: string }[];
  faults: FaultDefinition[];
  drills: Drill[];
}

export type Verdict = "better" | "worse" | "steady";

export interface Trend {
  key: string;
  label: string;
  unit: Metric["unit"];
  group: Metric["group"];
  description: string;
  sign_note: string;
  typical: Range | null;
  points: { swing_id: number; session_id: number; value: number; confidence: number; club: string | null; outcome: ShotOutcome | null }[];
  sessions: { session_id: number; median: number; swings: number }[];
  change: { baseline: number; recent: number; delta: number; spread: number; verdict: Verdict; baseline_swings: number; recent_swings: number } | null;
}

export interface Progress {
  view: CameraView;
  views: { view: CameraView; label: string; swings: number }[];
  sessions: { id: number; started_at: string; location: string | null; swings: number }[];
  metrics: Trend[];
  faults: { key: string; name: string; overall: number; by_session: { session_id: number; with_fault: number; swings: number }[] }[];
  outcomes: { outcome: ShotOutcome; count: number }[];
}

export interface SwingListItem {
  id: number;
  session_id: number;
  started_at: string;
  index: number;
  club: string | null;
  camera_view: CameraView | null;
  outcome: ShotOutcome | null;
  top_fault: string | null;
  tempo_ratio: number | null;
}

export interface AssignedDrill {
  id: number;
  status: "active" | "done" | "dropped";
  assigned_at: string;
  closed_at: string | null;
  fault_key: string | null;
  fault_name: string | null;
  report_id: number | null;
  practice_count: number;
  last_practiced: string | null;
  custom: boolean;
  drill: Drill;
  effects: { metric_key: string; label: string; unit: Metric["unit"]; typical: Range | null; before: number | null; after: number | null; before_swings: number; after_swings: number; verdict: Verdict | null }[];
}

export interface ProgressReview {
  id: number;
  source: "claude_api" | "claude_code";
  status: "running" | "done" | "failed";
  error: string | null;
  model: string | null;
  created_at: string;
  cost_usd: number | null;
  review: {
    headline: string;
    trends: { subject: string; direction: Verdict | "new"; note: string }[];
    working: string[];
    not_working: string[];
    focus_next: { fault_key: string; name: string; why: string };
    drills: { drill_key: string; action: "keep" | "start" | "stop"; reason: string }[];
    plan: string[];
    film_next: string[];
    caveats: string[];
  } | null;
  drill_names: Record<string, string>;
  fault_names: Record<string, string>;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

const SERVER_DOWN =
  "Can't reach the Swing Analyzers server. Start it with `uv run python -m swing serve` and reload this page.";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    // fetch only rejects when nothing answered at all, i.e. the backend isn't running.
    throw new ApiError(0, SERVER_DOWN);
  }
  if (!response.ok) {
    let message = response.statusText;
    try {
      const body = await response.json();
      message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* keep statusText */
    }
    throw new ApiError(response.status, message);
  }
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  catalog: (sport = "golf") => request<Catalog>(`/catalog/${sport}`),

  profiles: () => request<Profile[]>("/profiles"),
  profile: (id: number) => request<Profile>(`/profiles/${id}`),
  createProfile: (input: ProfileInput) => request<Profile>("/profiles", json("POST", input)),
  updateProfile: (id: number, input: ProfileInput) => request<Profile>(`/profiles/${id}`, json("PUT", input)),
  deleteProfile: (id: number) => request<void>(`/profiles/${id}`, { method: "DELETE" }),

  sessions: (profileId: number) => request<SessionSummary[]>(`/profiles/${profileId}/sessions`),
  createSession: (profileId: number, location: string | null) =>
    request<Session>(`/profiles/${profileId}/sessions`, json("POST", { sport: "golf", location })),
  session: (id: number) => request<SessionDetail>(`/sessions/${id}`),
  deleteSession: (id: number) => request<void>(`/sessions/${id}`, { method: "DELETE" }),

  upload: (sessionId: number, file: File, options: { cameraView: string; club: string; fpsOverride: string }) => {
    const form = new FormData();
    form.append("file", file);
    form.append("camera_view", options.cameraView);
    if (options.club.trim()) form.append("club", options.club.trim());
    if (options.fpsOverride.trim()) form.append("fps_override", options.fpsOverride.trim());
    return request<Recording>(`/sessions/${sessionId}/recordings`, { method: "POST", body: form });
  },
  /** Omit an option to keep it; "auto" re-detects it. realFps is the frame rate the clip was filmed at. */
  reanalyze: (id: number, options: { cameraView?: "auto" | CameraView; realFps?: "auto" | number } = {}) =>
    request<Recording>(`/recordings/${id}/reanalyze`,
      json("POST", { camera_view: options.cameraView ?? null, real_fps: options.realFps ?? null })),
  deleteRecording: (id: number) => request<void>(`/recordings/${id}`, { method: "DELETE" }),
  videoUrl: (id: number) => `/api/recordings/${id}/video`,
  pose: (id: number, start: number, end: number) =>
    request<PoseData>(`/recordings/${id}/pose?start=${start}&end=${end}`),

  swing: (id: number) => request<SwingDetail>(`/swings/${id}`),
  claudeStatus: () => request<ClaudeStatus>("/claude/status"),
  progress: (profileId: number, view?: CameraView) =>
    request<Progress>(`/profiles/${profileId}/progress${view ? `?view=${view}` : ""}`),
  swings: (profileId: number, view?: CameraView | null) =>
    request<SwingListItem[]>(`/profiles/${profileId}/swings${view ? `?view=${view}` : ""}`),
  drills: (profileId: number) => request<AssignedDrill[]>(`/profiles/${profileId}/drills`),
  assignDrill: (profileId: number, drillKey: string, faultKey: string | null) =>
    request<AssignedDrill>(`/profiles/${profileId}/drills`, json("POST", { drill_key: drillKey, fault_key: faultKey })),
  assignFromReport: (reportId: number, index: number) =>
    request<AssignedDrill>(`/reports/${reportId}/drills/${index}`, { method: "POST" }),
  setDrillStatus: (id: number, status: AssignedDrill["status"]) =>
    request<AssignedDrill>(`/drill-assignments/${id}`, json("PATCH", { status })),
  logPractice: (id: number, note: string | null = null) =>
    request<AssignedDrill>(`/drill-assignments/${id}/practice`, json("POST", { note })),
  deleteAssignment: (id: number) => request<void>(`/drill-assignments/${id}`, { method: "DELETE" }),
  reviews: (profileId: number) => request<ProgressReview[]>(`/profiles/${profileId}/reviews`),
  startReview: (profileId: number) => request<ProgressReview>(`/profiles/${profileId}/reviews/claude`, { method: "POST" }),
  exportReview: (profileId: number) => request<BundleExport>(`/profiles/${profileId}/reviews/export`, { method: "POST" }),
  importReview: (profileId: number) => request<ProgressReview>(`/profiles/${profileId}/reviews/import`, { method: "POST" }),
  deleteReview: (id: number) => request<void>(`/reviews/${id}`, { method: "DELETE" }),
  reports: (swingId: number) => request<Report[]>(`/swings/${swingId}/reports`),
  startDeepAnalysis: (swingId: number) => request<Report>(`/swings/${swingId}/reports/claude`, { method: "POST" }),
  exportForClaudeCode: (swingId: number) =>
    request<BundleExport>(`/swings/${swingId}/reports/export`, { method: "POST" }),
  importFromClaudeCode: (swingId: number) =>
    request<Report>(`/swings/${swingId}/reports/import`, { method: "POST" }),
  deleteReport: (id: number) => request<void>(`/reports/${id}`, { method: "DELETE" }),
  renderTape: (swingId: number, reportId: number | null) =>
    request<Tape>(`/swings/${swingId}/teach-tape`, json("POST", { report_id: reportId })),
  revealTape: (filename: string) =>
    request<void>(`/teach-tapes/${encodeURIComponent(filename)}/reveal`, { method: "POST" }),
  updateSwing: (id: number, shot_outcome: ShotOutcome | null, feel_note: string | null) =>
    request<SwingSummary>(`/swings/${id}`, json("PATCH", { shot_outcome, feel_note })),
};
