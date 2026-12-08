# Render pipeline study (Cycles animation render)

Read from the source of the fork at official 5.3.1, on 2026-12-08. **Nothing here is measured
yet.** Earlier source surveys in this project were wrong more than once, so every candidate
below is to be measured on a real render before any code is written.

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

None of this has been measured on a render.

## How to measure, with what Blender already has

No code changes needed for a first breakdown:

- `blender -b file.blend --cycles-print-stats -f <frame>` prints Cycles' own timing report for
  scene preparation, stage by stage (`cycles/blender/session.cpp:442-452`).
- `--log "render,cycles" --log-level debug` logs "Total time spent synchronizing data"
  (stage 3), "Total render time" and "Render time (without synchronization)".
- The fork's frame log and switches (`BLENDER_FORK_DISABLE`) compare stage 2 with and without
  the fork's changes.
- Two frames in a row with Persistent Data off and on show what the per-frame rebuild costs.

A first measurement plan, on the production scene, a few frames, GPU:

1. Default settings: total per frame, and the split into stages 2, 3, 5, 6, 7, 10.
2. The same with Persistent Data on.
3. Both again with `BLENDER_FORK_DISABLE=all`, to see what the fork already gives.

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

## Measurement tools, prepared and not yet run

- `fork/tests/bench_render.py` renders a few frames of an existing file in the background and
  times each frame from Blender's render handlers: the whole frame, everything until the
  render is done, and saving. It can switch Persistent Data on or off and lower the sample
  count for the run only. Images go to a separate folder; the file is never saved.
- `fork/tests/analyze_render_log.py` reads the log of that run and adds what Cycles reports
  itself: export time, engine total, sampling, and the scene preparation report.

Both are syntax-checked only. The log wording they look for was taken from the source and has
not been seen in a real log yet.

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

- How the time actually splits on the production scene. Everything above is ranked by
  reading, and the ranking will change after the first measurement.
- How much of stage 2 at render settings differs from the viewport: render-level
  Subdivision, hair child counts and modifiers enabled only for render can make it much
  heavier than the 18 ms measured for playback.
- Whether Persistent Data has side effects in this scene (memory on a 16 GB card, add-ons that
  assume a fresh scene per frame).
- The GPU side of stage 5 (upload, OptiX builds) was read only at the top level.
