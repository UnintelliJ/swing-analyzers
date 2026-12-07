---
name: analyze-swing
description: Deep-analyze a golf swing stored in the Swing Analyzers app and save the coaching report back into the app. Use when the user asks to analyze, review, diagnose or coach a swing (by swing id, "my latest swing", or a golfer's name), or types /analyze-swing. The app's own rule-based coach can't tell cause from symptom; this skill is where Claude looks at the actual key frames and the golfer's history.
---

# Analyze a swing

Work from the repository root. These commands read the app's database directly, so the web server doesn't need to be running.

1. **Find the swing.** If the user gave an id, use it. Otherwise list recent swings and pick the one they mean:
   `uv run python -m swing recent`

2. **Export the bundle:**
   `uv run python -m swing export-bundle <swing_id>`
   This prints the folder and the paths of every file in it.

3. **Read the instructions first.** `instructions.md` is the coaching method and the fault and drill catalogues, the same text the in-app analysis uses. Follow it exactly. Then read `bundle.json` for the swing's facts: measurements with typical ranges and confidence, rule-based findings, ball flight and feel if tagged, and recent history.

4. **Look at every key frame** in `frames/` (P1 address through P10 finish) with the Read tool, in phase order. Each frame has the skeleton drawn on (lead side green, trail side blue) and the hand path. Base your diagnosis on what you see, not only on the numbers, and check each rule finding against the frames.

5. **Write `analysis.json`** in the bundle folder. It must match `analysis.schema.json` exactly:
   - every field present, no extra fields;
   - an empty string means "none";
   - observation points are 0–1 on that phase's frame, with `has_point` true; otherwise `has_point` is false and x = y = 0;
   - library drills by `drill_key`, with name set to the library name and `steps` an empty list;
   - custom drills use an empty `drill_key` and need steps.

6. **Import it:**
   `uv run python -m swing import-analysis <swing_id>`
   If it reports problems, fix `analysis.json` and import again.

7. **Tell the user** the headline, the priority and why, and the first drill, in a few sentences. Then point them to the swing in the app: Coaching tab → the "Claude Code" report. "Show me" there marks your observation points on the video, and the swing's Export menu can turn the report into a teach tape.

Only state what the frames and numbers support. Put uncertainty in `caveats`, and use `film_next` to ask for the camera angle you'd need.
