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

## Entry 5: cache each animation curve's target: measured, not implemented

- Survey item: `03_playback_survey.md` P2.
- Measured (`fork/tests/bench_fcurve_eval.py`, background mode): a rig with 500 bones and 3,000
  moving F-curves costs 1.76 ms per frame in total (animation plus pose evaluation). The
  repeated path resolution is only a part of that.
- Why it is not implemented: the cache would hold pointers into scene data from one frame to
  the next (pose channels, custom properties, modifiers, nodes). Blender has no single place
  that reports when such a pointer becomes invalid. Example: a Python script assigning
  `ob["prop"] = value` frees the old custom property and creates a new one without tagging
  anything. A stale cached pointer would be a crash, not a slowdown.
- A second idea, writing results directly instead of through the result map, would change the
  order in which properties are written. That can change results where properties interact,
  so it is not identical to stock.
- Decision: deferred. Worth revisiting only for a narrow, provably stable subset (for example
  transform channels of pose bones) and only if a profile of a real scene shows this step
  matters.

## Entry 6: node-group animation data does not make the modifier time dependent (`nodes_animation_not_time_dependent`)

- Survey item: `03_playback_survey.md` P4.
- Problem: a Geometry Nodes modifier is treated as time dependent as soon as its node group
  (or a nested group) has any animation data, drivers included. A time-dependent modifier is
  re-evaluated on every frame, and with it the object's whole modifier stack.
- Why that blanket rule is redundant: changes from animation data already reach the modifier
  through dependency graph relations. Actions and NLA: time → Action → node tree animation →
  node tree output → object geometry (`deg_builder_relations.cc`, "NTree Shading Parameters"
  and "NTree Animation -> Preprocess"). Drivers: driver → node tree output ("Drivers -> NTree
  Output"). Nested groups pass their output on to the parent tree.
- Change: `nodes/NOD_dependencies.hh` and `nodes/intern/dependencies.cc` track a second flag,
  `time_dependent_besides_animation_data`, which is set for every other reason (Scene Time,
  Simulation, animated images, frame-driven inputs, ...). `modifiers/intern/MOD_nodes.cc`
  returns that flag from `depends_on_time` when the option is on. Bakes in animation mode
  still count as time dependent.
- Test and benchmark: `fork/tests/test_nodes_time_dependence.py` (background mode). A grid
  subdivided to 263,169 vertices by a node group with a driver on a node input; the driver
  reads a custom property and does not depend on time. Checked: geometry at several frames,
  after changing the driver's input without a frame change, after changing it before a frame
  change, and the same with an additional key-framed node input.

| Case (median per frame) | Stock | Option off | Option on |
|---|---|---|---|
| Driver only | 10.10 ms | 10.19 ms | 0.001 ms |
| Driver plus key-framed input (control) | 10.45 ms | 10.45 ms | 10.54 ms |

  Geometry hashes are identical in all three builds for every recorded step.
- Limits: applies to Geometry Nodes modifiers only. Not checked: node groups used by the
  compositor or by "Deform Curves on Surface" style setups in real hair files; the logic is the
  same but real files should be compared once.

## Entry 7: frame timing log (diagnostic, `BLENDER_FORK_FRAME_LOG`)

- Purpose: survey items T1 (frame pacing) and B10 (GPU buffers rebuilt every frame) are large
  changes. Before building either, measure where a playback frame's time goes.
- Change: `blenlib/BLI_fork_frame_log.hh` and `intern/fork_frame_log.cc`. When the environment
  variable `BLENDER_FORK_FRAME_LOG` is set to a file path, time-stamped events are written:
  playback step begin and end of evaluation (`editors/screen/screen_ops.cc`), and for each
  window draw: begin, image acquired, drawn, presented (`windowmanager/intern/wm_draw.cc`).
  With the variable unset the calls do nothing. No behaviour change, so there is no option name.
- `fork/tests/analyze_frame_log.py` turns the log into: evaluate, acquire, draw, present and
  frame-to-frame interval (median, 95th percentile, max), the effective frame rate and jitter.
- How to use: see the header of `analyze_frame_log.py`.
- Test note: a **hidden** window still draws and presents; a **minimized** one does not
  (`wm_draw.cc` skips minimized windows). All viewport measurements below use a hidden window
  started with `--no-window-focus`. A hidden window may be treated differently by the display
  system and by GPU selection than a visible one, so these numbers should be confirmed once
  with a normal visible window.

### Synthetic viewport measurements (`fork/tests/test_viewport_playback.py`)

150k-vertex grid skinned to two bones, Solid shading, 24 fps, "Play Every Frame".

| Case | Evaluate | Draw | Wait for image | Frame rate reached |
|---|---|---|---|---|
| Empty factory scene (reference) | 0.02 ms | 0.8 ms | 0.0 ms | 24.0 fps |
| One bone moving, overlays on | 0.5 ms | 30 ms | 23–36 ms | 14–17 fps |
| One bone moving, overlays off | 0.5 ms | 2.6 ms | 50 ms | 17 fps |
| Constant keys, `skip_constant_animation` off (stock behaviour) | 0.5 ms | 29 ms | 50 ms | 12.8 fps |
| Constant keys, `skip_constant_animation` on | 0.01 ms | 0.7 ms | 0.0 ms | 24.2 fps |

What this shows:

- For one dense deforming mesh, computing the frame is cheap and almost all of the time is on
  the drawing side: rebuilding the mesh's GPU buffers each frame and waiting for the GPU.
- With overlays off the measured draw time drops, but the wait for the next image grows by
  about the same amount, so the total does not improve. The work moves, it does not disappear.
- Entry 4's change is worth much more in a viewport than its background benchmark showed: a
  character whose animation is constant goes from 12.8 fps to a steady 24 fps, because a
  skipped evaluation also skips the buffer rebuild.
- Frame pacing itself is fine when frames are cheap: 41.63 ms median interval, 0.4 ms standard
  deviation on the empty scene.

### Real scene measurements

File: a production scene supplied by the user, opened read-only (never saved; its checksum and
modification date were verified unchanged afterwards). Opened with `--enable-autoexec`.

Scene statistics (`fork/tests/bench_real_scene.py`): 284 objects, 217 meshes, 10 armatures,
1,259 pose bones, 17,468 shape keys, 40,518 drivers (none need Python), 2.9 million vertices,
24 fps, sync mode "Play Every Frame", 5 frame-change handlers from add-ons. Modifiers: 90
Armature, 31 Subdivision Surface, 16 Corrective Smooth, 10 Surface Deform, 6 Cloth,
3 Displace, 1 Collision, 1 Mesh Deform, 1 Decimate.

**Same result as stock.** Fingerprint of all object matrices, pose bone matrices and deformed
vertex positions (2.9 million vertices) on 6 frames, two runs each: identical for the stock
build, the fork with every option disabled, and the fork with every option enabled.

**Evaluation time per frame** (background mode, 48 frames, median; two runs each):

| Build | Run 1 | Run 2 |
|---|---|---|
| Stock | 40.3 ms | 32.6 ms |
| Fork, all options off | 42.3 ms | 32.4 ms |
| Fork, all options on | 37.1 ms | 32.9 ms |

Run-to-run variation is larger than any difference between the builds. **The fork's changes
so far do not make this scene measurably faster.** None of them matches what this scene does:
its Actions are not constant, it has no Geometry Nodes modifiers, and its drivers are not in
the pattern the un-share change targets.

**Where the 32 ms go** (`fork/tests/bench_real_scene_breakdown.py`: switch one kind of thing
off in memory and measure the difference):

| Part | Cost per frame | Share |
|---|---|---|
| Corrective Smooth (16 modifiers) | 13.9 ms | 43% |
| All other modifiers together (117) | about 1 ms | 3% |
| Drivers (40,518) | 2.9 ms | 9% |
| Shape keys (17,466) | 1.6 ms | 5% |
| Everything else: animation, 1,259 bones, constraints, object updates, add-on handlers | 12.8 ms | 40% |

**Viewport playback** (`fork/tests/play_real_scene.py`, hidden window, the file's own layout
with three 3D viewports in Solid shading, 30 s, fork with all options on):

| Step | Median | 95% |
|---|---|---|
| Evaluate | 34.5 ms | 44.4 ms |
| Draw | 24.1 ms | 30.8 ms |
| Wait for image | 0.0 ms | 0.0 ms |
| Present | 0.02 ms | 0.04 ms |
| Frame-to-frame interval | 59.5 ms | 78.6 ms |

Frame rate reached: 15.9 fps of 24. A frame needs about 59 ms and has 41.7 ms.

### Conclusions for the next steps

1. **Corrective Smooth is the first target** (survey B1). It is single-threaded and costs
   13.9 ms of the 32 ms evaluation on this scene. Making it use the cores, with identical
   results, is the largest single gain available here.
2. **Drawing is the second** (survey B10 and the number of open 3D viewports): 24 ms per
   frame. Reusing GPU buffers needs design work; closing or collapsing extra 3D viewports
   during playback is free.
3. **Frame pacing (T1) is not this scene's problem.** Waiting and presenting take almost no
   time; the frames are simply too expensive. Not implemented, and no longer a priority.
4. The remaining 12.8 ms ("everything else") needs a finer breakdown before choosing a target:
   bones and constraints, the five add-on frame-change handlers, and per-update overhead.
