# Swing Analyzers: Design

Status: Phases 1–4 built (2026-11-19), plus teach tapes. Golf first, hockey next.

## 1. What we're building

A local web app that turns swing videos into a diagnosis you can act on:

1. **Profiles**: one per golfer, holding handedness, height, handicap, typical miss and goals.
2. **Capture & analysis**: upload a clip and get a pose skeleton, swing phases, metrics and detected faults.
3. **Pinpointing**: every finding links to a frame and a body part. The viewer jumps there, highlights the joints, and draws guide lines (address spine line, head box, butt line).
4. **History & trends**: metrics and fault frequency across sessions show what's improving and what keeps coming back.
5. **Tips & drills**: a curated drill library mapped to faults, with drills assigned and tracked per golfer.
6. **Claude in the loop**: rules catch the obvious faults; Claude handles the reasoning a kinematics library can't (root cause vs. symptom, reading the key frames themselves, connecting this swing to your history and ball flight).

**Non-goals for now:** cloud hosting, multiple users logging in, launch-monitor integration, real-time feedback while swinging.

## 2. Why rules alone aren't enough (and what each layer is for)

| Layer | Good at | Bad at |
|---|---|---|
| Pose model (MediaPipe) | Joint positions every frame, cheap, local | Club not tracked; blur at impact; 2D depth is a guess |
| Metrics + rules (ours) | Consistent numbers, trends over time, instant | Can't tell cause from symptom; thresholds are heuristics |
| Claude (vision + reasoning) | Reads the actual frames, weighs evidence, explains *why*, picks the one thing to fix, personalizes drills | Costs money per call; needs good structured input to be precise |

The design keeps the layers separate: Claude gets the metrics and rule output **as evidence**, plus annotated key frames, and returns a structured report that the app renders exactly like its own findings.

## 3. Architecture

```mermaid
flowchart LR
  V[Video upload] --> P[PoseEstimator<br/>MediaPipe now, RTMPose later]
  P --> T[PoseTrack<br/>smoothed, immutable]
  T --> PH[PhaseDetector<br/>P1 address … P10 finish]
  PH --> M[Metric calculators<br/>per camera view]
  M --> F[Fault rules]
  F --> RC[RuleCoach<br/>tips + drills]
  F --> CC[ClaudeCoach<br/>API call]
  F --> EX[Bundle export<br/>for Claude Code]
  EX -.analysis.json.-> IM[Import]
  RC & CC & IM --> R[(CoachingReport)]
  T & PH & M & F & R --> DB[(SQLite + media store)]
  DB --> API[FastAPI] --> UI[React UI]
```

**Functional core, imperative shell.** Pose → phases → metrics → faults is a chain of pure functions over immutable values, so it's easy to test with synthetic pose data. Video decoding, the database, the Claude API and the job queue live at the edges.

### Layers and packages

```
swing/
  domain/       value objects: Joint, Role, Handedness, PoseTrack, PhaseTimeline,
                MetricDefinition/MetricValue, Profile/Session/Recording/Swing
  pose/         PoseEstimator protocol, MediaPipeEstimator, video normalization,
                gap filling + zero-phase smoothing, model download
  sports/
    base.py     SportModule protocol, AthleteContext, RecordingAnalysis
    golf/       signals, segmentation (auto-split), phases, metrics, module
    hockey/     (Phase 6)
  analysis/     RecordingAnalyzer: runs the pipeline for one recording
  coaching/     (Phase 2-3) Coach protocol; RuleCoach, ClaudeApiCoach; bundle export/import
  storage/      migrations/*.sql, Database, repositories, MediaStore
  jobs/         single worker thread + queue, progress board
  services.py   SwingLibrary: the use cases, independent of HTTP
  api/          FastAPI routes (thin: validate → call service → serialize)
web/            Vite + React + TypeScript
.claude/skills/analyze-swing/   (Phase 3) Claude Code side of the export loop
data/           (gitignored) swings.db + media/
models/         (gitignored) pose model
```

The package sits at the repo root and runs with `python -m swing` (no editable install; see README).

UI → API router → service → repository. No domain logic in routers or React components (MVC).

### Key types and seams

- **`Joint` (Enum) and `Side` (lead/trail).** Handedness mirroring lives in one place: `BodyView(track, handedness).lead_wrist`. No metric ever asks "is this golfer left-handed?" That avoids a type-switch smell repeated across 30 metrics.
- **`PoseTrack`** wraps a `T×33×4` numpy array (x, y, z, visibility) marked read-only, so callers can't mutate it (no escaping references). Created only through the estimator or a test factory.
- **`PhaseTimeline`** (frozen dataclass) maps each phase to a frame index. Invariant checked at construction: phases are in order, and every index is inside the track.
- **`MetricValue`** pairs a value with its unit and a **confidence** derived from landmark visibility. Low-confidence values are shown greyed out and never trigger faults.
- **`PoseEstimator` (Protocol).** `estimate(video) -> PoseTrack`. MediaPipe today, RTMPose (via `rtmlib`/ONNX) as a drop-in later. Tests use a `FakeEstimator`.
- **`SportModule` (Protocol).** Golf is the only implementation for now. The seam is justified because hockey is a confirmed next step, and it costs about one small protocol today against a painful refactor later.
- **`Coach` (Strategy).** `RuleCoach`, `ClaudeApiCoach`, and the Claude Code bundle import all produce the same `CoachingReport` schema, so the UI has one renderer.

## 4. Golf analysis

### Camera views (both supported, metrics depend on view)

The view is **detected automatically** unless the user picks one: shoulder and hip width at address, measured in shin lengths, is about 0.6–0.9 face-on and about 0.1–0.4 down the line.

- **Face-on:** sway/slide, head movement, shoulder and spine tilt, weight shift, lead-arm structure, hand position at impact.
- **Down-the-line (DTL):** posture/spine angle retention, early extension (hip depth vs. butt line), hand path and plane, trail elbow, head height.

Capture guidance is shown in the upload screen: tripod at hand height, the whole body plus club in frame, **slow-mo 120–240 fps** if possible. At 30 fps the downswing is only ~7 frames, and impact is a blur.

### Phases (P-system, P1–P10)

P1 Address · P2 Takeaway · P3 Lead arm parallel · P4 Top · P5 Lead arm parallel (down) · P6 Delivery · P7 Impact · P8 Release · P9 Trail arm parallel · P10 Finish

All phases come from the hands, because the club isn't tracked yet:

- **P1:** the last moment the hands are still before the top. "Still" is measured against the pose jitter at address, not against peak speed, so the slow first inches of the takeaway don't count as address.
- **P4:** the slowest frame near the hands' highest point, i.e. where they reverse direction. The hands often hover at the top for a few frames.
- **P7:** the frame in the downswing where the hands come closest to their address position.
- **P2 / P6 / P8 ("shaft parallel"):** the hands cross hip height.
- **P3 / P5:** the lead wrist crosses lead-shoulder height.
- **P9:** the trail wrist crosses trail-shoulder height.
- **P10:** the first frame where hand speed falls below 12% of its peak.

Each crossing takes the frame nearer the actual crossing, which halves timing error at 30 fps.

Tempo = backswing time ÷ downswing time (tour average ≈ 3:1).

**Auto-split:** a full swing is a burst of hand speed above 5 shin lengths per second, with the hands above the shoulders in the 1.6 s before it. Bursts closer than 2 s are merged.

### Measuring on real phone video

- **Scale:** the median shin (knee to ankle) length, converted to cm as 0.246 × height (175 cm assumed if the profile has no height, with lower confidence). The shin is close to vertical in both views, so it isn't foreshortened the way the torso is face-on.
- **Handheld camera:** every position is measured relative to the lead foot, which stays planted through impact. Camera drift then doesn't show up as head or hip movement; a test proves it.
- **Video:** uploads are re-encoded to H.264. HDR (iPhone HLG) is tone-mapped to SDR, the long side is capped at 1280 px, the frame rate is made constant, keyframes are spaced closely so frame-stepping is fast, and all metadata (including GPS) is stripped.
- **Slow-mo exported at normal speed** (`swing/analysis/time_scale.py`): sharing a 120 or 240 fps slo-mo usually renders a 30 or 60 fps file played 4× or 8× slower, with no metadata left to say so.
  - **How it's detected:** a full downswing takes about 0.2–0.45 s for virtually everyone. For 30 or 60 fps files, the clip is analyzed at its own rate and at 120, 240 and 480 fps. Each reading is scored on how human its downswing (≈0.3 s) and backswing (≈0.85 s) look.
  - **When it switches:** only when normal speed scores below 0.45, and the slo-mo reading scores at least 0.4 and is 0.25 better.
  - **2× is never auto-detected.** A 120 fps clip saved at 60 fps times out like a slow swinger filmed at a real 60 fps, so it's left to the user.
  - **What's stored:** `recording.slowmo_factor` (migration 002). Effective fps = the user's override, else file fps × factor. Playback and seeking always use the file's fps.
  - **Known limit:** iPhone exports often return to normal speed near the end of the clip. A swing crossing that point gets an impossible rhythm, so any swing whose backswing is shorter than its downswing, or whose timing is far from human, has its phase confidence lowered.

### Metric catalogue (v1)

| Metric | View | Phases | Notes |
|---|---|---|---|
| Tempo ratio, backswing/downswing time | any | P2–P4–P7 | ms + ratio |
| Head sway / lift / dip | any | P1→P4, P4→P7 | normalized by shoulder width |
| Pelvis sway (backswing) & slide (downswing) | face-on | P1→P4→P7 | |
| Shoulder tilt, spine side-bend | face-on | P4, P7 | |
| Lead elbow angle | face-on | P4 | "chicken wing" at P8 too |
| Hands vs. lead thigh at impact | face-on | P7 | shaft-lean proxy |
| Spine angle (forward bend) change | DTL | P1→P4→P7 | loss of posture |
| Hip depth vs. address butt line | DTL | P1→P7 | early extension |
| Hand path vs. backswing path | DTL | P4→P6 | over-the-top proxy |
| Trail elbow position | DTL | P4 | flying elbow |
| Shoulder–hip separation (rough, from 3D world landmarks) | any | P4 | low confidence; for trends only |
| Finish balance (pelvis/head stability) | any | P10 | |

Each metric has a documented "typical range" with a source note. These are **heuristics, not validated norms**, and the UI says so.

### Faults → drills (built in Phase 2)

A fault is data (`FaultDefinition` in `swing/sports/golf/faults.py`) with these fields:
- **Threshold rules on metrics:** any one firing means the fault is present, and the worst sets severity (mild, moderate or severe).
- **The phase** where it's easiest to see.
- **Camera views** it applies to.
- **Body regions** to highlight.
- **Guide lines** to draw.
- **Drills**, best first.
- **The misses it commonly causes.**
- **A priority (1–3)** for how upstream it usually is.

Onsets sit just outside each metric's typical range, and a test enforces that.

There are 17 golf faults: too upright or too bent at address, sway, head drifting back, collapsed lead arm, tempo out of rhythm, over the top, early extension, standing up out of posture, moving toward the ball, head dip, head lift, slide, weight staying back, head ahead at impact, not enough tilt at impact, and flip.

**Findings are derived, never stored.** `detect_faults(definitions, metrics, view)` is a pure function of a swing's stored metrics and runs on every read. Changing a threshold therefore can't leave stale diagnoses behind, and the report always reflects the latest ball-flight tag. Trends (Phase 4) compute findings per swing the same way.

`drills.toml` holds 25 drills. Each has steps, a feel cue, a success check, equipment, reps, and where it can be done (range, home, anywhere). The fault-to-drill mapping lives only on the faults; "drills for this fault" is derived from it. Claude (Phase 3) can recommend library drills by key **or** write a new one for this swing. New ones are labelled "Custom", and adding one to a golfer's drills stores a frozen copy.

**RuleCoach** (`swing/coaching/rules.py`) ranks findings by severity × confidence × (1 + 0.25 × priority). It multiplies that by 1.4 when the fault commonly causes the miss you tagged, and only confidently measured faults can become the priority. It returns a `CoachingReport`: a headline, the fix-first fault with its reasoning and evidence, up to 4 drills (2 for the priority, 1 each for the next faults), what's going well, and caveats (low fps, missing height, detected view, the thresholds being heuristics).

In the swing viewer, **"Show me"** on a fault:
- jumps to that fault's phase;
- puts glowing rings on the body regions involved, resolved for handedness;
- highlights every phase its evidence compares on the timeline;
- draws its guide lines from the address position, moved with the lead foot.

The guide lines are: head box, head line, hip lines, spine line, butt line, and the P2 hand checkpoint.

## 5. Claude in the loop

Both paths share one input bundle and one output schema.

### Input bundle

- Profile (handedness, handicap, typical miss, goals) and **shot outcome** for the swing if tagged (slice, hook, fat, thin, push, pull, good). Ball flight is the strongest clue for cause-vs-symptom.
- Metrics + confidence, rule-detected faults, phase timeline, tempo.
- **Annotated key frames** (P1, P2, P4, P6, P7, P8/P10) as JPEGs at ~768 px, with the skeleton and guide lines drawn on.
- Trend summary: the last N sessions' medians for key metrics, recurring faults, and drills in progress with how long.

### Output schema (`CoachingReport`)

- `summary`: two or three sentences.
- `priority_fix`: one fault with its root cause, the evidence (phase + frame + body part), and why it matters for *your* miss.
- `observations[]`: `{phase, frame, joints[], point:{x,y}?, finding, confidence}`. This is what lets the UI **point at** the exact spot on the frame.
- `secondary_issues[]`, `drills[]` (`{drill_key | new_drill, reps, feel_cue, success_check}`), `practice_plan`, and `film_next` (e.g. "add a DTL angle; can't judge plane from face-on").
- `caveats`: what the evidence couldn't support.

### Path A: in-app "Deep analysis"

`ClaudeApiCoach` calls the Messages API (Python `anthropic` SDK, `claude-opus-5-5`, adaptive thinking, high effort, streaming) with structured output in the schema above. The system prompt plus fault taxonomy plus drill library sit in a cached prefix, so repeat calls are cheaper. Server-side refusal fallback is on. Rough cost is **10–25¢ per swing**, shown before you click. Credentials come from `ANTHROPIC_API_KEY` or `ant auth login` and are never stored in the repo or DB.

### Path B: export to Claude Code

"Export for Claude" writes `data/exports/<swing_id>/` containing `bundle.json`, `frames/*.jpg` and a short README. In this repo, the `analyze-swing` skill tells Claude Code how to read the bundle, view the frames, consult the drill library and history, and write `analysis.json` in the **same schema**. The app picks it up through the **Import analysis** button or `swing import-analysis` and stores it as a report with `source = claude_code`. Use this path for longer back-and-forth ("why do I only slice with driver?") at no API cost.

Session-level analysis (e.g. "compare this month to last month") uses the same bundle format with several swings plus trend data.

### As built (Phase 3)

- **One contract, two authors.** `swing/coaching/deep.py` defines a strict JSON schema: no nulls, every field required, and fault keys, drill keys, phases and body regions as enums from the live catalogue. The in-app call gets it as structured output, and Claude Code gets it as `analysis.schema.json`. One validator (`to_report`) turns either into a `CoachingReport`. On failure it lists every problem, so Claude Code can fix its file and re-import.
- **Report shape.** The report gained:
  - a root cause;
  - observations, each tied to a phase and body regions, with an optional point (0–1 on that phase's key frame);
  - `rule_verdicts`, Claude's agree, disagree or unsure on each rule finding;
  - custom drills;
  - a practice plan and `film_next`.

  Rule reports leave these empty, and the UI renders both with one panel.
- **What Claude sees.** The facts carry no names, since they may go to Anthropic's API: profile context, phases with timing, every measurement with its typical range and confidence, the rule findings, and the last 12 swings of history. Seven annotated key frames (P1, P2, P4, P6, P7, P8, P10) go at 768 px, about 450 tokens each.
- **In-app call** (`claude_api.py`):
  - `claude-opus-5-5` at high effort with adaptive thinking;
  - streaming, with `max_tokens` 32k;
  - server-side refusal fallback (`fallbacks: "default"`);
  - the instructions cached as a stable system prompt, kept byte-identical between calls by sorted JSON.

  It runs on its own two-thread pool so it never blocks pose analysis, and the report row is `running`, then `done` or `failed`. Cost is computed from usage, roughly 10–25¢ a swing. Without credentials the endpoint returns 503 with setup instructions.
- **Claude Code loop.** The `analyze-swing` skill (`.claude/skills/analyze-swing/SKILL.md`) runs `swing export-bundle <id>`, reads `instructions.md` (the same method text) and the frames, writes `analysis.json`, then runs `swing import-analysis <id>`. These commands work on the database directly, so the server needn't be running.
- **Stable swings.** Re-analysis now updates a matching swing in place (same frames, at least 50% overlap) instead of deleting and re-inserting it. Swing ids, notes and stored Claude reports survive.

### Teach tapes

A phone-friendly MP4 per swing (`swing/render/teach_tape.py`), built from whichever report is selected:
1. **Title card:** golfer, date, club, view, and the one thing to fix.
2. **The swing at real speed.** Slo-mo exports are sped back up using the detected factor.
3. **A ¼-speed replay**, capped at 10 s.
4. **A freeze-frame at the priority phase:** the fault's body regions ringed, its guide lines, Claude's numbered markers, and a caption with the root cause and evidence.
5. **Up to two "also noticed" freezes** from Claude's other pinned observations.
6. **One card per drill:** steps, feel cue, reps.
7. **A next-session card.**

It's portrait at the source resolution and 30 fps H.264, about 30–50 s and 4–5 MB, so it plays inline in Messages and WhatsApp. Text is drawn with Pillow (Avenir Next on macOS). Files go to `data/exports/teach-tapes/`. "Show in Finder" selects the file, ready for AirDrop; downloads are confined to that folder.

### Progress over time (Phase 4)

- **Derived, like faults.** `swing/analysis/progress.py` is pure functions over a golfer's swing details: per-metric points and per-session medians, fault frequency per session (confident findings only), and ball-flight counts. All are per camera view, because the metrics differ by view.
- **What changed.** The latest session is compared with up to 40 earlier swings:
  - it needs at least 3 swings on each side;
  - a change counts when the medians differ by at least half a robust SD (1.4826 × MAD of the pooled deviations, floored at 5% of the typical range's width);
  - it's *better* when the median moved closer to the typical range and *worse* when it moved away;
  - movement inside the range is *steady*.
- **Drill tracking** (`drill_assignment` and `drill_practice`, migration 004):
  - Golfers add library drills, or custom drills from a Claude report (stored as a frozen copy).
  - A partial unique index stops the same library drill from being active twice.
  - Each drill shows its fault's metrics before vs since the start date, using the same comparison. With fewer than 3 swings since then it says how many more to film.
- **Compare.** Two swings are mapped onto a phase-normalized timeline: phases they share are anchors, and frames between them are interpolated. Scrubbing or ¼-speed playback keeps P4 next to P4 whatever the tempo or frame rate, alongside a measurement-by-measurement table.
- **Progress review.** Claude reads the progress summary with no names and no video:
  - session medians, changes and fault rates per view;
  - drills, with practice counts and effects;
  - goals.

  It returns trends, what's working and what isn't, one focus for the next two weeks, keep/start/stop decisions on drills, and a plan. It follows the swing-report pattern: one strict schema (`progress_review.py`), in-app or via the `review-progress` Claude Code skill (`swing export-progress` / `import-progress`), and the `progress_review` table. Its rows share code with `coaching_report` through a small base repository.
- **Charts** follow the dataviz method:
  - one series per small multiple (dots, plus a 2 px session-median line);
  - a neutral typical band and hairline grid;
  - a crosshair tooltip with arrow-key navigation and click-through to the swing;
  - a table view per chart;
  - the fault heatmap on a validated one-hue ordinal ramp (light and dark steps checked with the validator), labelled in every cell;
  - change verdicts shown as an icon plus a word, never colour alone.

## 6. Storage

SQLite (WAL mode, `STRICT` tables, foreign keys on, named `CHECK` constraints, parameterized SQL only) behind repository classes, with numbered `.sql` migrations tracked in `PRAGMA user_version`. Big arrays and media live on disk, written with temp file + fsync + `os.replace` for crash atomicity.

One upload is a **recording**. Analysis finds one or more **swings** in it, each a frame range of the recording. The pose track and the playable video are stored once per recording.

Built in Phase 1 (`swing/storage/migrations/001_initial.sql`):

```
profile(id PK, name UNIQUE, handedness CHECK, height_cm CHECK, handicap CHECK,
        typical_miss, goals, created_at)
practice_session(id PK, profile_id FK CASCADE, sport CHECK, started_at, location, notes)
recording(id PK, session_id FK CASCADE, camera_view NULL until detected, view_detected,
          club, fps_override, original_name, status CHECK, error, fps, frame_count,
          width, height, created_at, analyzed_at)
swing(id PK, recording_id FK CASCADE, swing_index, start_frame, end_frame,
      phase_confidence, shot_outcome CHECK, feel_note)
phase_marker(swing_id FK, phase, frame_index, PK(swing_id, phase))
metric_value(swing_id FK, metric_key, value, confidence, PK(swing_id, metric_key))
```

Metric units and labels live in code (`MetricDefinition`), not in rows. Added in later phases:

```
coaching_report(id PK, swing_id FK NULL, session_id FK NULL,
                source CHECK IN ('rules','claude_api','claude_code'), model, cost_usd,
                payload_json, created_at, CHECK (swing_id IS NOT NULL OR session_id IS NOT NULL))
drill_assignment(id PK, profile_id FK CASCADE, drill_key | custom_json, fault_key, report_id FK NULL,
                 status CHECK IN ('active','done','dropped'), note, assigned_at, closed_at,
                 UNIQUE (profile_id, drill_key) WHERE status = 'active')
drill_practice(id PK, assignment_id FK CASCADE, practiced_at, note)
progress_review(id PK, profile_id FK CASCADE, source CHECK, status CHECK IN ('running','done','failed'),
                error, model, payload_json, input_tokens, output_tokens, cost_usd, created_at, finished_at)
```

Indexes follow the access patterns: `practice_session(profile_id, started_at)` for history lists, `recording(status)` for the worker, and `metric_value(metric_key, swing_id)` for trend charts.

Media layout: `data/media/recordings/<recording_id>/{original.<ext>, video.mp4, pose.npz}`. The raw pose track is stored; smoothing is cheap and runs again on load, so it can change later without re-running the model.

Address (P1) detection requires the hands to be both still and low (below mid-torso), so a pause at the top isn't mistaken for address. Pose jitter is estimated from the stillest 20% of pre-swing frames, so clips that start just before the takeaway still work.

**Recording life cycle:** `pending → processing → analyzed | failed`. Retry or re-analyze goes `failed | analyzed → pending`. Claiming a recording is one conditional `UPDATE` (atomic check-then-act). Anything still `processing` at startup was interrupted and goes back to `pending`. One worker thread drains a `queue.Queue` and owns the pose model, which is not shared across threads. The UI polls status and progress.

## 7. UI

As built, the routes are:

| Route | Page |
|---|---|
| `/` | **Golfers**: pick or create one. |
| `/profiles/:id` | **Golfer**: sessions, recent swings, a link to Progress. |
| `/sessions/:id` | **Session**: drag in clips, set camera view and club, watch analysis progress, override the frame rate. |
| `/swings/:id` | **Swing viewer**: video with skeleton, hand path and address ghost; phase timeline (click to jump); frame stepping and slow playback; the coaching panel (rules or a Claude report, with "Show me" on every finding); measurements; ball-flight and feel tags; teach tapes. |
| `/profiles/:id/progress` | **Progress**: what changed, trend charts, fault heatmap, ball flight, My drills, Coach's review. |
| `/compare/:a/:b` | **Compare**: two swings side by side, synced by phase. |
| `/drills` | **Drill library**: browse by fault, add to a golfer's drills. |

## 8. Stack

Python 3.12 managed with `uv`: FastAPI, uvicorn, mediapipe, opencv-python, numpy, anthropic, pytest. Video I/O: imageio-ffmpeg (a bundled ffmpeg) and Pillow for text on frames. Frontend: Vite, React, TypeScript and React Router, with hand-written SVG charts rather than a chart library. Drills use `tomllib` from the standard library, so there's no YAML dependency. That's a short dependency list on purpose.

## 9. Testing

- Pure pipeline tests use synthetic `PoseTrack`s (a scripted hand arc, a known sway) and check phase detection, metrics, mirroring for left-handers, and fault rules.
- Repository tests run against a temporary SQLite file and check constraints (a bad handedness is rejected; deleting a session cascades as designed).
- `ClaudeApiCoach` is tested with a fake client. A schema round-trip test confirms that Path A and Path B output parse to the same `CoachingReport`.
- API tests run the real FastAPI app, SQLite, ffmpeg and job worker end to end, with a fake pose estimator that replays a synthetic track.
- CI (GitHub Actions) runs ruff, pytest, the TypeScript typecheck and the production build on every pull request, with no API key, so the suite proves the app works without Claude.
- Not built yet: a small golden set of real, consented clips as regression snapshots for metrics (snapshots, not hard asserts on exact values).

## 10. Risks, limits, privacy

- **Accuracy:** MediaPipe is weakest exactly where golf matters most: impact blur, hands overlapping, and depth. Mitigations are high-fps capture, zero-phase Gaussian smoothing, confidence gating, and a swappable estimator. RTMPose and club-shaft detection are on the roadmap.
- **Heuristic thresholds:** the "typical ranges" are not validated against pro data, and the UI labels them that way.
- **Bias:** pose models vary with clothing, body type, lighting and skin tone. Every number shows its confidence; manual phase correction is on the roadmap.
- **Privacy:** video is personal and biometric-adjacent. Everything stays local (server binds to `127.0.0.1`, `data/` is gitignored). Frames go to Anthropic only when you click Deep analysis, and the app says so. Profiles for other people require their consent.

## 11. Roadmap

| Phase | Delivers |
|---|---|
| **1. Foundation** ✅ | Scaffold, domain types, MediaPipe estimator, golf phases P1–P10, auto-split, auto camera view, 21 metrics (both views), SQLite + profiles + sessions, job queue, UI: profiles, upload, swing viewer (skeleton, hand path, address ghost, phase timeline, metric → phase jump), shot-outcome tagging |
| **2. Diagnosis** ✅ | 17 fault rules, 25-drill library + drill library page, RuleCoach report (fix first, drills, strengths, caveats), "Show me" joint highlighting, guide lines, change camera angle + re-analyze (notes carried over) |
| **3. Claude loop** ✅ | Annotated key frames, in-app Deep analysis (needs an API key), export bundle + `analyze-swing` skill + import, report viewer with on-frame markers and rule verdicts, teach tapes |
| **4. History & trends** ✅ | Progress page (what changed, trend small multiples, fault-frequency heatmap, ball flight), drill tracking with before/after effect, phase-synced compare, Claude progress review |
| **5. Accuracy** | RTMPose option, club detection, manual phase correction, calibration |
| **6. Hockey** | Hockey `SportModule`: shot phases, metrics, faults, drills |

## 12. Open questions

- **Validating the thresholds.** The typical ranges are heuristics. A set of swings with phases and faults labelled by a coach would let the thresholds be tuned and the detector's accuracy measured, instead of argued.
- **Personal baselines.** After a few weeks of a golfer's swings, their own median and spread may be a better reference than generic ranges. The progress page already computes both; the fault rules don't use them yet.
- **Club tracking.** Phases come from the hands because the club isn't tracked. Detecting the shaft would sharpen P2, P6 and P8 and allow club-path metrics.

Settled along the way: both camera views are supported and detected automatically; one clip can hold many swings (auto-split); slow-motion clips exported at normal speed are detected from the swing's timing.
