# Work log

A running record of the fork's work: what was tried, how it was built, how it was tested,
what the numbers were, and what was dropped and why. Newest entries at the bottom; earlier
entries are not rewritten, so an old entry can describe a state that later entries changed.
The file name says "playback" because that is where the work started; it covers all of it.

Conventions:

- Every change has a switch name. Start Blender with `BLENDER_FORK_DISABLE=<name>` (or `all`)
  to get the stock code path. The names are listed in `fork/README.md`.
- "Stock" is unmodified Blender built from the same commit with the same compiler. Up to entry
  26 that is the Microsoft-compiler build kept in `..\builds\stock_5.3.1_d76c863`; from entry 27
  on, the Clang build of 5.3.1 in `..\build_stock_5.3.1_clang`.
- Builds: Microsoft's compiler up to entry 26 (and 0.1.0), Clang from entry 27 (0.1.1) on.
- Tests live in `fork/tests/` (overview: `fork/tests/README.md`). Benchmarks and behaviour
  tests run in background mode (`blender -b`, no window). Tests that need a window run on an
  invisible desktop through `fork/tests/run_on_hidden_desktop.ps1` (entries 7, 30); the first
  entries used a minimized window, which turned out not to draw.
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

## Entry 8: Corrective Smooth on multiple threads (`corrective_smooth_threaded`)

- Survey item: `02_optimization_candidates.md` B1. Chosen because the real-scene breakdown in
  entry 7 showed 16 Corrective Smooth modifiers costing 13.9 of 32 ms per frame.
- Why the stock modifier is single-threaded: its loops run over edges and face corners and add
  into the vertices they touch ("scatter"). Two threads could write the same vertex.
- Change (`modifiers/intern/MOD_correctivesmooth.cc`, namespace `fork_corrective_smooth`):
  compute the same sums per vertex ("gather"), so every vertex only writes its own data.
  - Smoothing: per vertex, loop over its edges in ascending edge order and add or subtract the
    edge direction, exactly as the stock edge loop does for that vertex. Each iteration reads
    the previous positions and writes into a second buffer, so it is one parallel loop.
  - Tangent spaces: computed per face in parallel; each face writes only its own corners.
  - Applying the deltas: per vertex, over its corners in ascending corner order.
  - Vertex-group weights and the "pin boundary" mask are computed per vertex in parallel.
- Why results are identical: for each vertex the same floating point operations run on the
  same values in the same order as in the stock code. The build targets a CPU baseline without
  fused multiply-add, so the compiler cannot merge operations differently in the two versions.
- Topology tables (vertex → edges, vertex → corners, boundary vertices) depend only on the
  mesh topology. They are cached, keyed on the implicit-sharing info and version of the
  topology arrays, held with weak references so a key cannot be reused by other data.
- Fallback to the stock code: when a face uses the same vertex twice (invalid mesh; the stock
  corner order then differs from ascending order), or when the option is off.
- Second step: one parallel pass per iteration instead of two, and chunks of 512 vertices, so
  small meshes still spread over many threads. On the scene's 18k-vertex body mesh (four
  modifiers at 20 iterations): 1.3 ms → 0.65 ms per modifier.
- Results on the real scene (background mode, median per frame, fingerprints identical to the
  stock build in every run): 31.9 ms → 23.5 ms → 21.0 ms after the second step.

## Entry 9: shape keys in one parallel loop (`shape_keys_single_parallel_loop`)

- Found with the per-object timing in entry 12: the body mesh (18k vertices, 117 active of 872
  keys) spent 1.4 ms in the shape key step. Stock starts one parallel loop per active key
  (`blenkernel/intern/key.cc`, `key_evaluate_relative_float3`); with many active keys on a
  small mesh, starting the loops costs more than the work.
- Change: collect the active keys, then one parallel loop over the vertices that applies every
  key, in blocks of 256 vertices so each key's data is still read sequentially. Every vertex
  receives the keys in the same order, so the result is identical.
- Result: 1.4 ms → 0.7 ms for that mesh's shape key step.

## Entry 10: evaluated mesh copies share custom properties (`eval_mesh_share_idprops`)

- Found by timing the body mesh's evaluation step by step: copying the mesh for the first
  modifier took 2.7–3.3 ms and releasing the previous copy 0.9 ms, on an 18k-vertex mesh.
  The mesh data itself is shared cheaply. The time went into duplicating the mesh's custom
  properties: the importer stores collections with about 1,800 entries on the mesh
  (`DazMorphFiles`, `DazBodyPart`, `DazDhdmFiles`), and Blender duplicates all of them for the
  temporary evaluated mesh on every frame and frees them again on the next.
- Change:
  - `BKE_lib_id.hh`: copy flag `LIB_ID_COPY_FORK_SHARE_IDPROPS`; `intern/lib_id.cc` then makes
    the copy point at the source's properties.
  - `BKE_mesh_types.hh`: `MeshRuntime::fork_idprops_borrowed`; `intern/mesh.cc` and
    `intern/lib_id_delete.cc` never free borrowed properties (both free orders are covered).
  - `intern/mesh_data_update.cc`: used only for the first copy of the input mesh in the leading
    deform modifiers, only during dependency graph evaluation, only when the input mesh is the
    one the dependency graph owns for that object.
- Why it is safe: the input mesh outlives the evaluated result (the result is released when
  the object is evaluated again, which always happens after the input was refreshed, or when
  the object's evaluated data is freed). A copy made from the evaluated mesh (`to_mesh`,
  `new_from_object`, `.copy()`) still gets its own properties.
- Known difference from stock: writing a custom property through an evaluated mesh, which
  Blender does not keep anyway, now also changes the value seen through the dependency graph's
  copy of that mesh until that copy is refreshed. Reads are unchanged.
- Test: `fork/tests/test_eval_mesh_idprops.py`: reading during playback, changing and
  adding/removing properties, `to_mesh`, `new_from_object`, copies, a constructive modifier,
  hiding the deform modifier, edit mode, two objects sharing a mesh, deleting an object,
  applying the modifier, replacing and removing the mesh, 100 more frames, scene reset. Output
  identical for stock, option off and option on; no crash and no new leak report.
- Result on the real scene: 20.6 ms → 17.9 ms per frame, fingerprints identical.

## Entry 11: broad identity test for entries 8 and 9

- `fork/tests/test_deform_identity.py` hashes the exact evaluated vertex positions of animated
  meshes over 232 case/frame combinations: shape keys (1, 5 and 40 keys, with vertex groups,
  relative keys, muted keys and keys at zero) on a grid, a UV sphere and a mesh with n-gons,
  triangles, loose edges and a loose vertex; Corrective Smooth in 15 configurations (both
  smoothing types, with and without vertex group, pin boundary, inverted group, only smooth,
  bind rest source, 0, 1 and 33 iterations) on a grid, the monkey and the mixed mesh; and a
  combined stack with a subdivision between two Corrective Smooth modifiers.
- Result: identical for the stock build (two runs), the fork with all options on (two runs)
  and the fork with all options off.
- One case had to be left out: Corrective Smooth on the UV sphere. There the **stock build
  itself** is not reproducible; two runs of the same stock binary differ by one unit in the
  last place on about 46 of 1,106 vertices. The fork differs from a stock run by the same
  amount on a similar number of vertices. An exact comparison is not possible for that mesh.

## Entry 12: more diagnostics

All are off unless an environment variable is set, and change no behaviour.

- Frame log (`BLENDER_FORK_FRAME_LOG`) now also records the phases of a frame change
  (`blenkernel/intern/scene.cc`), the stages of the dependency graph evaluation
  (`depsgraph/intern/depsgraph_eval.cc`, `eval/deg_eval.cc`), and the layout and draw time of
  every editor region (`windowmanager/intern/wm_draw.cc`; the value is space type × 100 +
  region type).
- Critical path (`BLENDER_FORK_CRITICAL_PATH=<file>` together with `--debug-depsgraph-time`):
  after each evaluation, the longest chain of dependent operations by time is appended to the
  file, grouped by data-block and component, plus the 25 slowest operations
  (`depsgraph/intern/eval/deg_eval_fork.cc`). This is the earliest an evaluation could finish
  with unlimited threads, and it is what limits a scene that stops scaling with more threads.
- `fork/tests/bench_real_scene_breakdown.py` now also measures add-on frame handlers and
  constraints. `fork/tests/play_real_scene.py` takes `nohandlers` to remove add-on frame
  handlers in memory for one run.
- `fork/scripts/build_unattended.bat` now reports failure when the log has compiler or CMake
  errors. Before, a failed build was reported as OK if an older `blender.exe` existed.

## Entry 13: where the real scene stands after entries 8 to 10

Same scene as entry 7, opened read-only.

**Evaluation per frame, background mode** (median; fingerprints identical to stock at every
step):

| State | Per frame |
|---|---|
| Stock, and fork with all options off | 31.9–32.6 ms |
| + Corrective Smooth on multiple threads | 23.5 ms |
| + one pass per iteration, smaller chunks | 21.0 ms |
| + shape keys in one parallel loop | about 20.6 ms |
| + evaluated mesh copies share custom properties | 17.9 ms |

**Viewport playback** (`fork/tests/play_real_scene.py`, hidden window, the file's own layout
with three 3D viewports, 30 s, "Play Every Frame", target 24 fps):

| | Evaluate | Draw | Frame-to-frame | Frame rate |
|---|---|---|---|---|
| Fork, all options off (stock behaviour) | 34.3 ms | 26.8 ms | 61.9 ms | 16.0 fps |
| Fork, all options on | 19.4 ms | 22.3 ms | 42.5 ms | 23.2 fps |
| Fork on, add-on frame handlers removed in memory | 16.7 ms | 11.5 ms | 41.6 ms | 24.0 fps |

**What the remaining time is:**

- Why evaluation stopped scaling beyond 8 threads: a chain of steps that must run one after
  another. Before the changes it was 14.4 ms (rig animation 3.0 ms, then the body mesh
  11.0 ms). Now it is 9.2 ms: rig animation 3.4 ms (3,500 to 4,200 F-curves per rig,
  evaluated on one thread), then the body mesh 5.5 ms.
- Per frame the scene evaluates 21,500 of its 56,700 operations.
- **Add-on frame handlers cost about 11 ms per frame in the viewport.** Five are registered
  (Auto-Rig Pro twice, Photographer, and two personal add-ons). Every frame the
  camera object, the camera data and the Scene are marked as changed, which matches
  Photographer's `update_render_camera`. That forces a second evaluation pass, a re-copy of
  the Scene, and a redraw of every editor: the Outliner alone takes 7.4 ms per frame to
  rebuild, plus the Properties editor and headers. With the handlers removed for a test run,
  drawing drops from 22.3 to 11.5 ms and the scene holds 24 fps with about 13 ms to spare.
- Drawing the three 3D viewports costs about 10 ms per frame together (3.2 ms each).
- One object, "(BS)_Proxy_Genesis 8 Female Mesh", has six modifiers that fail on every frame
  ("Vertices changed from 18291 to 410", "Bind vertex count mismatch"). They do nothing except
  log an error each frame; they need re-binding or removing in the file.

**Not done, in order of expected value:**

1. Rig animation: 3.4 ms on one thread per rig, on the critical chain (survey P2). The safe
   version of a speed-up is still open (see entry 5).
2. Redraw storm from property writes (survey G3): a handler writing any property redraws and
   rebuilds every editor. Changing that changes how often add-on panels are drawn, so it needs
   an add-on compatibility pass.
3. GPU buffer reuse (survey B10).

## Entry 14: which add-on frame handler costs the time

`fork/tests/play_real_scene.py ... without=<name>` removes one add-on's frame handlers in
memory for a run. Same scene and setup as entry 13, fork with all options on, 15 s each:

| Removed for the run | Evaluate | Draw | Frame rate |
|---|---|---|---|
| nothing (entry 13) | 19.4 ms | 22.3 ms | 23.2 fps |
| Photographer | 16.8 ms | 11.4 ms | 24.0 fps |
| Auto-Rig Pro | 19.2 ms | 22.1 ms | 23.3 fps |
| ARP rig tools | 19.4 ms | 22.5 ms | 23.0 fps |
| Personal add-on (frame handler A) | 19.7 ms | 22.6 ms | 22.9 fps |
| Personal add-on (frame handler B) | 19.6 ms | 23.1 ms | 22.6 fps |

Photographer's `update_render_camera` handler alone accounts for about 14 ms per frame in this
scene: it marks the camera and the Scene as changed on every frame, which forces a second
evaluation pass and a redraw of every editor, including a full Outliner rebuild. The other
four handlers make no measurable difference. With Photographer's handler out of the way a
frame takes about 28 ms of the 41.7 ms available.

## Entry 15: particle hair, first change: undeformed coordinates cache (`orco_subsurf_cache`)

### Test material

- **Real models:** five character files with particle hair, opened read-only with scripts
  disabled (`--disable-autoexec`) and never saved. The two heaviest were used: "Ashe" (27 hair
  systems on two emitters, the body with a Subdivision modifier before its hair) and "Tracer".
- **Synthetic:** `fork/tests/bench_particle_hair.py` builds a skinned, animated emitter with
  hair in five stack layouts.
- **Trigger:** `fork/tests/bench_hair_file.py` moves one bone a little before each
  measurement, which is what animation does. Tagging the emitter objects directly would also
  re-copy them inside Blender, which does not happen in playback and throws caches away.

### Two things learned about testing hair

- The initial distribution of a **newly created** hair system differs between two runs of the
  same stock build, even with a fixed seed. Tests therefore build each scene once, save it,
  and every later run loads that saved file.
- With that, stock is reproducible, and comparisons are done on raw values with
  `fork/tests/compare_float_dumps.py` (number of differing values and the largest difference).

### Where the time goes on the real model ("Ashe", one pose update, stock)

| Part | Time |
|---|---|
| Subdivision modifier on the body | 57 ms |
| Particle system modifiers (27 systems) | about 22 ms |
| Everything else | about 10 ms |

The Subdivision cost is caused by the hair. With the body's hair hidden in the viewport the
same update takes 14 ms, because Subdivision can then be done by the GPU.

Two reasons hair makes Subdivision expensive:

1. Hair needs undeformed coordinates, so Blender runs the Subdivision modifier **a second
   time** on an undeformed copy of the mesh, every update.
2. Subdivision is only done on the GPU when it is the last modifier, and the hair comes after.

### The change

Reason 1 is removed: the undeformed coordinates are kept on the object and reused while their
inputs are the same arrays and settings (topology, undeformed positions, creases, the
Subdivision settings, scene simplify). Vertex weight modifiers in between are passed through.
Any other shape-changing modifier in between, or any change to those inputs, makes the stack
use the stock code and record a fresh result.

Reason 2 stays. Doing it on the GPU while hair follows would change which data later
modifiers see, so it cannot be made identical.

Code: `blenkernel/intern/mesh_data_update.cc` (namespace `fork_orco`), one runtime-only field
on `ObjectRuntime`.

### Results

| | Stock | Fork |
|---|---|---|
| "Ashe": one pose update | 88.5 ms | 53.4 ms |
| Synthetic, Subdivision before hair | 44.9 ms | 35.8 ms |
| Synthetic, other layouts | unchanged | unchanged |
| "Tracer": one pose update | about 88 ms | about 88 ms (its cost is not hair) |

Values (emitter vertices and hair strands) are identical to the stock build on both real
models and on all synthetic layouts.

Behaviour test `fork/tests/test_orco_cache.py`: 76 recorded states over 22 kinds of change
(subdivision level, quality, boundary and type, base mesh edit, creases added, ignored and
changed, a vertex weight modifier and an unsupported modifier inserted before, a second
subdivision, hide and show, scene simplify, a shape key, twelve steady frames). Identical for
stock (two runs), fork on and fork off.

### What is left in the particle modifier itself ("Ashe", per update)

| Step | 25 small systems on the hair cap | 1 system on the body |
|---|---|---|
| Copying the emitter mesh | 0.3 ms | 0.1 ms |
| Converting it to the old triangle format | 1.2 ms | 1.9 ms |
| Copy of the undeformed mesh | – | 0.4 ms |
| Computing the strands | 13.1 ms | 4.7 ms |

So on this model the mesh copies are minor and the strand computation dominates, at roughly
0.5 ms per system even for systems with a single parent strand. That points at fixed
per-system overhead (set-up of vertex-group weights, force fields and worker tasks) more than
at the strands themselves. That is the next thing to measure.

## Entry 16: particle hair, second change: threaded subdivision (`subdiv_threaded_refine`)

### Where the time was

After entry 15 the largest single cost of a pose update on "Ashe" was the Subdivision Surface
modifier itself, about 29 ms of 53 ms. It runs on the CPU, because Blender can only subdivide
on the graphics card when Subdivision is the last modifier, and here the hair comes after it.

| Part of CPU Subdivision | Time |
|---|---|
| Recomputing all subdivided vertices from the coarse mesh ("refine") | about 13.5 ms, one thread |
| Building the output mesh from them | about 19 ms over all objects, already threaded |

### The change

The refine step now uses the multi-threaded evaluator that the OpenSubdiv library already
ships (`TbbEvaluator`). Each output vertex is still computed by the same formula from the same
inputs, only on several threads, so results are the same bit for bit. Sampling of individual
surface points is untouched.

Code: `intern/opensubdiv/internal/evaluator/eval_output_cpu_threaded.h` (new) and three lines
in `evaluator_impl.cc`.

### Results ("Ashe", one pose update)

| Build | Time |
|---|---|
| Stock 5.3.1 | 88.5 ms |
| Fork, entry 15 only | 53.4 ms |
| Fork, entry 15 and this change | 41.2 ms |

Values (emitter vertices and hair strands) identical to stock.

Production scene (no hair, 31 Subdivision modifiers): no measurable difference, 18.3 to 19.0 ms
per frame with the option on and 18.3 ms with it off over two runs each, which is within run
to run variation. Results identical. Subdivision is the last modifier there, so it mostly
does not run on the CPU.

### Tests

`fork/tests/test_subdiv_identity.py`: 5 meshes (grid, monkey, cube, torus, a mesh with n-gons,
triangles and loose edges) × 17 subdivision settings, each evaluated twice. The results are the
same for stock and fork. `test_orco_cache.py` and
`test_deform_identity.py` also still match stock.

One case was left out of the test at first, because the **stock** build gave a different
result for it between runs. Entry 18 found the reason (two loose edges sharing a vertex in the
test mesh, which stock computes from two threads at once). The test mesh was changed and the
case is included again: 170 results, all reproducible.

### Tried and dropped: running small hair systems without worker tasks

Entry 15 suggested fixed per-system overhead. Running systems with few strands directly,
without starting worker tasks, made child strands about 10 times slower (the children of even
a small system are numerous enough to need the workers). Reverted, not committed.

### Remaining cost on "Ashe" (41 ms per update)

| Part | Time |
|---|---|
| CPU Subdivision (now mostly building the output mesh) | about 17 ms |
| Hair on the body (1 system) | 7 to 9 ms: triangle conversion 1.9, parent strands 1.6, child strands 2.9 |
| Hair on the cap (25 systems) | about 13 ms |
| Everything else (rig, other modifiers) | remainder |

The other particle hair changes on the roadmap (undeformed copy only when needed, fewer
invalidations, cached vertex-group weights) each address well under 1 ms on this model. They
stay on the roadmap but are not expected to show a measurable gain here.

## Entry 17: particle hair, third change: shared face conversion (`particle_share_tessfaces`)

### Measured first: where the hair time goes on "Ashe"

Temporary timers around every step, steady state only (first load left out). All 27 hair
systems together, per pose update:

| Step | Time | Note |
|---|---|---|
| Child strands | 4.4 ms | real computation, already on all cores |
| Hair dynamics set-up | 4.6 ms | the 25 cap systems have Hair Dynamics on; about 0.18 ms each |
| Converting the emitter copy to the old face format | 3.1 ms | once per system |
| Freeing the previous emitter copies | 2.7 ms | mostly the large body mesh |
| Parent strands | 1.7 ms | |
| Child set-up (vertex-group and curve tables) | 1.4 ms | |
| Reallocating the child strand buffers | 0.5 ms | |
| Copying the emitter mesh | 0.7 ms | |
| Total particle modifiers | about 19 ms | |

So there is no single large item. The earlier guess (entry 15) of a fixed overhead from
worker tasks was wrong; the fixed cost per system is hair dynamics set-up plus mesh
preparation.

### The change

Each particle system modifier keeps its own copy of the emitter mesh and converts it to the
old face format. Particle system modifiers do not change the mesh, so systems that follow each
other in the stack receive the same mesh and positions and each computes the same conversion.
The fork copies the result from the previous system when it can prove the input is the same:
previous modifier is a particle system, evaluated in the same stack evaluation, from the same
mesh, with equal vertex positions. Otherwise the stock path runs.

The copy is private, not shared, because the particle code requests write access to this data
from several threads.

Code: `modifiers/intern/MOD_particlesystem.cc`, a per-evaluation marker in
`blenkernel/intern/mesh_data_update.cc`, two runtime-only fields on `MeshRuntime`.

### Results ("Ashe", per pose update)

| | Option off | Option on |
|---|---|---|
| Face conversion step | 3.1 ms | 2.0 ms |
| All particle modifiers | 19.8 ms | 18.1 ms |
| Whole update | about 41 ms | about 41 ms (the gain is smaller than run to run variation) |

A small gain. What remains of the conversion is the body mesh, whose first system still
converts it once.

Values identical to stock on "Ashe".

### Test

`fork/tests/test_particle_share_tessfaces.py`: four hair systems (parents only, interpolated
children, emitted from vertices, simple children) on one emitter with triangles, quads and
non-flat n-gons. 53 recorded states over 15 kinds of change: a deforming modifier between two
systems, a face-changing modifier between two systems, a system hidden and shown, Subdivision
before and between systems, armature moved after the systems, systems reordered, base mesh
edited, shape key, steady frames. Identical for stock (two runs), fork on and fork off.
`test_orco_cache.py` also still matches stock.

### What this says about the remaining hair items

- **Hair dynamics set-up (4.6 ms)**: belongs to the simulation code. Not touched; changing
  it safely needs its own investigation.
- **Face conversion and freeing for the body (about 4 ms)**: the body mesh comes out of
  Subdivision as a brand new mesh every update, so nothing can be kept between updates. If
  Subdivision reused its unchanged structure between updates (faces, edges, UV layout), this
  cost and most of Subdivision's own 17 ms could be avoided together. That is now the most
  valuable next step for this model.

## Entry 18: Subdivision keeps its unchanged structure between updates (`subdiv_reuse_structure`)

### Why

After entry 16, building the subdivided mesh was the largest cost left on "Ashe" (about
17 ms). During animation the mesh that reaches the Subdivision modifier differs from the
previous update only in its vertex positions. Everything else in the result (faces, edges, UV
maps, vertex groups, colours, other attributes) comes out the same every time, but was
computed again on every update. Some of that work also ran on a single thread.

Running Subdivision on the graphics card instead was considered and rejected: the part a
graphics card can do was already down to 1 to 2 ms after entry 16, the result would have to be
copied back for the hair, and the values would no longer match stock exactly.

### The change

The subdivision data that Blender already keeps per modifier now also remembers the previous
input mesh and, once the same input was seen twice in a row, the previous result.

- If the new input equals the remembered one in everything except vertex positions, the
  result is a copy of the remembered result (sharing its arrays, so nearly free) and only the
  positions are evaluated.
- "Equals" is exact: every array must match bit for bit, with a shortcut when both meshes
  share the same array. Settings, vertex-group names, materials and attribute names are
  compared too.
- One layer needs care: the per-corner "original space" data that particle hair requests
  depends on positions, so it is evaluated again together with the positions. Without this
  the reuse never took effect on the hair model (found by tracing which comparison failed).
- Custom normals, displacement (Multires) and any data type the comparison does not know make
  it fall back to the stock code.

Code: `blenkernel/intern/subdiv_mesh.cc` (namespace `fork_to_mesh`), one field on `Subdiv`.

### Results

| "Ashe", one pose update | Time |
|---|---|
| Stock 5.3.1 | about 89 ms |
| Fork, this option off | about 42 ms |
| Fork, this option on | about 30 ms |

Three runs each: 41.6, 42.8, 44.2 ms off; 29.5, 29.6, 30.5 ms on. Values identical to stock.

Production scene: no measurable difference (18.5 to 20.4 ms on, 19.3 to 19.9 ms off), results
identical. Its Subdivision modifiers are mostly last in the stack and do not run on the CPU.

### Tests

`fork/tests/test_subdiv_reuse.py`: three meshes (monkey, grid, a mesh with n-gons, triangles,
loose edges and a loose vertex), each animated with a shape key so positions change every
frame. 33 kinds of change, one at a time, each followed by several frames: UVs edited, UV map
added and removed, weights edited, group removed and renamed, colours, point, face and edge
attributes, material indices and materials, smooth flags, creases added and edited, level, UV
smoothing, boundary smoothing, simple subdivision, optimal display, limit surface, a weight
modifier and a face-changing modifier before the Subdivision, two Subdivisions, base mesh
edited, hide and show. After every evaluation the whole evaluated mesh is hashed (positions,
edges, faces, UVs, vertex groups, colours, materials, attributes). 404 results, identical for
stock (four runs), fork on (two runs) and fork off.

Also still identical to stock: `test_subdiv_identity.py`, `test_orco_cache.py`,
`test_particle_share_tessfaces.py`, `test_deform_identity.py`.

### A stock behaviour found on the way

On a mesh where two loose edges share a vertex, stock Blender computes that vertex from two
threads at once, and now and then one evaluation gives a different result. This made single
lines of the tests differ between two runs of the same stock build. The test meshes now use
loose edges that do not touch, and all results are reproducible. Two Subdivision modifiers in
a row on a mesh with triangles or n-gons are also not reproducible in stock; that step is
only run on the all-quad mesh. `fork/tests/compare_result_lines.py` compares several stock
runs with several fork runs and lists any line stock does not reproduce.

### What is left on "Ashe" (about 30 ms)

Hair about 18 ms (measured, entry 17 has the breakdown). The rest is Subdivision, the rig and
the other modifiers; that split has not been measured again after this change.

### Viewport playback

`fork/tests/play_hair_file.py` on "Ashe", on an invisible desktop: the file has no animation, so
twelve bones are keyframed in memory; one 3D viewport of 4229×1263 in Solid shading, "Play
Every Frame", 25 seconds, no add-ons. The file's frame rate is 30 fps.

| | Evaluate | Draw | Frame to frame | Frame rate |
|---|---|---|---|---|
| All fork options off (stock behaviour) | 91.5 ms | 7.1 ms | 99.5 ms | 9.9 fps |
| All on except `subdiv_reuse_structure` | 41.6 ms | 7.1 ms | 49.7 ms | 19.8 fps |
| All on | 27.1 ms | 6.7 ms | 34.9 ms | 28.2 fps |

The background figures carry over to the viewport, and the hair character now plays above
24 fps. Not compared here: the picture itself (the evaluated values were compared in the tests
above, not screenshots).

## Entry 19: Blender issue #166866 (Light Linking and memory use): already fixed in the base

**The report** (filed against 5.3.0, build `02f0899d78e3` of 2026-11-09): assigning a
collection with a rigged character and about 60 hidden outfit meshes as a Light Linking
receiver collection makes memory climb until it is full. Worked in 4.5.1, and does not happen
in a 5.4 alpha build.

**The fix is already in this fork.** The report itself was closed without a linked change, but
the cause is Blender commit `e89f45eee22`, "Fix #166289: Cycles: do not require derivatives for
unused shaders". Cycles loaded the image textures of materials that nothing visible uses.
Light Linking adds the hidden objects of a receiver collection to the scene data, and with
them their materials, so all their textures were loaded. The file from the report has 459
images. That commit went into Blender's main branch (5.4) first and into the 5.3 release
branch on 2026-11-24. The reported 5.3.0 build does not contain it; the 5.3.1 base of this
fork (`d76c863`) does. Nothing had to be backported.

**Checked on the file from the report**, opened read-only, on the stock 5.3.1 build, in a
window on an invisible desktop (`fork/tests/test_light_linking_file.py`: adds a light in
memory, assigns the character's collection of 112 objects as its receiver collection, records
memory for 40 seconds, quits at a memory limit):

| Viewport | Memory before | 40 s after assigning |
|---|---|---|
| Solid | 2636 MB | 2636 MB |
| Cycles rendered | 8485 MB (same without assigning) | 8528 MB |

Memory stays flat. `fork/tests/test_light_linking_memory.py` (a built scene with 20 hidden
subdivided meshes) shows the same in background, Solid, Material Preview and Cycles rendered:
the hidden meshes are added to the dependency graph, as designed, but are not evaluated.

Not checked: a 5.3.0 build, to see the problem itself (none is installed here), and a final
render (F12) as opposed to the rendered viewport.

A related report, #165660 (textures of excluded collections loaded through Light Linking), is
still open upstream, although the commit above addresses what it describes.

## Entry 20: particle hair, fourth change: face data kept between updates (`particle_keep_tessfaces`)

### The change

On every update a particle system modifier frees its two copies of the emitter mesh (the
deformed one and the original one), makes new copies and converts both to the old face format
again. During playback the structure of the emitter does not change, so the conversion gives
the same face data every time.

With this option the modifier keeps the previous copies until the new ones exist, and moves
the converted face data from the old copy into the new one when everything the conversion
reads is unchanged. Otherwise the stock conversion runs.

"Unchanged" is decided without comparing values. Mesh arrays are reference counted, and the
previous copy still holds a reference to every array it was converted from. An array in the
new copy that is the very same array can not have been written to in between, because writing
to an array that has more than one user creates a new array.

Two inputs are allowed to differ:

- **Positions**, when no face has more than four corners. Only faces with five or more
  corners are triangulated, which depends on positions. Triangles and quads are converted as
  they are.
- **The original-space layer** (written by Subdivision, different on every update). Its face
  version is written again from the new values, in parallel
  (`BKE_mesh_tessface_fork_origspace_update`).

Anything else that differs (UV values, UV maps, colours, material indices, smooth flags, the
face structure) makes the stock conversion run. After a Subdivision modifier the option only
takes effect together with `subdiv_reuse_structure`, because without it Subdivision makes new
arrays on every update.

Code: `modifiers/intern/MOD_particlesystem.cc`, one function in
`blenkernel/intern/mesh_legacy_convert.cc`.

### Results ("Ashe", one pose update, three runs each)

| | Option off | Option on |
|---|---|---|
| Particle modifiers, body (2 systems, 15,267 vertices) | 5.7 to 6.2 ms | 3.8 to 4.0 ms |
| Particle modifiers, hair cap (25 systems, 5,629 vertices) | 10.2 to 10.7 ms | 10.0 to 10.1 ms |
| Whole update | 29.0 to 29.8 ms | 27.0 to 27.9 ms |

About 1.7 ms per update, 6%. This is less than the 5 ms estimated beforehand from the
breakdown in entry 17: that breakdown was made before `particle_share_tessfaces` and
`subdiv_reuse_structure`, which had already removed part of this cost, and the 25 cap systems
sit on a small mesh where the conversion was cheap to begin with.

Values identical to stock on "Ashe". Viewport playback was not measured again.

### Test

`fork/tests/test_particle_keep_tessfaces.py`: four hair systems on an emitter of triangles
and quads built as a fan around vertex 0, with faces that start at different corners (the
conversion rotates the corners of a face when vertex 0 would land in its third or fourth
place). 25 kinds of change, each followed by several frames: Subdivision added, level
changed, UV values, material indices, smooth flags and colours edited, a UV map added, made
active and removed, a face-changing modifier, faces with many corners in front of the
systems, a system hidden and shown, modifiers moved, base mesh edited, shape key, Subdivision
removed, steady frames. Recorded per frame: emitter vertices, strands, and the UV and colour
each strand reads from the converted face data. 85 states, identical for stock (two runs),
fork on (two runs) and the fork with `particle_keep_tessfaces`, `particle_share_tessfaces`,
`subdiv_reuse_structure` or `orco_subsurf_cache` off.

Also still identical to stock: `test_particle_share_tessfaces.py`, `test_orco_cache.py`.

### An error in `orco_subsurf_cache` found by this test, and corrected

The new test showed a difference from stock that did not come from this change: for the
frames after UV values were edited, 917 strand values of the child hair differed by up to
0.0000004. Switching options off one at a time pointed at `orco_subsurf_cache` (entry 15).

Cause: that option keeps the undeformed coordinates a Subdivision modifier produces, for as
long as the face structure, the undeformed positions, the creases and the modifier settings
are the same. UV maps were not on that list. Blender builds its subdivision structure from the
UV maps as well, so after a UV edit stock builds it again, and the coordinates it then gives
can differ from the earlier ones in the last digit. The fork kept using the earlier ones.

Fix: the UV maps are now part of what the kept coordinates depend on, so a UV edit renews
them. With the fix all 85 states match stock. The difference was far below anything visible,
but it was a difference, and it was in the published fork from entry 15 until now.
`test_orco_cache.py` did not include a UV edit; the new test does.

## Entry 21: add-on property writes no longer redraw every editor (`python_unchanged_write_no_redraw`)

### The problem (measured in entries 13 and 14)

Photographer's frame handler applies its camera settings again on every frame. Each of those
property writes asks all editors to redraw, also when the value written is the value the
property already had. In the production scene that made the Outliner, the Properties editor
and the headers redraw on every frame of playback: about 11 ms of drawing per frame.

### The change

While animation is playing (or the timeline is scrubbed), a property write from Python
remembers the value before the write and compares it with the value after. When nothing
changed, the update runs without the redraw notifications.

What still runs, exactly as in stock:

- the property's update function, also one written in Python by an add-on,
- message bus notifications (`bpy.msgbus` subscribers),
- the dependency graph tags, so a script that writes a value to itself to force an update
  keeps working,
- notifications the window manager itself acts on (file, screen, workspace, frame change),
- everything a Python update function does itself, including the redraws it causes.

What is dropped: the redraw request built into the property, the whole-window redraw that
every custom and add-on property sends, and redraw requests sent from inside a built-in
update function.

Limits, on purpose:

- Only while animation plays. Outside playback nothing changes.
- Only booleans, integers, floats and enums, single or in arrays of up to 32. Strings,
  pointers and collections always count as changed.
- Only writes of the form `object.property = value`, `object.property[i] = value` and writes
  through vectors, colours and rotations. `foreach_set`, operators and direct custom property
  access (`object["name"] = value`) are untouched.
- A write whose built-in update function rebuilds scene relations (for example
  `hide_render`) still redraws the Outliner. That is a structure change in Blender and is left
  alone.

What an add-on can notice: during playback, a panel that showed something not stored in a
property, and that relied on an unchanged write to be redrawn, is drawn less often. No such
case is known among the installed add-ons.

Code: `python/intern/bpy_rna.cc` (class `ForkPyWrite`), `makesrna/intern/rna_access.cc`,
`windowmanager/intern/wm_event_system.cc`, `python/intern/bpy_props.cc`, and two small
headers, `RNA_fork.hh` and `WM_fork.hh`, so the widely included headers stay untouched.

### Behaviour check

`fork/tests/test_python_unchanged_write.py`, in a window on an invisible desktop, default
layout (3D viewport, Outliner, Properties editor, Timeline). A frame handler writes eleven
properties during playback, 60 frames per phase.

| Per 60 frames | Option off | Option on |
|---|---|---|
| Unchanged values: Python update function calls | 180 | 180 |
| Unchanged values: message bus notifications | 59 | 59 |
| Unchanged values: Properties editor drawn | 59 | 0 |
| Unchanged values: Outliner drawn | 59 | 59 (from `hide_render` alone; 0 for each of the other ten writes) |
| Changing values: Properties editor drawn | 60 | 59 |
| Changing values: Outliner drawn | 60 | 60 |
| No writes: Properties editor and Outliner drawn | 1 | 1 |
| Property values at the end | – | identical |

Each of the eleven writes was also run alone with the option on: ten cause no editor redraw,
`hide_render` redraws the Outliner.

### Results on the production scene

`fork/tests/play_real_scene.py`, the file's own layout and add-ons, 30 s, "Play Every Frame",
two runs each. The PC was in use during these runs, so the frame rates are noisy; the drawing
time is the figure to compare.

| | Evaluate | Draw | Frame rate |
|---|---|---|---|
| Option off, run 1 | 20.8 ms | 22.5 ms | 19.3 fps |
| Option off, run 2 | 19.8 ms | 21.3 ms | 20.6 fps |
| Option on, run 1 | 19.6 ms | 11.8 ms | 22.0 fps |
| Option on, run 2 | 19.3 ms | 9.4 ms | 24.0 fps (the target) |

Drawing drops by about 11 ms per frame, the same amount as removing Photographer's handler
did in entry 14, with the add-on left enabled. Evaluation is unchanged: the second evaluation
pass the handler causes is still there (about 2.6 ms, entry 14), because the dependency graph
tags are kept on purpose.

The scene file was not modified (same size and date after the runs).

Not done: a comparison of screenshots with the option on and off, and a clean frame rate
measurement on an idle PC.

## Entry 22: name and icon of the build ("FLOW Engine")

Public test builds must not present themselves as official Blender, so the places where the
program identifies itself now say FLOW Engine. Nothing an add-on or a file depends on changed.

| Place | Before | Now |
|---|---|---|
| Window title | `file — Blender 5.3.1` | `file — FLOW Engine (Blender 5.3.1)` |
| Program icon (taskbar, title bar, Explorer) | Blender's | the FLOW Engine icon |
| Program file properties | Blender, Blender Foundation | FLOW Engine, "unofficial fork of Blender" |
| Splash image | Blender's artwork | FLOW Engine splash, "A Fork of Blender", "Unofficial build" |
| About box title | Blender | FLOW Engine, "A Fork of Blender (unofficial build)" |
| Top bar application menu | Blender | FLOW Engine |
| Menu entries | About Blender, Quit Blender | About FLOW Engine, Quit FLOW Engine |

Left as they are, on purpose:

- The version number, `bpy.app.version` and everything else in the Python API.
- The program file name `blender.exe` and the settings folder
  (`Blender Foundation\Blender\5.3`), so add-ons, extensions and preferences are shared with
  official Blender 5.3 as before.
- The `.blend` file icon, and the many places in the interface where "Blender" names the file
  format or a preference (for example "Blender File", "Load Factory Blender Preferences").
- The Blender logo drawn in the About box and the small logo on the top bar menu.

The icon was modelled and rendered in Blender (Cycles, CPU); the script and source images are
kept outside the repository. Checked in background mode: program file properties and icon,
menu and operator names, unchanged version and settings path. Not yet checked in a window:
title bar and splash.

## Entry 23: independent code review, and the merge of official 5.3.1

### Review of the fork's own changes

A second reviewer, given only the code and not the reasoning behind it, read every changed
line between the stock baseline and the current state (about 3,000 added lines), looking for
what the comparison tests do not catch: thread safety, lifetime of cached data, cache validity
and behaviour with the switches off.

**Confirmed and fixed.** All four were present in test build 1.

| # | Problem | Effect | Fix |
|---|---|---|---|
| 1 | Freeing any mesh read one flag from memory that had just been freed (`lib_id_delete.cc`). Not guarded by a switch, so it also ran with all options off. | Undefined behaviour. In practice the stale value is almost always "off" and nothing happens; if it reads as "on", a mesh's custom properties leak. | The check was redundant and is removed. |
| 2 | `orco_subsurf_cache` did not record whether the Subdivision modifier is the last enabled modifier. In that case Blender returns the mesh unsubdivided and subdivides later, so the kept coordinates differ. | After hiding, deleting or adding a modifier behind Subdivision, generated coordinates could follow the pose instead of staying on the rest shape, until the mesh was edited or the file reloaded. Invisible on meshes that are not deformed. | "Is the last enabled modifier" is now part of what the kept coordinates depend on. |
| 3 | With the kept coordinates in use, the cloth rest-shape layer was filled from a different source than in stock. | With Subdivision, a second Subdivision and Cloth with a rest shape key, plus hair: wrong cloth, read past the end of the shape key data. | The layer is filled from the kept coordinates, as stock fills it from the undeformed copy. |
| 4 | A per-thread marker in the mesh update was cleared instead of restored. | None today; a trap for later changes. | It is restored. |

**How the fixes were checked**

- Problem 3 has a new check, `fork/tests/test_orco_review_cases.py cloth`: twelve frames of
  cloth on the setup above. Stock twice: identical. Test build 1: 19,800 values differ, by up
  to 4,500 units. Fixed build: identical to stock.
- Problem 2: the check `test_orco_review_cases.py lastmod` (a window in Material Preview, hair
  behind Subdivision switched on and off) gives identical strands for stock (two runs), the
  fixed build **and test build 1**. So this check does not trigger the problem and does not
  prove the fix. The fix itself only makes the cache stricter: it adds one more condition
  under which the kept coordinates are thrown away, so it cannot introduce a difference.
  Why the described sequence does not trigger the problem here is not established.
- Problems 1 and 4 have no observable effect to test for; they are fixed by reading.

**The three findings marked "plausible"**

| Finding | Result |
|---|---|
| `skip_constant_animation`: after a change that tags only the Action, followed directly by a frame change, users of that Action might be skipped for one frame. | Not reproduced. Five new scenarios in `test_constant_animation.py` (S11 to S15: action swapped, curve muted, key moved, curve modifier added and removed, two objects sharing an action) give the stock result, 223 lines identical. |
| `eval_mesh_share_idprops`: a hidden object sharing its mesh with a visible one might keep an evaluated mesh that points at freed custom properties. | Not reproduced: with the object hidden and the shared mesh's properties changed six times, both objects read the current values, as in stock. |
| `eval_mesh_share_idprops`: writing a custom property on the *evaluated* mesh. | **Confirmed, a real difference from stock, left as it is.** In stock the write stays on that evaluated mesh. In the fork it is also visible on the evaluated copy of the mesh datablock, until the next evaluation. Scripts are not supposed to write to evaluated data, and the next evaluation gives the same values in both. |
| `python_unchanged_write_no_redraw`: a property with a Python `get=` function had that function called two more times per write during playback. | Changed: such properties are no longer compared; they always count as changed, as in stock. |

**Found sound by the review:** the particle face-data reuse (checked case by case against the
stock conversion, including the corner rotation), the Subdivision structure reuse (no input
missing from the comparison), the threaded Corrective Smooth and shape key code, the driver
change, the Geometry Nodes time dependence, the autosave change.

**Not covered by the review:** whether the threaded OpenSubdiv evaluator gives the same bits
as the single-threaded one (library source not read; this rests on the tests), edit mode and
sculpt mode beyond confirming the caches are not entered there.

### Merge of official Blender 5.3.1

Blender 5.3.1 was released on 2026-12-07. The fork was 30 commits behind it: fixes for
reading damaged files, crashes, EEVEE and Cycles (among them a Cycles "CUDA illegal address"
fix for RTX 50 series cards), and the version change from release candidate to release.
Merged without conflicts; the build now reports "Blender 5.3.1".

### Checks on the merged build, all against the stock copy

| Check | Result |
|---|---|
| Particle hair, face data kept (85 states) | identical |
| Particle hair, face data shared (53 states) | identical |
| Undeformed coordinates cache (76 states) | identical |
| Deform, Subdivision identity, Subdivision reuse | identical |
| Cloth with a rest shape (new) | identical |
| Constant animation (223 lines), also with all options off | identical |
| Mesh custom properties (23 lines) | identical |
| Real hair model "Ashe": values | identical |
| Real hair model "Ashe": one pose update | stock 89.6 ms, fork 28.0 ms |

The stock copy used for comparison is the 5.3 release branch from before the 30 commits. None
of them touch the evaluation code that these checks compare.

### Prepared

`fork/tests/hair_cards_probe.py`: lists the hair objects of a file with their modifiers and
material settings, and plays the scene with one thing changed at a time (hair hidden, alpha
disconnected, Dithered or Blended render method, modifiers off) to separate evaluation cost
from transparency cost. Written and syntax-checked; not run.

### Test build 2

Published on 2026-12-08 as the pre-release `test-2`, built from commit `2a94387e287`: official
5.3.1 plus the review fixes. It replaces test build 1. The unpacked zip passed the six
comparison checks and the cloth check, and was looked at in a window (title bar, banner,
About box).

### Follow-up: why the "last modifier" check does not trigger (read from the code, 2026-12-08)

The problem needs the final mesh to ask for undeformed coordinates while Subdivision is the
last enabled modifier. Reading the code, the only source of such a request is the viewport:
`ED_view3d_datamask` adds it for Material Preview, Rendered and Texture shading (and for Solid
with vertex colours), `wm_event_do_depsgraph` writes it to the scene on every pass of the event
loop, and the mesh update reads it from the *evaluated* scene. No modifier, Geometry Nodes
dependency or parent relation asks another object for these coordinates, so the case cannot
be set up without a window.

What is not established: whether, in the check as written (shading switched from a timer,
frames stepped with `frame_set`), the evaluated scene had received the request by the time
the mesh was evaluated. If it had not, no coordinates were kept in the first place and the
check could not fail on any build. To settle it, the next windowed run needs a small
diagnostic that reports, per mesh update, whether the coordinates were requested and whether
the kept ones were recorded or used. That is a code change and a build, so it waits.

### Tool for testers

`fork/tools/performance_report.py` (linked from `fork/TESTING.md`): run inside any Blender,
it measures scene evaluation and viewport playback on the open file and writes a text report
with the program version, graphics card, add-ons, counts of what is in the scene, and the
time each add-on's own handlers take per frame. It also lists handler functions that are
registered more than once. Checked in background mode on the fork and the stock copy, and
used once by a tester in a window.

## Entry 24: measurements of 2026-12-08 (redraw fix, render, missing GPU kernels)

### Redraw fix, clean run

Production scene, `play_real_scene.py`, invisible desktop, 30 s, "Play Every Frame", PC idle.
Target frame rate of the scene: 24 fps.

| | Evaluate | Draw | Frame rate |
|---|---|---|---|
| All fork options off (stock behaviour) | 34.3 ms | 26.7 ms | 16.0 fps |
| All on except `python_unchanged_write_no_redraw`, run 1 | 19.0 ms | 22.7 ms | 23.0 fps |
| All on except `python_unchanged_write_no_redraw`, run 2 | 19.2 ms | 23.1 ms | 22.3 fps |
| All on, run 1 | 19.0 ms | 11.7 ms | 24.0 fps (the target) |
| All on, run 2 | 18.7 ms | 11.4 ms | 24.0 fps (the target) |

With everything on, evaluation and drawing together take about 30.5 ms of the 41.7 ms a frame
has at 24 fps. Playback does not run faster than the scene's frame rate, so 24.0 is "fast
enough", not the machine's limit. The scene file was not modified.

### The fork builds cannot render with Cycles on the GPU

Found while measuring a render: the log says "Neither precompiled kernels nor CUDA compiler
was found, unable to use CUDA" and "Using AVX2 CPU kernels". The build folder has no
`5.3/scripts/addons_core/cycles/lib`, which in official Blender holds the precompiled GPU
kernels (CUDA, OptiX, HIP). The build configuration has `WITH_CYCLES_CUDA_BINARIES=OFF`,
because compiling those kernels needs the CUDA toolkit and the OptiX SDK, which are not
installed here.

Consequence: **test builds 1 and 2 render Cycles on the CPU**, whatever device is selected.
The viewport, EEVEE and everything measured so far are not affected. Testers have not been
told yet.

Ways to fix it, not done:

- Copy the `cycles/lib` folder from the official Blender 5.3.1 release into the build. The
  fork does not change Cycles, so the official kernels fit, but only from exactly 5.3.1: the
  kernels of 5.3.0 predate Cycles fixes that are in the fork's source.
- Or install the CUDA toolkit and OptiX SDK and build the kernels.

### Render measurement (on the CPU, see above)

`bench_render.py`, production scene, frames 100 to 102, Persistent Data off, 32 samples for
the run (the file has 350), 1920 x 2880, PNG, compositor on.

| Per frame | Time |
|---|---|
| Whole frame | 68.5 to 70.1 s |
| Path tracing, 32 samples on the CPU | about 65 s |
| Export to Cycles | 1.2 to 1.5 s |
| Cycles scene preparation (from log timestamps, frame 100) | about 0.45 s |
| Everything else: scene evaluation, compositor, saving | about 2 s |

Outside path tracing a frame costs roughly 3.5 to 4 s here, with Persistent Data off. The
render view layer of this scene is much lighter than what the viewport shows (about 40 MB of
geometry). Because the run was on the CPU, the preparation figure says nothing about GPU
upload and OptiX builds, and no comparison with Persistent Data on or with the fork switched
off was made. The measurement has to be repeated once the build can use the GPU.

Notes on the tools: `analyze_render_log.py` found the export, engine total and sampling lines.
"Save" came out as 0.00 s, so the render handlers used do not bracket the image write; and
the per-stage "Update statistics" block in the log needs its own parsing.

### "Last modifier" check: settled why it does not trigger

A diagnostic was added: with `BLENDER_FORK_ORCO_LOG=<file>`, each mesh update writes whether
undeformed coordinates were requested for the final mesh and what the cache did. Run on the
window check from entry 23: all 31 updates report `final_wants_orco=0`. With Subdivision as
the last modifier nothing was requested, so nothing was kept, and the problem cannot occur in
that check on any build. The request from Material Preview did not reach the mesh update when
the shading was switched from a script. Whether and how the problem occurs in real use is
still not shown; the fix stays, since it only makes the cache stricter.

## Entry 25: Cycles GPU rendering in the build, and the compiler difference

### GPU rendering

Two things were missing (entry 24), both because a normal build setup does not have NVIDIA's
development kits:

| Missing | Effect | Fix |
|---|---|---|
| The precompiled Cycles kernels (`cycles/lib`: CUDA, OptiX, HIP) | Cycles fell back to the CPU | Copied from the official Blender 5.3.1 release after every build |
| OptiX support in the program itself (it needs NVIDIA's OptiX headers to compile) | No OptiX device offered at all, even with kernels | Built with the OptiX 9.0.0 headers from NVIDIA's `optix-dev` repository, the version official builds use |

Why the official kernels fit: official 5.3.1 is built from commit `6dba84d904e`, the commit
the fork is merged with, and the fork does not change `intern/cycles`. Kernels from 5.3.0 do
not fit: five kernel fixes lie between, one changing a shared data layout.

`fork/scripts/fork_config.bat` names the two folders (`builds\official_5.3.1`,
`sdk\optix-dev-9.0.0`); `build_unattended.bat` copies the kernels and `copyright.txt` after
each build and writes a warning to the build status when the official folder is missing. The
OptiX headers come under NVIDIA's SDK license, which the user accepted on 2026-12-08; they are
compiled in and not shipped as files.

Still different from the official build: no Intel GPU rendering (oneAPI), no AMD hardware
ray tracing (HIP-RT).

### GPU test

`fork/tests/test_gpu_render.py`: a small scene with diffuse, metal, glass, subsurface,
emission and a volume, 480 x 320, 64 samples, fixed seed, saved as 32-bit EXR, and a
value-by-value comparison of two such images.

| Comparison | Values that differ | Largest difference |
|---|---|---|
| Official, CPU, two runs | 0 | 0 |
| Fork, CPU, two runs | 0 | 0 |
| Fork with all options off against fork, CPU | 0 | 0 |
| Stock built like the fork against fork, CPU | 0 | 0 |
| **Official against fork, CPU** | 48% | 0.30 (noise) |
| Official, OptiX, two runs | 25% | 0.000015 |
| Fork, OptiX, two runs | 26% | 0.000008 |
| Fork with all options off against fork, OptiX | 26% | 0.000008 |
| Official against fork, OptiX | 50% | 0.23 (noise) |
| OptiX against CUDA, same build | 49% | 0.37 to 0.38 (noise) |

Reading: on the GPU the log shows the precompiled kernels being loaded and the renders
finish in about a second, for OptiX and CUDA, in fork and official alike. GPU renders are
not bit-reproducible even in official Blender (differences in the last digits). The fork's
options change nothing. The mean brightness of all images agrees to five digits.

### The compiler difference

The fork and official differ in the noise of Cycles images, on the CPU as well, although the
fork with all options off and an unmodified Blender built here are identical to the fork.
The cause is the compiler: official Blender for Windows is built with Clang (its build flags
are Clang's), the fork with Microsoft's compiler. Floating point results differ in the last
digit, which changes the path of individual samples.

Consequences:

- "Identical to stock" in this log always means stock built with the same compiler. That is
  the right comparison for the fork's changes, and all checks use it.
- Against the official download, Cycles images differ in noise, and code the fork has not
  changed may run at a different speed. How much has not been measured.
- Building the fork with Clang would remove both. It needs the "C++ Clang tools for Windows"
  component of Visual Studio, which is not installed.

### Checks as one script

`fork/tests/run_checks.sh <fork> <tag> <work dir> <stock> [gpu]` runs all comparison checks
and, with `gpu`, the two GPU renders, and prints OK or FAILED per check. It is run on the
build folder after a change and on the unpacked zip before a release. The gap that let two
builds out without GPU rendering was that the package check rendered on the CPU only.

### Version 0.1.0

Packaged on 2026-12-08 from commit `54bac4929db` as `FLOW-Engine-0.1.0-windows-x64.zip`
(350 MB; larger than the test builds because of the 70 MB of GPU kernels), to be published
as the first regular release. `run_checks.sh` on the unpacked zip: all comparison checks OK,
Cycles OptiX and CUDA renders OK. The first GPU render of a fresh copy took 90 s (OptiX) and
33 s (CUDA) because the kernels are prepared and cached on first use, as in official Blender;
later renders of the same scene take about half a second.

## Entry 26: first measurement on a tester's scene

On 2026-12-08 a tester ran `fork/tools/compare_fork_on_off.bat` on one of their own files with
FLOW Engine 0.1.0. The two reports are from the same build, file, window layout and add-ons;
only `BLENDER_FORK_DISABLE` differs.

Machine: 32 logical cores, RTX 5080, Vulkan. Scene: 1,651 objects (1,617 visible), one
armature with 342 bones and 440 constraints, 6,523 drivers, 6,647 shape keys, 988 Bevel
modifiers, 320,000 vertices after modifiers, Solid shading, one 3D viewport. 53 add-ons
enabled; their frame handlers cost about 2 ms per frame in both runs.

| | All options off | All on |
|---|---|---|
| Scene evaluation, median per frame | 204.5 ms | 10.1 ms |
| Viewport playback, median per frame | 208.6 ms | 41.7 ms |
| Frame rate (scene target 24 fps) | 4.7 fps | 24.0 fps |

Playback with the options on is held at the scene's frame rate; evaluation alone would allow
about 99 fps. The tester had earlier seen about 6 fps in official Blender 5.2 and 60 to 70 fps
in the fork on the same file by hand.

**Cause, not confirmed:** the scene is not really animated. With thousands of drivers and
shape keys on a Daz-style character and almost nothing changing over time, stock Blender
recomputes on every frame whatever has animation data attached, and `skip_constant_animation`
removes that. This is my reading of the scene description; no run with single options
switched off was made. The size of the gain is specific to scenes that mostly stand still.

## Entry 27: version 0.1.1, built with Clang

Official Blender for Windows is built with Clang; 0.1.0 was built with Microsoft's compiler
(entry 25). On 2026-12-08 the fork and an unmodified Blender 5.3.1 (`6dba84d904e`, in a second
git worktree) were built with Clang 22.1.3 from Visual Studio 2026. No source changes were
needed. `scripts\build_unattended.bat` now takes `clang`, `builddir <path>` and
`source <path>` (see `fork/README.md`); the Clang build of unmodified 5.3.1 is the reference
for the checks from now on.

| Measured (PC idle, MSVC and Clang runs alternated) | MSVC (0.1.0) | Clang (0.1.1) |
|---|---|---|
| Cycles CPU test image against official 5.3.1, values that differ (of 614,400), 64 samples | 301,345 | 0 |
| Cycles CPU render of the test scene, 512 samples, mean of 3 | 8.46 s | 8.00 s (official 8.04 s) |
| Hair model, one pose update, mean of 3 medians | 27.6 ms (26.8 to 28.2) | 25.0 ms (24.7 to 25.3) |
| Hair model, stock build, one run | 88.2 ms | 83.8 ms |
| Production scene, all options on: evaluate / draw, mean of 2 | 18.9 / 11.4 ms | 18.8 / 11.7 ms |
| Production scene, all options off: evaluate / draw, mean of 2 | 34.7 / 27.8 ms | 31.9 / 26.4 ms |
| Production scene frame rate, options on / off | 24.0 / 15.7 fps | 24.0 / 16.8 fps |

With the options on, playback is the same within run-to-run noise (Clang's two draw medians
were 12.6 and 10.8 ms). All evaluated hair values are identical between the compilers.

**Packaging 0.1.1:** the Clang build of commit `55e59fed97c` (the later commits change only
scripts, tests and docs) was copied without build by-products: `.pdb` and `.lib` files, the
build tools (`datatoc`, `makesdna`, `makesrna`, `msgfmt`, `shader_tool`, `zstd_compress`)
and 585 `__pycache__` files written while the build was run. The file list is then the same
as 0.1.0's. Zipped as `FLOW-Engine-0.1.1-windows-x64.zip`, 378.5 MB, same entries as 0.1.0.

**Checks on the unpacked zip:** `run_checks.sh ... gpu` against the Clang stock build: all nine
comparison checks OK, Cycles OptiX and CUDA renders OK. Cycles CPU image against official at
16 and 64 samples: 0 values differ. Production scene in a window on the invisible desktop,
20 s warm-up, 30 s play: evaluate 18.5 ms, draw 11.1 ms, 24.0 fps, no frames skipped. Its
output has error messages from installed add-ons; started in the background, official 5.3.1,
the MSVC build and 0.1.1 print the same eight error lines, so they do not come from this build.

## Entry 28: a reported Cycles volume preparation stall: not a Cycles bug (2026-12-07 and 08)

The report: in Blender 5.3.0, Cycles spent seconds to many minutes in "Evaluating density" and
"Building octree" before the first sample, on one core, with no progress shown, when a volume
shader's density was a fine procedural pattern (a foam shader).

Checked on the stock 5.3.1 build, CPU, background mode (by hand, no script in `fork/tests`):

| Scene | Preparation |
|---|---|
| Bare cube, fine on/off Voronoi density, several scales and densities | about 0.5 s each |
| The heavy foam shader on a plain closed mesh, two settings | about 2.6 s each |

Logs from the session that reported it (Blender 5.3.0, the original mesh) show the octree built
in 3.2 to 3.4 s in every case, including the finest setting.

From the code (`intern/cycles/bvh/octree.cpp`, `kernel/bake/bake.h`): the shader is evaluated
on a fixed 128 x 128 x 128 grid with 16 samples per cell, in parallel. The cost depends on the
shader, not on how fine the pattern is (see [08_volumetrics_study.md](08_volumetrics_study.md)).

The stalled runs had been started at below-normal priority while a fork build used every core.
CPU starvation is the likely explanation; it was not proven. On 2026-12-08 the reporting
session agreed there is no Cycles bug; its GPU run prepared four foam volumes in 0.38 s in
total. Nothing was changed in the fork. What remains real in Blender: a fixed cost per volume
object (about 3 s on the CPU with this heavy shader), and no progress or cancel inside the step
(candidate V6 in the volumetrics study).

Lesson: an all-core build on the test machine slows other measurements running at the same
time. Builds and timing runs are not run together.

## Entry 29: hair cards in Cycles: measured (2026-12-08 and 09)

A user-supplied character whose hair is 7 rendered card meshes (about 215,000 vertices), every
hair material with a texture-driven alpha and a Transparent BSDF, renders slowly in Cycles, in
the rendered viewport and in final renders. Measured with the 0.1.1 build, final render,
1920 x 1080, 512 samples, CUDA, a camera and an HDRI added in memory (the file has no camera and
is dark). The file was opened read-only and never saved.

- The hair is 84% of the sampling time; about 97% of that is transparency; most of it is shadow
  rays through the card layers (hair casting no shadows: -61%).
- OptiX renders it 2.7 times faster than CUDA with the same picture.
- The fork's switches change nothing here (`BLENDER_FORK_DISABLE=all`: same image, time within
  3%).
- The rendered viewport cannot be timed on the invisible desktop: Cycles there renders one
  sample per window redraw, about 0.85 s apart, so the run measures the redraw rate. A
  background render with the viewport's settings was used instead.

Variants, numbers and the code reading: [09_hair_cards_render_study.md](09_hair_cards_render_study.md).
Tool: `fork/tests/hair_cards_probe.py` (`inspect`, `settings`, `render` modes).

## Entry 30: windowed test runs no longer write to the user's temp folder or settings

Two incidents, both from Blender windows started for tests:

- 2026-12-07: quitting Blender writes `quit.blend` ("Recover Last Session") to the temp folder;
  test runs replaced the user's own. `run_on_hidden_desktop.ps1` now gives every run a private
  `TEMP` and `TMP`. Confirmed in the hair cards runs (entry 29): `quit.blend` went to the
  private folder.
- 2026-12-09: three windowed runs rewrote the user's `userpref.blend` on quit and added the test
  file to their recent files. A Blender with a window saves the preferences on exit when
  anything marked them changed; an add-on at startup is enough (probably what happened here).

Fix (commit `ebb3840f287`): for every run, `run_on_hidden_desktop.ps1` copies the user's Blender
`config` folder (preferences, recent files, bookmarks) to its private folder and points
`BLENDER_USER_CONFIG` at the copy. The run starts from the user's current preferences and
add-ons, and whatever Blender writes on exit goes to the copy. Not done for a portable Blender
or when the caller sets `BLENDER_USER_CONFIG`. Checked with a background run that forced a
preferences save: the real folder was unchanged. Background (`-b`) runs never save preferences
by themselves.

Rule since then: a Blender window for a test is only ever started through this script.

## Entry 31: Cycles animation render measured on the GPU (2026-12-09)

The CPU-only measurement of entry 24 repeated on the GPU with the Clang build: production
scene, CUDA (the device the preferences select), frames 168 to 170, 64 samples, one frame at
the file's own 350 samples, Persistent Data off and on, the fork's changes on and off. 55
textures the render uses could not be found (the scene's texture folders had moved), so
texture loading and sampling are somewhat low.

- At 350 samples, sampling is 93% of the frame (100.4 s of which 93.3 s sampling).
- Persistent Data saves 4.1 s per frame (17.5% at 64 samples), mostly preparation.
- The fork's existing changes save 0.1 s per frame, all in export.
- Cycles' `--cycles-print-stats` report is printed before the upload and is not usable for
  this; the split comes from the time stamps of the log's progress lines.

Decision: the render candidates outside sampling (R1 to R11) are shelved for now.

Full tables and the candidates: [07_render_pipeline_study.md](07_render_pipeline_study.md).
Tool changes: `bench_render.py` (commits `74dabc8aea7`, `eb7dea56fe2`, `5c444f5f4dd`: frame
range from the middle, File Output nodes redirected, moved textures redirected in memory with
`BENCH_RENDER_REMAP`) and `analyze_render_log.py` (`54de7aec2b3`: split by time stamps, save
time from Blender's own "Saving:" line).

## Entry 32: Cycles shadow rays skip shader nodes that cannot change transparency (`cycles_shadow_skip_unused_nodes`)

The first change inside Cycles, from the hair cards study (candidate H1). Commit
`edc6ab1f207`, built with Clang on 2026-12-09. **Not in a release yet.**

On a shadow ray Cycles needs only how much light a surface lets through, but runs the whole
surface shader. The change compiles each material so that shadow rays jump over the nodes that
only feed the look of a surface (colour, normal, roughness) and can never change its
transparency. It is host-side (`intern/cycles/scene/svm.cpp`) and uses only node types the
kernels already have, so the official precompiled GPU kernels run it. Materials with nothing
transparent, and Principled BSDFs with transmission, are left exactly as in stock. With
`--log cycles --log-level info` a line per material says how many nodes are skipped.

| Check | Result |
|---|---|
| `test_shadow_skip.py`, CPU, switch on against off, 64 and 256 samples | 0 of 614,400 values differ |
| The same, switch on against the Clang build of unmodified 5.3.1 | 0 differ |
| `test_gpu_render.py` scene, switch on against off, CPU | 0 differ |
| `run_checks.sh`, all comparison checks | OK |

The first version of the test scene rendered its textures black, so it proved nothing; it was
fixed and the picture looked at before these results were taken.

Time, the hair scene of entry 29, CUDA, 512 samples, sampling time, runs alternated: 53.2 s on
against 54.9 s off (means of three runs; one more "on" run of 223.2 s was slow from the first
sample on and discarded, cause not found). About 3%, and the ranges almost touch. Correct and
harmless, but small: the time goes into walking shadow rays through the card layers again and
again, which is kernel code. The next candidate, H2 (6 shadow hits per round instead of 4),
needs the fork to compile its own CUDA kernels. Details:
[09_hair_cards_render_study.md](09_hair_cards_render_study.md).

## Entry 33: three existing Cycles settings measured on the hair card scene (2026-12-10)

No code. Three switches that stock Cycles already has, tried on the hair scene of entry 29
before any kernel work: Clang fork build (with the shadow skip of entry 32 on), CUDA, RTX 5070
Ti, 512 samples, 1920 x 1080, background, sampling time from Cycles' log, runs alternated with
baseline runs. Baseline: 12 runs, 53.5 to 54.1 s (one at 58.6 s, the machine was slower for
that pair), spread 0.64 s.

| Setting | Sampling time | Baseline beside it | Result |
|---|---|---|---|
| `CYCLES_CONCURRENT_STATES_FACTOR=0.5` (half the path states) | 56.4 s | 53.9 s | 4.7% slower |
| `CYCLES_CONCURRENT_STATES_FACTOR=2` (1.2 GB of states) | 53.2 s | 53.8 s | no measurable change |
| `CYCLES_CONCURRENT_STATES_FACTOR=4` (2.4 GB of states) | 53.7 s | 53.9 s | no measurable change |
| Spatial splits on (`cycles.debug_use_spatial_splits`) | 55.0 s | 55.3 s | no measurable change; preparation 0.36 s longer |
| **`CYCLES_CUDA_ADAPTIVE_COMPILE=1`** (kernel compiled for this scene) | **41.2 s** | 54.9 s | **25% faster** (23.5 to 26.6% in three pairs) |

The scene-specific kernel is the finding. Cycles compiles it with `nvcc` from the kernel
sources shipped in the build, leaving out what the scene does not use: here volumes, curves,
point clouds, motion blur, the shadow catcher, AO, MNEE, light and shadow linking, baking and
light passes. Compiled with CUDA 13.4.1 for `sm_120` in 159 s (once per feature set; Cycles
logs that only CUDA 10.1 to 12 are officially supported by this path, and it worked). Needs
`CUDA_BIN_PATH` and Microsoft's compiler on the PATH. The runs used a redirected
`BLENDER_USER_RESOURCES`, so the kernel went to the work folder and not to the user's Blender
folder, where Cycles puts it by default.

Images (960 px, 8 bit): the same mean to six digits in every configuration. Two runs with the
same kernel differ in 18,000 to 21,000 of 2,073,600 values; scene-specific against precompiled
kernel in about 29,800, largest difference 0.0035. So not the same as run-to-run noise, but
small; not looked into, no full-size float comparison made.

Not known: which of the left-out features gives the gain, whether other scenes gain, and what
the precompiled kernel's register use is. What it means for the fork: compiling its own
kernels is worth more than the 6-hits change (H2) alone, and both need the same thing.

## Entry 34: the scene-specific kernel's gain is curve hair support (2026-12-10)

No change to Blender. Follow-up to entry 33, same scene, build and method. Kernels were
compiled locally with chosen feature sets through `CYCLES_CUDA_EXTRA_CFLAGS`
(`-U__KERNEL_FEATURES__`, optionally followed by `-D__KERNEL_FEATURES__=<mask>`; only ever
bits added to the scene's own mask). Sampling time, runs alternated:

| Kernel | Sampling | Against scene-specific |
|---|---|---|
| Official precompiled | 53.4 s | +12.1 s |
| All features, compiled locally (327 s compile) | 53.1 s | +11.8 s |
| Scene-specific (entry 33) | 41.3 s | – |
| Scene-specific + volumes | 39.1 s | no measurable change |
| Scene-specific + **curve hair** | 51.4 s | **+11.3 s (28%)** |
| Scene-specific + object motion | 41.1 s | +1.0 s (2.6%) |
| Scene-specific + light and shadow linking | 41.0 s | no measurable change |

- The gain is from leaving features out, not from compiling locally: the local kernel with
  everything is as slow as the official one.
- Curve hair and object motion together (12.4 s) explain the whole gap (11.8 s) within the
  0.64 s spread. The scene has neither: its hair is mesh cards, and motion blur is off.
- `ptxas` register counts: with curve hair, `integrator_intersect_closest` goes from 88 to
  133 registers and `integrator_intersect_shadow` from 93 to 149; the shading kernels are at
  the limit of 168 in every variant. Whether the registers are the cause is not proven.
- MNEE, shadow catcher, AO and point clouds were not tested (nothing left to explain).

Image, full-size 32-bit float (`hair_cards_probe.py` option `keep_exr`, commit `8c409c5ec7b`;
`test_gpu_render.py compare` prints the mean difference, commit `150cf108327`): the mean image
value is the same to six digits in every variant. Two runs of one kernel differ by a mean of
0.6e-6 to 0.9e-6 (largest 0.025). Kernels **without** curve hair differ from the precompiled
one by 1.9e-6 to 2.3e-6 (largest 0.038), all of it on the skin; the kernel **with** curve hair
added back is within the run-to-run spread of the precompiled one (0.7e-6). So the feature
that costs the time is also the one whose removal changes the picture slightly. Why skin
changes in a scene without curves is not known (not read in the source yet).

What it means: a CUDA kernel variant without curve hair, chosen when the scene has none, is
worth about 21% of sampling time on this scene, far more than anything else found for hair
cards. It is not pixel-identical to the official kernel, so it belongs behind a switch, and
the skin difference has to be understood first. Not known: other scenes.

## Entry 35: DLSS in the build, and its startup check left to the first use (`cycles_dlss_lazy_check`) (2026-12-18)

Plan and background: [10_dlss_and_startup.md](10_dlss_and_startup.md). Official Blender is built
with `WITH_DLSS=ON`; the fork's builds were not, so up to 0.1.1 FLOW Engine has no DLSS viewport
denoiser. On 2026-12-17 that turned out to explain most of FLOW Engine's faster start.

**Build** (commit `644c1bf1c91`): seven headers of NVIDIA's DLSS SDK, tag v310.9.16, in `sdk\`
outside the checkout. `fork_config.bat` sets `DLSS_SDK_ROOT` when they are there,
`build_unattended.bat` turns `WITH_DLSS` on in the build folder. Without the headers nothing
changes. The Clang build folder rebuilt in 3 min. The SDK version fits Blender's code as it is.

**The cause, measured** (background, `_cycles.available_devices("CUDA")`, 3 runs each,
RTX 5070 Ti): first device search with DLSS built in 1.18 s, official 5.3.1 1.17 s, without DLSS
0.014 s. Official's Cycles log has 1.3 s between "CUDA version supported by the driver" and
"Added device"; that gap is `DLSSDenoiser::is_device_supported`
(`NVSDK_NGX_CUDA_GetFeatureRequirements`).

**The change** (switch `cycles_dlss_lazy_check`):
- `device_cuda_info` (`device/cuda/device.cpp`) no longer asks during the device search.
- Rendering already asks `DLSSDenoiser::is_device_supported` directly (`use_dlss_denoiser`,
  `sync.cpp`); unchanged.
- The Cycles add-on's `has_dlss_gpu_devices` (the only reader of item 9 of a device tuple) asks
  through a new `_cycles.device_supports_dlss(device_id)`, only for devices in use. It is called
  only when DLSS is the chosen viewport denoiser.
- Item 9 reports the answer once it is known, `False` before: the one difference from stock that
  a script can see. No installed add-on reads it (searched).
- The cache of answers is now guarded by a mutex (stock filled it during the search, so later
  calls only read it; now the first query can come from the interface and a render thread at
  once). With the switch on, a failed driver query is kept as "not supported" instead of being
  repeated on every call, so a failing driver does not cost a second on every panel redraw.
- New `intern/cycles/util/fork_options.h` reads `BLENDER_FORK_DISABLE` for Cycles (the shadow-skip
  switch keeps its own copy in `svm.cpp`).

**Result** (`test_dlss_lazy_check.py`, two runs, background, no rendering):

| | Change on | Change off (stock) |
|---|---|---|
| First device search | 0.014–0.015 s | 1.18–1.19 s |
| Item 9 before asking | False | True |
| `device_supports_dlss` | True (1.16–1.17 s the first time) | True (0.001 s) |
| Item 9 after asking | True | True |
| `has_dlss_gpu_devices` | True | True |

`run_checks.sh` against the stock Clang build (which has no DLSS): all OK, 1 min 47 s.

Not done: the viewport with DLSS (does it denoise, does it look like official's), startup timed in
a window again, a GPU final render against 0.1.1. These need the GPU. Not for public releases
until the licence questions in plan 10 are answered.

**With the GPU, same day** (invisible desktop, the user's settings copied for each run,
original unchanged afterwards):

Start to the first drawn 3D view, the developer's own preferences and add-ons (OpenGL), method as
on 2026-12-17 (a startup script records the first draw of the 3D view). Four runs each, the first
dropped (every program was slower on its first run, files not yet in memory):

| Build | Runs 2–4 | Mean |
|---|---|---|
| Working build with DLSS, `cycles_dlss_lazy_check` on | 3.10, 3.10, 3.09 s | **3.10 s** |
| Same build, switch off | 4.31, 4.28, 4.44 s | 4.34 s |
| Official 5.3.1 | 4.13, 4.12, 4.25 s | 4.17 s |
| Release 0.1.1 (no DLSS) | 3.11, 3.10, 3.17 s | 3.13 s |

So the switch brings back what DLSS costs at startup: the build with DLSS starts as fast as
0.1.1 without it. The 0.2 s between the switch-off build and official is not explained.

DLSS viewport (factory settings, default cube plus a sphere and a floor, Rendered view, preview
denoiser DLSS, CUDA, screenshot of the 3D view after 12 s). In the Cycles log, all three DLSS runs
(switch on, switch off, official) enable the same DLSS input passes and start NGX the same way.
Compared outside the splash screen, which covers part of the view (mean difference per pixel,
0–255, and share of pixels differing by more than 8):

| Pair | Mean | > 8 |
|---|---|---|
| Switch on against official | 0.07 | 0.00% |
| Switch off against official | 0.04 | 0.00% |
| Switch on against switch off | 0.07 | 0.00% |
| OpenImageDenoise (fork) against official DLSS | 0.45 | 0.43% |

DLSS in FLOW Engine gives official's picture; OpenImageDenoise differs visibly more, so DLSS was
really used. Not done: a GPU final render against 0.1.1 (final renders do not use DLSS).

## Entry 36: hair cards H7, a CUDA kernel without the curve traversal (`cycles_cuda_no_curve_kernel`) (2026-12-18)

Design and source reading: [09_hair_cards_render_study.md](09_hair_cards_render_study.md), sections
"Why curve support costs a scene without curves" and "H7 built and measured".

**Kernels** (CUDA 13.4.1, `sm_120`, official's flags from
`intern/cycles/kernel/device/cuda/CMakeLists.txt`, about 7 min each on one core):
- The regular kernel compiled by the fork is the same as official's `kernel_sm_120.cubin` in all
  630 ELF sections except NVIDIA's tool note (it recorded an extra `-v`, used only to print
  register counts; `compile_cuda_kernel.bat` does not pass it).
- The variant (`-D __KERNEL_FORK_NO_CURVE_TRAVERSAL__`): `intersect_closest` 153 → 125 registers,
  `intersect_shadow` 153 → 112.

**Change** (commit `5257c7f587f`): `kernel/bvh/bvh.h` leaves the curve variants of the closest-hit
and transparent-shadow traversals out when the define is set (without it, the same code as
stock). `device/cuda/device_impl.cpp` loads `lib/kernel_fork_nocurves_sm_XY.cubin.zst` beside
the regular kernel if the build has it for the card (plain CUDA only, not OptiX, not adaptive
compilation), writes every launch parameter to both modules, and from the uploaded `KernelData`
(`bvh.have_curves`) decides which module's functions the queue launches. New
`fork/scripts/compile_cuda_kernel.bat`; `build_unattended.bat` copies `fork_kernels\kernel_fork_*`.

**Hair card scene** (the scene of entries 32 to 34, CUDA, 512 samples, courtyard HDRI, runs
alternated on/off/off/on/on/off; the scene file's checksum and date unchanged afterwards):

| Run | Variant (switch on) | Official kernel (switch off) |
|---|---|---|
| 1 | 46.27 s | 53.17 s |
| 2 | 46.15 s | 53.36 s |
| 3 | 46.06 s | 54.43 s |
| Mean | **46.16 s** | 53.65 s |

−7.5 s, −14% sampling time. The log shows the variant loaded and launched in every "on" run and
not at all in the "off" runs.

Image, full-size 32-bit float, `test_gpu_render.py compare` (mean difference / largest):

| Pair | Mean | Largest |
|---|---|---|
| off 1 vs off 2, off 2 vs off 3 | 0.83e-6, 0.45e-6 | 0.025, 0.045 |
| on 1 vs on 2, on 2 vs on 3 | 0.86e-6, 0.81e-6 | 0.045, 0.027 |
| off vs on, runs 1, 2, 3 | 0.83e-6, 0.62e-6, 0.91e-6 | 0.045, 0.026, 0.045 |

Within the run-to-run spread, unlike the whole-feature kernel of entry 34 (1.9e-6 to 2.3e-6).

**`test_no_curve_kernel.py`** (generated scene, 64 samples, CUDA): the variant runs for the mesh
scene with the switch on, not with it off, and not for the scene with particle hair. Mesh scene on
against off 3.1e-8 mean, the same as two "on" runs. The hair scene is not reproducible between two
runs of the same build (0.0085 mean with the switch off twice, probably the particle hair), and on
against off is the same (0.0087). `run_checks.sh` against the stock Clang build: all OK.

Not tested: the viewport, where one device stays loaded while curves are added or removed (the
choice is made on every scene data upload, so it should follow; not tried), multi-GPU, other card
generations (no variant compiled yet; without one nothing changes). H2 turned out larger than
planned, see the study.

**Addendum, same day: kernels for other cards.** `compile_cuda_kernel.bat sm_75` and `sm_86`
(about 4 min each, both at once; RTX 20, GTX 16, RTX 30 and RTX 40, which loads `sm_86`). Checked
without such a card: each has the same CUDA release (13.4.59) and target in its tool note as
official's kernel for that architecture, and the same 78 kernel functions. Not run on those cards.
The older architectures official ships (`sm_50` to `sm_70`) are built with CUDA 12.9.1, which is
not on the build machine; they keep the official kernel.

## Entry 37: version 0.1.2 packaged (2026-12-21)

New since 0.1.1: `cycles_shadow_skip_unused_nodes` (entry 32) and `cycles_cuda_no_curve_kernel`
with kernels for `sm_75`, `sm_86` and `sm_120` (entry 36). `cycles_dlss_lazy_check` (entry 35) is in
the code but does nothing, because the release is built without DLSS (licence questions, plan 10):
`build_unattended.bat` has a new argument `nodlss` for that.

**The program is called `FLOW Engine.exe`** in the release, the launcher `FLOW Engine Launcher.exe`
(asked for by the developer: `blender.exe` was confusing). Commit `f0e0b226806`: the places in the
code that look for their own file name (taskbar pinning, file association, console window, launcher,
restart from the crash dialog, system info script) accept both names; build folders keep Blender's.
`fork/scripts/package_release.py` renames, packages, zips and checks. Started in the background
through both programs, and the system info script: OK. Not tried: taskbar pinning, file association.

Clang build of `f0e0b226806`, `_cycles.with_dlss` False. The file list is 0.1.1's plus the three
kernels, with the two renamed programs. `FLOW-Engine-0.1.2-windows-x64.zip`, 389.6 MB.

Checks on the unpacked zip, CPU: `run_checks.sh` against the stock Clang build all OK. Cycles CPU
image of `test_shadow_skip.py`, 64 samples: 0 of 614,400 values differ from the official 5.3.1
download.

GPU, 0.1.2 against the 0.1.1 release (made with the zip of the same day before the rename; Cycles
code and kernels are the same). Hair card scene of entry 36, CUDA, 512 samples, order new, old, old,
new:

| | Run 1 | Run 2 |
|---|---|---|
| 0.1.1, sampling | 62.26 s | 57.72 s |
| 0.1.2, sampling | 47.96 s | 47.63 s |

0.1.2 is faster in both runs, but the 0.1.1 times are 4.5 s apart and slower than on earlier days
(53 to 55 s), so no percentage is taken from them; entry 36 has the reliable figure (-14%). Mean
image difference 0.1.1 against 0.1.2: 1.2e-6 and 1.0e-6; two runs of the same version: 0.7e-6
(0.1.1) and 1.4e-6 (0.1.2). `test_gpu_render.py` scene, 0.1.1 against 0.1.2: mean 1e-8 on OptiX and
on CUDA. `test_no_curve_kernel.py`: OK. The scene file is unchanged.

**Does the program name matter to the graphics driver?** Graphics drivers can keep settings per program
name, so the packaged 0.1.2 was compared with a copy of itself named `blender.exe`. Production scene in a
window on the invisible desktop, 12 s warm-up, 15 s play, order new, old, old, new; hair card scene
on CUDA, one run each:

| | `FLOW Engine.exe` | `blender.exe` |
|---|---|---|
| Evaluate, median | 19.4, 19.4 ms | 19.7, 19.4 ms |
| Draw, median | 12.2, 9.0 ms | 9.5, 9.3 ms |
| Frame rate | 24.0, 24.0 fps | 24.0, 24.1 fps |
| Hair card scene, sampling | 48.58 s | 48.61 s |

No effect found: the 12.2 ms was the first run of the four and did not come back. No frames skipped.

## Entry 38: 0.1.2 against official 5.3.1 on an animation scene, and what H1 does with the texture cache (2026-12-22)

A finished character animation of the user's (283 rendered objects, hair curves and particle hair,
1280 x 1280, 215 samples, motion blur, OpenImageDenoise, persistent data, texture cache on). Rendered
in the background on the RTX 5070 Ti with the file's settings and the OptiX device set in the
preferences: five consecutive frames, then the first again. 0.1.2 is the release zip, official is the
downloaded 5.3.1. The file was locked against writing and is unchanged. Images were compared by
script only.

| | 0.1.2 | Official 5.3.1 |
|---|---|---|
| Frames 2 to 5, average (render and write) | 32.1 s | 32.2 s |
| First frame after start, repeated run | 40.8 s | 41.2 s |
| Highest GPU memory in use, whole system | 10,694 MiB | 10,705 MiB |

**No speed difference on this scene.** Expected: `cycles_cuda_no_curve_kernel` needs CUDA and a scene
without curves. GPU memory did not grow over the frames. The very first run (0.1.2) took 112 s for its
first frame: OptiX prepared its kernels for 65 s, once. The OptiX kernel files of both versions are the
same, and every later run in either version took 0.02 s for it. That run also wrote 125 texture cache
files to the cache folder set in the preferences, as any render with "Auto Generate" does.

**Images.** No pixel differs by more than 8/255. Pixels that differ by more than 1/255, first frame:

| Pairs | Share of pixels |
|---|---|
| Same version, or official against 0.1.2 with `BLENDER_FORK_DISABLE=all` | 0.03 to 0.05% |
| 0.1.2 with its switches on against any of the others | 0.09 to 0.10% |

So a switch had an effect. CPU renders of one frame (256 x 256, 8 samples, no denoising), values that
differ out of 262,144:

| Pair | Texture cache on | Texture cache off |
|---|---|---|
| Official twice, 8 threads | 47% | 8% |
| Official twice, 1 thread | 0 | not run |
| 0.1.2, all switches off against only `cycles_shadow_skip_unused_nodes` off, 1 thread | 0 | not run |
| 0.1.2, that switch on against off, 1 thread | 24% | **0** |

- The switch is `cycles_shadow_skip_unused_nodes` (H1). It computes the right transparency: without the
  texture cache the image is bit-identical.
- With the cache on, the image depends on which texture tiles are loaded when. Official varies
  between its own runs for that reason too. H1 looks up fewer textures, so the tiles load differently. Why a
  missing tile changes a value at all is Cycles' behaviour and was not traced in the source.
- Direction: on the GPU, H1 on minus official is -2e-7 in mean brightness, two official runs differ by
  2e-6. On the CPU probe H1 on is 0.03% brighter on average (0.39335 against 0.39322); the same render
  without the texture cache is at 0.3954, so the cache itself matters far more.
- Evaluated meshes (positions, normals, matrices of 162 mesh objects) are identical with the switches on
  and off.

The earlier check of H1 (entry 32) did not cover the texture cache. "Identical image" in the README and
the roadmap is corrected. To exclude the effect: `BLENDER_FORK_DISABLE=cycles_shadow_skip_unused_nodes`,
or switch the texture cache off.
