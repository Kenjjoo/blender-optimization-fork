# Playback survey: why 24 fps is not stable

> **What became of this (2026-12-09): historical.** Done: P1 variant b (`skip_constant_animation`, work log entry 4), P4 (`nodes_animation_not_time_dependent`, entry 6), T8 (`autosave_skip_playback`, entry 1), the redraw part of P3 (`python_unchanged_write_no_redraw`, entry 21). Dropped: T2 (entry 2), P2 (entry 5). T1 was measured and is not what limits the test scene (entry 7). Open items are on [../ROADMAP.md](../ROADMAP.md).

Status: **source reading only. Nothing is measured, nothing is implemented.**
Based on `blender-v5.3-release` at `d76c863a8a2`. Two source surveys (playback loop and
timing; per-frame evaluation). Paths are relative to `source/blender/` unless they start with
`intern/` or `scripts/`. "Identical" means bit-for-bit the same results as stock, with the
Python API and `.blend` format untouched.

Symptom: playback sometimes cannot hold a stable 24 fps even with one character barely moving.

## Two separate problems

1. **Cost per frame.** As soon as a rig has any animation, Blender recomputes almost the whole
   character on every frame, whether or not any value changed (section P).
2. **Pacing.** Even when a frame is computed in time, when it reaches the screen is uneven
   (section T). This can look like stutter at a "full" frame rate.

## How one frame is produced

Timer fires → frame number is advanced → scene is evaluated synchronously → regions are
tagged → everything is drawn and presented, all in one pass of the main loop
(`windowmanager/intern/wm.cc:634-649`, `editors/screen/screen_ops.cc:6560`,
`editors/screen/screen_edit.cc:2049-2068`). The timer itself is sound: it uses a
high-resolution clock, a grid anchored at playback start (no drift), and a high-resolution
sleep (`windowmanager/intern/wm_window.cc:2159-2271`, `blenlib/intern/time.cc:30-87`).

## P. Cost per frame during playback

| # | Finding | Evidence | Fix sketch | Size | Identical? |
|---|---|---|---|---|---|
| P1 | **Any non-empty Action re-runs the whole character every frame.** What to recompute is decided from the graph's shape before anything is evaluated. One keyed bone leads to: the object's animation → all its drivers and properties → the whole pose → every shape-key driver reading it → every skinned mesh's full modifier stack → hair. The only "value unchanged" check skips a single write and stops nothing downstream. | `depsgraph/intern/builder/deg_builder_relations.cc:1621-1624, 1650-1653, 1688-1694, 1792-1794, 1866-1882`; `depsgraph/intern/eval/deg_eval.cc:279-310`; `blenkernel/intern/anim_sys.cc:472-481` | (a) Skip the link when the object's slot in the Action has no curves. (b) Skip the time link when every curve is flat. (c) Let operations report "output unchanged" and skip children whose inputs are all unchanged. | a: S, b: M, c: L | a, b: yes. c: yes in principle, but relations missing today are currently hidden by the over-evaluation. |
| P2 | **F-curve evaluation repeats work per curve per frame**: path resolution with no cache, several allocations, a hash map of results, then a second resolve on the original data. | `animrig/intern/evaluation.cc:146-232`; `blenkernel/intern/anim_sys.cc:356-395, 563` | Cache the resolved target per curve; direct-write fast path for one layer and one strip. | S–M | Yes. |
| P3 | **A frame-change handler that writes any property doubles the work**: every Python property write tags an update even if the value is the same, which forces a second evaluation pass and a full re-copy of that object with all its drivers. | `python/intern/bpy_rna.cc:2290-2292`; `makesrna/intern/rna_access.cc:2572-2586`; `blenkernel/intern/scene.cc:2924-2934` | First check which add-ons register `frame_change` handlers. A core change would alter behaviour add-ons rely on. | – | Not safely. Diagnose, do not patch. |
| P4 | **One time-dependent modifier re-runs the whole modifier stack.** Always: Collision, Cloth, Soft Body, Fluid, Dynamic Paint, Build, Wave, Explode, Surface. Conditionally: Geometry Nodes when the node group has *any* animation data (drivers count), Displace/Warp/Vertex Weight with an animated texture, Mesh Cache. | `depsgraph/intern/builder/deg_builder_relations.cc:974-977`; `nodes/intern/dependencies.cc:275-285`; `blenkernel/intern/texture.cc:600-613` | Do not treat node-group drivers as time dependence when the driver relation already covers it. | S | Yes (needs a check of driver-to-socket relations). |
| P5 | **IK trees are built and freed on every evaluation**; every B-bone recomputes its segments. | `blenkernel/intern/armature_update.cc:847-862, 977-993, 1053-1064`; `ikplugin/intern/iksolver_plugin.cc:597-608` | Keep IK trees until a rebuild is needed. | M | Yes, with correct invalidation. |
| P6 | **NLA is rebuilt from scratch every frame**, including strips not active at this frame. Only if NLA tracks exist. | `blenkernel/intern/anim_sys.cc:1112-1135, 2886-2890, 2957-2978, 3348-3372` | Keep the channel set across frames. | S–M | Yes. |
| P7 | **Every dependency graph is time-tagged**, not only the playing one. Only matters with several windows, view layers or scenes. | `depsgraph/intern/depsgraph_tag.cc:873-878`; `windowmanager/intern/wm_event_system.cc:507-540` | Tag only the played graph. | S | Yes, except scenes sharing time with strips. |
| P8 | **Local Collections re-synced on every update**, no dirty flag. Only with Local Collections enabled in a viewport. | `blenkernel/intern/layer.cc:1064-1081, 1885-1911` | Add a dirty flag. | S | Yes. |
| P9 | **Always-on time sources**: every Grease Pencil object, an idle rigid body world, volume and image sequences. | `depsgraph/intern/builder/deg_builder_relations.cc:2301-2306, 2861-2867` | Link time only when there is something to animate. | M | Yes, with invalidation on edits. |

Related items already listed in `02_optimization_candidates.md`: B2–B4 (driver overhead),
B8–B9 (all drivers and the whole pose re-run), B10 (GPU buffers rebuilt), B7/B11/B12 (hair).
P1 is the playback-side version of the same root cause as B9.

Already fine: animated objects are not re-copied per frame; empty handler lists cost nothing;
sound skips its object loop without speakers; motion paths are not recomputed during playback.

## T. Pacing: when the frame reaches the screen

| # | Finding | Evidence | Fix sketch | Size | Affects |
|---|---|---|---|---|---|
| T1 | **Frame timing is not linked to the display refresh.** A frame appears at "timer + evaluation + draw + present". Any variation in evaluation time shows directly as jitter. At 60 Hz, 24 fps needs an uneven 2/3 cadence; 120, 144 and 240 Hz divide evenly (5, 6, 10 refreshes per frame); 165 Hz never does. | `editors/screen/screen_edit.cc:1973`; `windowmanager/intern/wm_window.cc:2194` | Make pacing aware of the refresh: lock the grid to whole refreshes when the rate divides evenly. | L | Stability |
| T2 | ~~"Frame Dropping" skips frames even when the PC keeps up.~~ **Tested and not confirmed.** Because the timer runs on a fixed grid, the lag counter tracks real lateness and only skips when a frame is a full frame late. A signed-lag change was built and measured with `fork/tests/test_frame_drop.py`: 0 skipped frames in 30 s with and without it, also with a random 0–25 ms load per frame. Dropped. | `editors/screen/screen_ops.cc:6626-6645` | None needed. | – | – |
| T3 | **"Sync to Audio" reads a clock that moves in steps of tens of ms**, so frames repeat or skip. It is used even with no sound strips, and it is the default sync mode for scenes created from built-in defaults, so a file can be in this mode unnoticed. | `editors/screen/screen_ops.cc:6604-6607`; `blenkernel/intern/sound.cc:1266-1283`; `extern/audaspace/` SoftwareDevice and WASAPIDevice | Interpolate the audio clock between updates, or drive frames from the timer and use audio only for drift. | M | Stability |
| T4 | **Vulkan picks its present mode itself** (Mailbox, else FIFO) and waits for a swapchain image before drawing. On drivers that fall back to FIFO, that wait can run to the next refresh. Vulkan is the default backend on Windows. | `intern/ghost/intern/GHOST_ContextVK.cc:1013-1062, 1343-1386`; `windowmanager/intern/wm_draw.cc:1746` | Acquire after recording; add a present-mode option for tests. | M | Stability, average |
| T5 | **Every window is fully composited and presented every frame**, even windows not showing the animation. Each present can wait on its own refresh. | `editors/screen/screen_ops.cc:6455-6493, 6750-6777`; `windowmanager/intern/wm_draw.cc:1187-1233, 1728-1756` | Only redraw windows where something was tagged. | S | Both, with several windows |
| T6 | **Timeline header and every animation editor's playback footer are rebuilt in Python every frame.** | `scripts/startup/bl_ui/space_time.py:40-115`, `space_dopesheet.py:199-230, 351` | Redraw without rebuilding the layout. Add-ons appending to those headers would be drawn less often. | M | Average |
| T7 | **A maximised Dope Sheet/Graph/NLA editor, and the Drivers editor, fully redraw every frame** (keyframes and channel list). Non-maximised editors only redraw the playhead. | `editors/screen/screen_ops.cc:6525-6547` | Draw the playhead as an overlay in those cases too. | M | Average |
| T8 | **Autosave can fire in the middle of playback** and writes the file on the main thread. It only postpones for modal operators, and playback is not one. | `windowmanager/intern/wm_files.cc:2477-2501` | Postpone while playback is running. | S | Stability (periodic spike) |
| T9 | **The update and sound path runs on every loop pass**, about every 5 ms between frames, including a write of the camera position into the audio system. | `windowmanager/intern/wm_event_system.cc:539, 832`; `blenkernel/intern/sound.cc:1507-1512` | Skip when nothing is tagged; push sound properties only on frame change. | S | Average (small) |
| T10 | **A step where the frame number does not change still costs a full frame** (Sync to Audio mode). | `editors/screen/screen_ops.cc:6740-6777` | Skip evaluation and redraw. Frame-change handlers would no longer fire for repeated frames. | S | Average |
| T11 | **The FPS readout measures timer ticks, not frames on screen.** It cannot show T1, T4 or T5, and under-reports in Frame Dropping mode. | `editors/screen/screen_ops.cc:6783`; `editors/scene/scene_fps.cc:57-126` | Also record present times. | S | Diagnosis |

Speculative, lower confidence: Windows may deprioritise the process during plain playback
(`windowmanager/intern/wm_jobs.cc:180-195`); mouse movement over the window adds redraws
between frames.

## What to measure first on the stock build

Each test confirms or rules out one suspect. Change one thing at a time.

| Test | What it tells |
|---|---|
| Timeline → Playback → Sync: compare **Play Every Frame**, **Frame Dropping**, **Sync to Audio** | Stutter only in Frame Dropping → T2. Only in Sync to Audio → T3. In all three → cost per frame (section P) or T1/T4. |
| Start with `--debug-depsgraph-time` and play | Per-operation evaluation times. Shows whether a frame's evaluation fits in 41.6 ms and which operations dominate (P1, P4, P5). |
| Play a scene where the character has **no Action assigned**, then assign an Action with one flat key | If frame cost jumps with nothing moving, that is P1. |
| Preferences → System → Sound: Audio Device **None** | Removes the audio clock → T3. |
| Monitor at 120 or 144 Hz versus 60 Hz; VRR on and off | T1. |
| `--gpu-backend opengl` versus default Vulkan; `--gpu-vsync off` | T4. |
| Close extra Blender windows; un-maximise animation editors; close the Timeline | T5, T6, T7. |
| Preferences → Save & Load → Auto Save off | Regular spikes every few minutes → T8. |
| `--factory-startup` (no add-ons) with the same file | Add-on handlers and panels → P3. |
| Remove or disable Collision / Cloth and Geometry Nodes modifiers on the character | P4. |
| `--qos high` | Windows scheduling. |

## Suggested patches from this survey

Small, low-risk, no add-on-visible change: **T8** (autosave during playback, done), ~~T2~~ (frame
dropping), **T5** (extra windows), **P1a** (empty slot), **P8**. Then **P1b** and **P2**.
**P1c** and **T1** are the large ones and need the measurements first.

## Measurements so far

- **P1 confirmed** (`fork/tests/bench_idle_playback.py`, background mode, 300-bone rig with
  1,794 time-independent drivers and a 150k-vertex skinned mesh, median per frame):
  no animation 0.001 ms, one bone with two identical keyframes 0.62 ms, one bone really moving
  0.63 ms. A flat Action costs the same as a moving one. Background mode has no viewport, so
  these numbers leave out drawing and GPU buffer rebuilds (B10), which come on top.
- **T2 not confirmed**, see the table above.
- **T8 done** (`autosave_skip_playback`).
