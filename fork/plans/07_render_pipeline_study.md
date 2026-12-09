# Render pipeline study (Cycles animation render)

Read from the source of the fork at official 5.3.1, on 2026-12-08. Earlier source surveys in
this project were wrong more than once, so every candidate below is to be measured on a real
render before any code is written.

**Measured on the GPU on 2026-12-09:** see [Measured on the GPU](#measured-on-the-gpu-2026-12-09)
below. In short: on the production scene, Persistent Data saves 4.1 s per frame. Outside
sampling, the largest stages are preparation (mostly texture loading), then compositor and
saving, then export. The fork's existing changes give 0.1 s per frame in rendering.

**Decision (2026-12-09): the candidates R1 to R11 are shelved for now.** At the file's 350
samples, sampling is 93% of the frame. The next render work is inside sampling: hair cards,
[09_hair_cards_render_study.md](09_hair_cards_render_study.md).

This replaces section C of [02_optimization_candidates.md](02_optimization_candidates.md) as
the starting point for render work; the candidates there were checked again and are carried
over below.

## What happens for one frame of an animation

| # | Stage | Where | Runs on |
|---|---|---|---|
| 1 | Frame handlers, scene frame set | `render/intern/pipeline.cc` (`RE_RenderAnim`) | main render thread, Python |
| 2 | **Scene evaluation** in a render dependency graph: animation, drivers, rigs, shape keys, all modifiers at render settings | `render/intern/engine.cc` (`engine_depsgraph_init`) | all cores, like the viewport |
| 3 | **Export to Cycles**: every object, mesh, hair system, material, light | `intern/cycles/blender/sync.cpp`, `object.cpp`, `mesh.cpp`, `curves.cpp`, `shader.cpp` | objects in parallel; inside one mesh or hair system, one core |
| 4 | Motion blur: stages 2 and 3 again for every motion step, then stage 2 once more to restore the centre frame | `intern/cycles/blender/object.cpp:646-677` | as 2 and 3 |
| 5 | **Cycles scene preparation**: shader compile, textures, displacement and adaptive subdivision, acceleration structure (BVH), light tree, volume octrees, upload to the GPU | `intern/cycles/scene/scene.cpp` (`Scene::device_update`), `geometry.cpp`, `image.cpp`, `svm.cpp` | mostly parallel per geometry, image and shader |
| 6 | **Sampling** (the actual render) | `intern/cycles/integrator/` | render device |
| 7 | Denoising | `intern/cycles/integrator/denoiser*` | denoise device |
| 8 | Result back to Blender: every pass copied into the render result | `intern/cycles/blender/output_driver.cpp:77-114` | one core |
| 9 | Compositor and Sequencer, if used | `render/intern/pipeline.cc` (`do_render_compositor`) | CPU or GPU compositor |
| 10 | **Save the image** | `render/intern/pipeline.cc:2268` (`do_write_image_or_movie`) | one core for PNG; EXR is threaded |

Stages 2 to 5 and 8 to 10 are "time outside sampling". On a GPU render of a heavy character
scene with few samples and denoising, they can be a large share of the frame.

## The setting that changes everything: Persistent Data

Render → Performance → Persistent Data, off by default.

| | Persistent Data off (default) | Persistent Data on |
|---|---|---|
| Dependency graph | A **new graph is built and evaluated from nothing for every frame**, then freed (`engine.cc`: `engine_keep_depsgraph`, `engine_depsgraph_exit`) | Kept; a frame change evaluates only what changed, like viewport playback |
| Cycles session | **Freed and created again every frame** (end of `RE_engine_render` in `engine.cc`; `BlenderSession::reset_session` in `cycles/blender/session.cpp`): device and GPU context, kernels loaded again, every texture read again, every BVH built again | Kept; only changed data is re-exported and rebuilt |
| Memory between frames | Low | The whole scene stays in memory twice (Blender's and Cycles') |

So with the default, a 250 frame animation pays the full first-frame cost 250 times. For a
scene with 17,000 shape keys and 40,000 drivers that first evaluation alone is seconds.

## What the fork's existing changes already do for rendering

All of them are in scene evaluation (stage 2), so they apply to renders as well, without any
new code:

- Corrective Smooth on all cores, shape keys in one pass, mesh custom properties not copied:
  apply to every frame's evaluation, with or without Persistent Data.
- Subdivision on the CPU threaded (`subdiv_threaded_refine`): applies when Cycles asks for the
  subdivided mesh at export.
- The caches that reuse the previous result (`subdiv_reuse_structure`, `orco_subsurf_cache`,
  `particle_keep_tessfaces`, `skip_constant_animation`): only help **with Persistent Data
  on**, because without it the graph that holds them is thrown away after every frame.

Measured on the GPU (below): 0.1 s per frame, all of it in export, with Persistent Data off and
on alike. Scene evaluation of this scene's render layer is only 0.4 s per frame (0.9 s on the
first frame), so there is little left for stage 2 to gain in rendering.

## How to measure, with what Blender already has

No code changes needed for a first breakdown:

- `--cycles-print-stats` (after `--` on the command line; before it, Blender takes it for a
  file name) prints Cycles' "Update statistics". **Measured: not usable for this.** It is
  printed once per frame before the upload starts (`scene.cpp`, `Scene::device_update`), so it
  shows about 0.06 s and nothing for geometry or images. The time stamps of the render's
  progress lines in the log give the split instead (see `analyze_render_log.py`).
- `--log "render,cycles" --log-level debug` logs "Total time spent synchronizing data"
  (stage 3), "Total render time" and "Render time (without synchronization)".
- The fork's frame log and switches (`BLENDER_FORK_DISABLE`) compare stage 2 with and without
  the fork's changes.
- Two frames in a row with Persistent Data off and on show what the per-frame rebuild costs.

A first measurement plan, on the production scene, a few frames, GPU (done on 2026-12-09,
results below):

1. Default settings: total per frame, and the split into stages 2, 3, 5, 6, 7, 10.
2. The same with Persistent Data on.
3. Both again with `BLENDER_FORK_DISABLE=all`, to see what the fork already gives.

## Measured on the GPU (2026-12-09)

**Setup.** Fork built with Clang (passes all checks against stock). RTX 5070 Ti, **CUDA**
(the device the user's preferences select; OptiX not measured). Production scene, frames
168 to 170 of 40 to 299, 1920 x 2880, PNG, compositor on, no denoising, no motion blur, no
particle systems, 36 objects. 64 samples for the comparison runs; one frame at the file's own
350 samples. Background render (`blender -b`), the scene never saved. Tools:
`bench_render.py` and `analyze_render_log.py` (see below).

**Caveat: textures incomplete.** The scene's texture folders had moved. 604 of its 1,053 image
paths were redirected in memory; 55 textures the render uses could not be found. Texture loading
and sampling are therefore somewhat lower than for the complete scene.

**Stages** (mean of frames 2 and 3 of each run, seconds per frame; whole frame includes saving):

| Run | Whole | Evaluation (2) | Export (3) | Preparation (5) | Sampling (6) | Result, compositor, save (8 to 10) |
|---|---|---|---|---|---|---|
| A: Persistent Data off, fork | 23.40 | 0.44 | 1.17 | 2.94 | 16.96 | 1.91 |
| A repeated | 23.44 | 0.42 | 1.18 | 2.95 | 17.03 | 1.86 |
| B: Persistent Data on, fork | 19.30 | 0.08 | 0.14 | 0.59 | 16.93 | 1.57 |
| C: Persistent Data off, `BLENDER_FORK_DISABLE=all` | 23.52 | 0.46 | 1.25 | 2.97 | 16.95 | 1.89 |
| D: Persistent Data on, `BLENDER_FORK_DISABLE=all` | 19.41 | 0.08 | 0.27 | 0.66 | 16.94 | 1.48 |
| 350 samples, Persistent Data off, fork (one frame) | 100.43 | 0.92 | 1.22 | 2.97 | 93.31 | 2.02 |

Saving the PNG alone (Blender's own "Saving:" figure) is 0.65 to 0.73 s of the last column.

- **Spread:** run A and its repeat differ by 0.04 s per frame (0.2%).
- **Persistent Data (A against B): -4.1 s per frame**, 17.5% at 64 samples, about 4% at 350.
  Preparation -2.35 s, export -1.03 s, evaluation -0.36 s, result/compositor/save -0.34 s.
  Sampling unchanged. GPU memory with it on was not recorded.
- **The fork (A against C, B against D): -0.12 and -0.11 s per frame**, all in export. Small,
  but three times the spread and the same direction in every frame pair.
- **First frame:** 0.6 to 1.7 s slower than later frames (evaluation 0.9 s instead of 0.4 s).
  The GPU kernels were already cached, so there was no long kernel compile.
- **Sampling share:** 72% of the frame at 64 samples with Persistent Data off, 88% with it on,
  93% at the file's 350 samples.

**What preparation consists of** (frame 169 of run A, from the progress lines): texture
loading 1.73 s, warnings for the missing textures 0.31 s (would not exist in a complete scene),
mesh update 0.25 s, BVH builds 0.31 s, the rest about 0.3 s, including loading the GPU kernel,
which the log shows **every frame** with Persistent Data off. With Persistent Data on only the
mesh update and BVH builds (about 0.6 s) are left.

**Ranking after the measurement** (Persistent Data off, the default; 6.4 s per frame outside
sampling):

1. **Preparation, 2.9 s → R1.** Texture loading and the kernel load are repeated every frame
   because the session is freed. Persistent Data removes 2.35 s of it; R1's idea, keeping the
   device, kernels and textures without keeping the whole scene, targets that part. Texture
   loading itself is parallel already (as read), so the gain is in not repeating it.
2. **Result, compositor and saving, 1.9 s → R6 and R7.** Saving is 0.65 s (R6). The other
   1.2 s is handing the result back plus the compositor; how it splits between R7's copies and
   the compositor itself was not measured. With Persistent Data on this becomes the largest
   stage outside sampling.
3. **Export, 1.2 s → R2.** R3 does not apply to this scene (no particle hair).
4. Evaluation, 0.4 s: too small for a render candidate here.

Not visible in this scene: R4 (motion blur off), R5, R8, R10 (no measurable volume
preparation), R11 (EEVEE). R9 is small here: all BVH work is 0.3 s, and the run used CUDA.

The CPU-only first try (2026-12-07, frames 100 to 102, 32 samples, in
[05_playback_work_log.md](05_playback_work_log.md)) gave the same picture for export (1.2 to
1.5 s) and evaluation; its preparation figure (0.45 s) was without a GPU upload.

## Candidates, in the order I would measure them

"Identical" means the rendered pixels do not change.

| # | Candidate | What the code does today | Size | Identical? |
|---|---|---|---|---|
| R1 | **Make the cost of the default visible, or keep more between frames by default** | Persistent Data off rebuilds everything per frame (see above). A fork option could keep the GPU device, kernels and textures while still freeing the scene, to get most of the gain at little memory cost. | Medium | Yes. Uses more memory between frames; behind a switch. |
| R2 | **Mesh export in parallel inside one mesh** | `cycles/blender/mesh.cpp` (1,242 lines) has no parallel loop. Objects are exported in parallel, but a scene of two or three very dense characters uses two or three cores. | Medium | Yes, if the order of writes is kept. |
| R3 | **Particle hair export in parallel** | `cycles/blender/curves.cpp` has no parallel loop either: one loop over every strand and key. A mesh with particle hair is also exported on the main thread, not in the pool (`object.cpp:519-534`). | Medium | Yes, if arithmetic order is kept. |
| R4 | **Motion blur: skip the last evaluation that only restores the centre frame** | After the last motion step the scene is evaluated once more at the centre frame (`object.cpp:677`), although the data is exported already. | Small to medium | Pixels yes. It changes how often frame handlers run, which add-ons can see: needs care. |
| R5 | **Only re-convert materials that changed** | An animated image or any shader change re-converts and recompiles more than the one material. | Medium | Yes. |
| R6 | **Save frames in the background** | The next frame waits for the file to be written; PNG compression is single-threaded. EXR is already threaded. | Medium | Yes, if handler order and error reporting are kept. |
| R7 | **Fewer copies when Cycles hands back the result** | Every pass is copied into a temporary buffer, then into the render result (`output_driver.cpp:102-113`), on one core. | Small | Yes. |
| R8 | **Adaptive subdivision topology kept between frames** | Rebuilt on every geometry update. Only matters with adaptive subdivision. | Medium | Yes. |
| R9 | **OptiX: do not rebuild unrelated geometry** | A change in one mesh's size can cause later geometry to be rebuilt. | Medium | Yes. |
| R10 | **Volume preparation** | A fixed 128-cell grid with 16 shader samples per cell, per volume object (measured on 2026-12-07: 0.5 to 3 s per object depending on the shader). A lower resolution for small objects is a TODO in Blender's own code. | Small to medium | No: fewer cells changes the octree, though not the converged image. Would need its own rule. |
| R11 | **EEVEE: keep the render instance between frames** | Recreated every frame. | Large | Uncertain. |

Already parallel and probably not worth touching: texture loading, shader compilation, BVH
builds per geometry, object and light updates.

## Measurement tools

- `fork/tests/bench_render.py` renders a few frames of an existing file in the background and
  times each whole frame from Blender's render handlers. It can switch Persistent Data on or
  off, lower the sample count and start in the middle of the frame range, for the run only.
  Images and compositor File Output nodes go to a separate folder; textures that moved can be
  redirected in memory (`BENCH_RENDER_REMAP`); the file is never saved. Its own "save" column
  is always about 0: `render_post` and `render_write` both run after the image is written.
- `fork/tests/analyze_render_log.py` reads the log of that run: Cycles' export, engine total
  and sampling figures, the split by progress-line time stamps (evaluation, export,
  preparation, sampling, result/compositor/save), the save time from Blender's "Saving:"
  line, and the device lines that show which GPU and backend rendered.

Both were used for the GPU measurement on 2026-12-09.

## Design notes for the export candidates (R2, R3)

**Mesh export (R2).** `create_mesh` in `cycles/blender/mesh.cpp` fills arrays whose final size
is known up front (`resize_mesh`), in plain loops: one over vertices for positions, one for
vertex normals, one over triangles for indices, smooth flags and shader indices, one for
corner normals, then one per attribute (UV maps, colours, generic attributes). Every loop
writes element `i` from input element `i`, so each can become a parallel loop with no change
in what is written. Motion blur vertex positions and the undeformed coordinates are the same
kind of loop. The work is about a dozen loops in one file, behind one switch.

**Particle hair export (R3).** `ExportCurveSegments` in `cycles/blender/curves.cpp` already
counts curves and keys first and resizes once, then fills key positions, radii and the
per-key attribute in a nested loop that carries two running counters. Making it parallel
needs the per-curve first-key offsets computed first (a running sum), after which each curve
can be filled independently. The data it reads is gathered by `ObtainCacheParticleData`,
which asks the particle system for every key of every strand through Blender's API and
appends to growing arrays; that part is the harder one, and probably the larger cost.

A mesh that has particle hair is exported on the calling thread, not in the pool
(`object.cpp`, `sync_hair`), because the hair export uses the particle system through
Blender's API. Whether that restriction is still needed has to be checked before touching it.

## What I do not know yet

- OptiX: the measurement used CUDA. OptiX would change sampling and the BVH builds.
- How the 1.2 s after sampling splits between handing the result back (R7) and the compositor.
- The scene with all its textures: 55 were missing, so texture loading is somewhat low.
- Whether Persistent Data has side effects in this scene (memory on a 16 GB card, add-ons that
  assume a fresh scene per frame). Its time gain is measured; its memory cost is not.
- Other scenes: this one has no particle hair, no motion blur and no volumes, so R3, R4 and R10
  could not be judged here.
