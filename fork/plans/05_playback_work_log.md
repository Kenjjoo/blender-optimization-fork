# Playback work log

A running record of the playback changes: what was tried, how it was built, how it was tested,
what the numbers were, and what was dropped and why. Newest entries at the bottom.

Conventions:

- Every change has an option name. Start Blender with `BLENDER_FORK_DISABLE=<name>` (or `all`)
  to get the stock code path. See `fork/README.md`.
- "Stock" is the untouched build kept in `..\builds\stock_5.3.1_d76c863`.
- Tests live in `fork/tests/`. Benchmarks and behaviour tests run in background mode
  (`blender -b`, no window). Tests that need the event loop run with a minimized window.
- Benchmarks use synthetic scenes. They show that a cost exists and that a change removes it.
  They do not predict the gain on a real character; that has to be measured on real scenes.

## Entry 1: autosave waits for playback (`autosave_skip_playback`)

- Survey item: `03_playback_survey.md` T8.
- Change: `windowmanager/intern/wm_files.cc`, `wm_autosave_timer`. While playback runs, the
  autosave timer re-checks once per second and saves when playback stops, or after one extra
  autosave interval at the latest.
- Test: `fork/tests/test_autosave_playback.py` (minimized window).

| | Autosave during playback | Autosave after stopping |
|---|---|---|
| Option on | no | yes |
| Option off (stock behaviour) | yes | yes |

## Entry 2: "Frame Dropping" signed lag: dropped

- Survey item: T2. The claim was that Frame Dropping skips frames even when the PC keeps up.
- A signed-lag change was built and measured with `fork/tests/test_frame_drop.py`: 0 skipped
  frames in 30 s with and without the change, also with a random 0–25 ms load per frame.
- Why the claim was wrong: the playback timer runs on a fixed grid, so the stock lag counter
  equals the real lateness and only skips when a frame is a full frame late.
- Result: reverted, not in the source. The test script is kept.
- Side finding: several minimized Blender windows running at once are throttled to a few
  frames per second. Timing tests must run one at a time.

## Entry 3: driver un-share only where needed (`driver_unshare_only_shared`)

- Survey item: `02_optimization_candidates.md` B4.
- Change: `depsgraph/intern/builder/deg_builder_nodes.cc` collects the indices of the drivers
  that may write to shared data; `blenkernel/intern/anim_sys.cc` gets
  `BKE_animsys_eval_driver_unshare_indices`, which only processes those.
- Test and benchmark: `fork/tests/bench_driver_unshare.py` (background mode). 500 bones, 3,000
  pose-bone drivers, median per frame over 300 frames.

| Test rig | Stock | Option off | Option on |
|---|---|---|---|
| 3,000 bone drivers + 1 object-level driver | 1.68 ms | 1.67 ms | 0.66 ms |
| 3,000 bone drivers only (control) | 0.66 ms | 0.68 ms | 0.66 ms |

Driven values (evaluated and original) hash identically in all three.

## Entry 4: skip animation that is constant over time (`skip_constant_animation`)

- Survey item: `03_playback_survey.md` P1, variant (b).
- Problem, measured first (`fork/tests/bench_idle_playback.py`): a rig whose Action has two
  identical keys costs as much per frame as one that really moves, because the frame change
  re-runs the object's animation, all its drivers, the whole pose and every skinned mesh.
- Change, all inside the dependency graph:
  - New `depsgraph/intern/eval/deg_eval_fork.cc`: decides whether the time tag of an Action
    can be skipped on a frame change.
  - `node/deg_node_time.cc`: the time source asks that function before tagging an Action.
  - `node/deg_node_id.hh`: two runtime fields per ID node.
  - `depsgraph_tag.cc`, `eval/deg_eval_copy_on_write.cc`, `builder/deg_builder_nodes.cc`:
    keep those fields up to date.
- The time tag of an Action is skipped only when all of these hold:
  1. Every F-curve in the Action is constant: no F-modifiers, only Constant/Linear/Bezier
     keys, and every key and both of its handles have bit-identical values. Anything else
     (elastic or bounce keys, uneven handles, baked samples that differ) counts as moving.
  2. Every user of the Action uses it as a plain active Action with no NLA tracks. With NLA
     the result depends on time even for a constant Action (strip ranges, influence).
  3. No user was tagged or re-copied since its animation last ran. This keeps the stock
     behaviour where a manually changed, un-keyed property snaps back on the next frame
     change.
- The "is constant" answer is cached per Action and thrown away whenever the Action is tagged
  or its evaluated copy is refreshed, which is what happens on any key edit.
- Bug found and fixed during testing: when every time-dependent node was skipped, nothing was
  evaluated and Blender's "time changed" flag was never cleared, so the next unrelated update
  was treated as a frame change. The flag is now cleared when anything was skipped.
- Behaviour test: `fork/tests/test_constant_animation.py` (background mode), 185 recorded
  value lines over ten scenarios: manual edit without a key, editing a key to moving and back,
  inserting a key, time-dependent and bone-reading drivers on the same rig, elastic keys,
  uneven Bezier handles, an F-modifier, an NLA strip with animated influence, a frame-change
  handler that overwrites the animated property, and an object-level edit. The output is
  byte-for-byte identical for stock, option off and option on.
- Benchmark (`bench_idle_playback.py`, 300 bones, 1,794 time-independent drivers, 150k-vertex
  skinned mesh, median per frame, background mode so drawing is not included):

| Case | Option off | Option on |
|---|---|---|
| No animation | 0.001 ms | 0.001 ms |
| One bone with two identical keys | 0.567 ms | 0.001 ms |
| One bone really moving | 0.564 ms | 0.554 ms |

- Limits, stated plainly:
  - It helps only when the whole Action is constant. One moving curve anywhere in the Action
    and everything is evaluated as before. A "barely moving" character is still moving.
  - The larger version (survey P1 variant c: every step reports "output unchanged" so later
    steps are skipped) is not done.
  - In a viewport the saving should be larger than in this benchmark, because a skipped
    evaluation also avoids rebuilding the mesh's GPU buffers. Not measured yet.
