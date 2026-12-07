---
name: review-progress
description: Review a golfer's progress across practice sessions in the Swing Analyzers app (trends, fault frequency, whether their drills are working) and save the review into the app. Use when the user asks how they're progressing, whether their drills are working, what to focus on next, or for a progress or practice review, or types /review-progress.
---

# Review a golfer's progress

Work from the repository root. These commands read the app's database directly, so the server doesn't need to be running.

1. **Find the golfer:** `uv run python -m swing golfers`. Use the id of the golfer the user means. If there's only one, use it.

2. **Export:** `uv run python -m swing export-progress <profile_id>`. This prints the folder and its files.

3. **Read `instructions.md`** (the review method and catalogues) and **`progress.json`**:
   - per-session metric medians with typical ranges;
   - a computed latest-vs-earlier comparison that's already robust to swing-to-swing noise;
   - fault frequency per session and ball flight;
   - drills, with practice counts and before/after effects;
   - the golfer's goals.

4. **Write `review.json`** in that folder, matching `review.schema.json` exactly:
   - every field present, no extras;
   - `focus_next.fault_key` from the catalogue, or "";
   - every `drills[].drill_key` from the library.

   Be honest about weak evidence: one session, few swings, or no swings since a drill started.

5. **Import:** `uv run python -m swing import-progress <profile_id>`. If it lists problems, fix the file and import again.

6. **Tell the user** the headline, the one focus for the next two weeks, and the drill decisions, in a few sentences. Point them to the golfer's Progress page in the app, where the review is shown.

For a deeper look at one swing, use the analyze-swing skill instead.
