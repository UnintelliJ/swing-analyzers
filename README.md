# Swing Analyzers

[![CI](https://github.com/UnintelliJ/swing-analyzers/actions/workflows/ci.yml/badge.svg)](https://github.com/UnintelliJ/swing-analyzers/actions/workflows/ci.yml)

Turn a phone video of a golf swing into swing phases, measurements, a fault diagnosis and a practice plan, all on your own computer. MediaPipe tracks the body, a rule-based coach flags faults offline, and Claude reads the measurements and annotated key frames to write a structured coaching report that the app renders like its own findings.

![One 7-iron swing in slow motion with the tracked skeleton and hand path, the ten swing positions lighting up in turn, and the main fault, over the top, appearing at delivery](docs/images/swing-overlay.gif)

One swing, rendered from the app's own pose overlay, with its main finding alongside. The app's screens are below.

![A down-the-line 7 iron at the top of the backswing, with the pose skeleton, phase timeline and Claude's coaching report](docs/images/swing-page.png)

## What it does

- **Finds and measures every swing.** Upload a clip and it splits out each swing, works out the camera angle, tracks the body, and divides each swing into the P1–P10 phases with tempo and position measurements.
- **Diagnoses faults offline.** A rule-based coach flags faults from the measurements and links each one to a library of 25 drills.
- **Asks Claude for the why.** Deep analysis returns the root cause, observations pinned to body parts on the key frames, a verdict on each rule finding, and a practice plan, for about 10–25¢ a swing. The same analysis also runs through Claude Code, with no API charges.
- **Tracks progress.** Trend charts by camera angle, fault frequency per session, drill tracking, and side-by-side comparison kept in step by swing phase.
- **Makes teach tapes.** A 30–50 s portrait video with the fix ringed on a freeze-frame, ready to send to a phone.

![Stepping through the ten swing phases, then opening Claude's report and jumping to the frame behind its main fix](docs/images/demo.gif)

## How it works

```mermaid
flowchart LR
  V[Video clip] --> N[Normalize<br/>ffmpeg]
  N --> P[Pose tracking<br/>MediaPipe]
  P --> S[Split into<br/>swings]
  S --> PH[Phases<br/>P1–P10]
  PH --> M[Metrics<br/>per camera view]
  M --> R[Rule coach<br/>faults + drills]
  M --> B[Evidence bundle<br/>metrics, key frames, history]
  R --> B
  B --> C1[Claude API<br/>structured output]
  B --> C2[Claude Code<br/>/analyze-swing]
  R --> CR[CoachingReport]
  C1 --> CR
  C2 --> CR
  CR --> UI[React UI]
```

## Design highlights

- **Functional core, imperative shell.** Pose → phases → metrics → faults is a chain of pure functions over immutable values. Video decoding, SQLite, the Claude API and the job queue sit at the edges, so the analysis is tested on synthetic swings with known timing.
- **One contract, two authors.** A strict JSON schema, with fault, drill, phase and body-region keys as enums from the live catalogue, goes to Claude as structured output and to Claude Code as a file to fill in. One validator turns either into a `CoachingReport`.
- **Interchangeable coaches.** The rule coach, the Claude API coach and the Claude Code import all produce the same report, so the UI has a single renderer.
- **Findings are derived, never stored.** Faults are recomputed from stored metrics on every read, so changing a threshold never leaves a stale diagnosis.
- **Confidence travels with every number.** Each measurement carries a confidence from landmark visibility. Low-confidence values are greyed out and never trigger a fault.
- **Cost-aware LLM calls.** The system prompt, fault taxonomy and drill library sit in a cached prompt prefix, and the estimated cost is shown before you click.

113 tests cover the analysis on synthetic swings, and the API tests run the real app, database, ffmpeg and worker with a fake pose model. CI runs ruff, the tests, the TypeScript typecheck and the production build on every pull request, without an API key.

## Limitations

- **Hands, not the club.** Phases and the over-the-top check come from the hands, because the club isn't tracked yet. Club path and face angle are out of reach for now.
- **One 2D camera.** Depth is MediaPipe's estimate, and pose tracking is weakest at impact, where the hands blur. Slow-mo helps a lot; 30 fps leaves about 7 frames for the downswing.
- **Heuristic thresholds.** The typical ranges and fault onsets are reasoned, not validated against labelled swings, and the coaching report says so.
- **No manual phase correction yet.** If a phase marker is off, the measurements that use it are too. Confidence is shown on every number for that reason.

## Stack

Python 3.12 · FastAPI · MediaPipe · OpenCV · SQLite · Anthropic Python SDK · React · TypeScript · Vite

Videos, pose data and the database live in `data/`, which is git-ignored. The full design, the roadmap (hockey is next) and the reasoning behind both are in [docs/DESIGN.md](docs/DESIGN.md).

## Setup

You need [uv](https://docs.astral.sh/uv/) (it installs the pinned Python 3.12 for you) and Node.js 22 or newer. Video decoding uses the ffmpeg binary bundled with the `imageio-ffmpeg` package, so there is nothing else to install. It's developed on macOS; CI runs the tests and the web build on Linux.

```bash
git clone https://github.com/UnintelliJ/swing-analyzers.git
cd swing-analyzers
uv sync
uv run python -m swing fetch-model      # downloads the MediaPipe pose model (~30 MB) into models/
npm --prefix web install
npm --prefix web run build
```

## Run

```bash
uv run python -m swing serve
```

Open http://127.0.0.1:8000. The server only listens on localhost, since the app has no login.

For frontend work, run the API as above and `npm --prefix web run dev` alongside it (http://localhost:5173, with `/api` proxied to the backend).

## Use

1. Create a golfer (handedness matters; height makes distances more accurate).
2. Start a session and upload videos. One clip can hold several swings; they're split automatically.
3. Open a swing. Click a measurement to jump to where it's taken, tag the ball flight, and add how it felt.

Filming: tripod at about hand height, whole body and club in frame, slow-mo (120–240 fps) if you can.

Slo-mo clips shared from Photos are usually re-saved at 30 fps and play 4× or 8× slower. The app detects that from how long the swing takes, and shows it as "120 fps (slow-mo 4× detected)". If it gets it wrong, use the video's **Frame rate…** menu on the session page. For the most accurate timing, export the unmodified original (on a Mac: Photos → File → Export → Export Unmodified Original), which keeps the real 120/240 fps.

## Claude analysis

The rule-based coach works offline. For a deeper read (root cause, observations pinned on the frames, a second opinion on each rule finding, a practice plan), ask Claude. There are two ways:

- **In the app:** Coaching tab → *Deep analysis with Claude* (about 10–25¢ a swing). It needs an Anthropic API key: run `ant auth login`, or set `ANTHROPIC_API_KEY` in the terminal you start the app from.
- **In Claude Code, no API charges:** Coaching tab → *Analyze in Claude Code* shows a command. Run it in Claude Code in this project:

  ```
  /analyze-swing 29
  ```

  Claude Code looks at the key frames and your history, writes the analysis, and imports it. It shows up as a "Claude Code" report on that swing. `uv run python -m swing recent` lists swing ids.

Everything else stays on your computer. Asking Claude is the one step that leaves it: the in-app call sends the key frames and the measurements, with no names, to the Anthropic API, and Claude Code reads the same bundle from `data/exports/`.

<table>
  <tr>
    <td width="50%"><img src="docs/images/coaching.png" alt="Claude's report: the main fix, its root cause, and observations pinned to swing phases with a confidence for each"></td>
    <td width="50%" valign="top"><img src="docs/images/rule-checks.png" alt="Claude agreeing, disagreeing or unsure about each rule-based finding, with its reasoning"></td>
  </tr>
  <tr>
    <td>The fix, its root cause, and what Claude saw on each key frame</td>
    <td>Claude's second opinion on every rule-based finding</td>
  </tr>
</table>

## Progress

Each golfer's **Progress** page, opened from the golfer page, shows four things:
- what changed in your latest session compared with earlier ones (only changes bigger than your normal swing-to-swing variation);
- a trend chart per measurement, by camera angle;
- how often each fault shows up per session;
- your ball-flight tags.

**My drills** tracks the drills you're working on: add them from any swing's coaching, or from the library. For each one, it shows whether its fault's numbers have moved since you started. **Coach's review** asks Claude, in the app or with `/review-progress` in Claude Code, what's working and what to focus on for the next two weeks.

On any swing, **Compare with…** puts two swings side by side, kept in step by swing phase.

![The Progress page: what changed in the latest session, and tempo trends across sessions](docs/images/progress.png)

## Teach tapes

Under any swing, **Make teach tape** renders a 30–50 s portrait video from the selected report:
1. the swing at real speed, then in slow motion;
2. a freeze-frame on what to fix, with the body parts ringed and guide lines drawn;
3. the drills;
4. a plan for the next session.

**Show in Finder** selects the file so you can AirDrop it to your phone or drag it into Messages. For a friend, upload their clip under their own golfer profile and send them their tape.

## Tests

```bash
uv run ruff check .
uv run pytest
npm --prefix web run typecheck
```

Analysis is tested against scripted swings with known timing (`tests/synthetic.py`). The API tests run the real app, database, ffmpeg and worker with a fake pose model.

## Layout

```
swing/            Python package
  domain/         value types: joints, pose tracks, phases, metrics, records
  pose/           video normalization, MediaPipe adapter, smoothing
  sports/golf/    phase detection, auto-split, metrics, camera-view detection
  analysis/       the per-recording pipeline
  storage/        SQLite schema + repositories, media files
  jobs/           background worker
  api/            FastAPI routes and JSON schemas
  services.py     use cases the API calls
web/              React + TypeScript UI (Vite)
tests/
docs/DESIGN.md
```

Debug a single clip without the web app:

```bash
uv run python -m swing analyze path/to/clip.mov --handedness right
```

### macOS note

The package lives at the repo root and is run with `python -m swing` rather than through an editable install. On some Macs, files inside `.venv` get the macOS "hidden" flag, and Python 3.12 skips hidden `.pth` files, which breaks editable installs. Running from the repo root sidesteps that everywhere.

## License

[MIT](LICENSE)
