# Optimization candidates in stock 5.3

> **What became of this (2026-12-09): historical list.** Done from it: B1 (`corrective_smooth_threaded`), B4 (`driver_unshare_only_shared`), B12 (`orco_subsurf_cache`) and part of B7 (`particle_share_tessfaces`, `particle_keep_tessfaces`). Section C is replaced by [07_render_pipeline_study.md](07_render_pipeline_study.md). Open items are on [../ROADMAP.md](../ROADMAP.md).

Status: **source reading only. Nothing is measured, nothing is implemented.**
Based on `blender-v5.3-release` at `d76c863a8a2`. Three source surveys were run (drivers and
scene updates; modifiers, morphs and hair; render pipeline) and their top claims were
spot-checked against the code. Each item still needs a profile on a real scene before work
starts: reading code shows that work happens, not how many milliseconds it costs.

Paths are relative to `source/blender/` unless they start with `intern/`.
"Identical" means the result is bit-for-bit what stock produces, with the Python API and the
`.blend` format untouched, which is the fork's rule.

## A. Free wins: settings and scene setup, no fork needed

| What | Why |
|---|---|
| Turn on **Render → Performance → Persistent Data** for Cycles animations | Without it, every frame frees the render engine, rebuilds and re-evaluates the whole scene, recreates the GPU context, reloads every texture and rebuilds all BVHs (`render/intern/engine.cc:664`, `intern/cycles/blender/session.cpp:210`). |
| Keep **Subdivision Surface last** in the modifier stack | GPU subdivision only works when Subsurf is the last enabled modifier (`modifiers/intern/MOD_subsurf.cc:173`). A particle system modifier after it forces CPU subdivision every frame. |
| Avoid custom normals / sharp edges on subdivided characters where possible | Split normals also switch GPU subdivision off (`blenkernel/intern/subdiv_modifier.cc:85`). Data Transfer of normals causes this. |
| Prefer driver expressions the fast evaluator accepts | Only numbers, variables, `+ - * /`, comparisons, `and/or/not`, `if/else`, `min/max` and a fixed function list avoid Python (`blenlib/intern/expr_pylike_eval.cc`). `**`, `%`, `//`, subscripts and attribute access fall back to Python, which runs one driver at a time. Importers decide this, so it is mostly a note for add-on authors. |
| Emit hair from faces, not vertices | With emit-from-vertices, Cycles export scans all faces per particle (`blenkernel/intern/particle.cc:5429`). |

## B. Viewport: heavy characters (drivers, morphs, modifiers, hair)

Ranked by expected gain for the effort. S = small and local, M = medium, L = needs design.

| # | Candidate | What the code does today | Size | Identical? |
|---|---|---|---|---|
| B1 | **Corrective Smooth multithreading** | The whole modifier is single-threaded: smoothing iterations, tangent spaces and the apply loop, with fresh allocations every update (`modifiers/intern/MOD_correctivesmooth.cc:203-321, 434-479, 710-722`). | S–M | Yes, if each vertex sums its neighbours in the same order as now. |
| B2 | **Driver target paths parsed once** | Every driver variable re-parses its target path string on every evaluation (`blenkernel/intern/fcurve_driver.cc:201`, `:320`). The driven path is already cached; targets are not. | S | Yes. Runtime-only cache. |
| B3 | **Cheaper custom-property reads and writes** | Each driver write resolves the path, reads, compares and sets, then does the same again on the original data, with repeated name hashing (`makesrna/intern/rna_access.cc:596-611`, `blenkernel/intern/anim_sys.cc:472-567`). | S | Yes. |
| B4 | **Driver "unshare" step only touches drivers that need it** | One driver on a modifier property makes a step rewrite *every* driver on the object on each update (`blenkernel/intern/anim_sys.cc:3812-3842`). | S | Yes. |
| B5 | **Mask modifier in bulk** | Copies elements one at a time, with one allocation per vertex for vertex groups (`modifiers/intern/MOD_mask.cc:315-457`). No threading. | S–M | Yes. |
| B6 | **Shape key vertex-group weights cached** | Weight arrays are rebuilt for every key with a vertex group on every update, including keys at zero (`blenkernel/intern/key.cc:791-878`). | S | Yes. |
| B7 | **Particle modifier stops redoing unused work** | Each update copies and re-tessellates the emitter mesh, including a copy of the original mesh that is only needed on reset, and needlessly invalidates normals and BVH (`modifiers/intern/MOD_particlesystem.cc:143-177`). | S–M | Yes. |
| B8 | **Posing a rig no longer re-runs every driver** | Each pose step tags the rig so that the whole object is re-copied and all its drivers re-evaluated, plus the armature data (`editors/transform/transform_convert_armature.cc:1502`, `depsgraph/intern/depsgraph_tag.cc:489-521`, `depsgraph/intern/eval/deg_eval_copy_on_write.cc:845-884`). Rigs that keep thousands of morph drivers on the armature pay this on every mouse move. | L | Possible, needs care. |
| B9 | **One changed driver no longer re-runs all drivers on that object** | Reaching one operation marks the whole component for update (`depsgraph/intern/eval/deg_eval_flush.cc:121-144`). Also one driven bone re-evaluates the whole pose (`depsgraph/intern/builder/deg_builder_relations_rig.cc:383`), which exists for IK. | L | Plausible for drivers; pose only for rigs without IK. |
| B10 | **GPU buffers kept when only positions change** | The evaluated mesh is a new object every update and its draw cache is dropped, so index buffers, UVs, attributes and the GPU-subdivision cache are rebuilt every frame (`blenkernel/intern/mesh_runtime.cc:39-67`, `draw/intern/draw_cache_impl_mesh.cc:390-413`, `draw/intern/draw_cache_impl_subdivision.cc:757-855`). | L | Yes. Largest structural win, real design work. |
| B11 | **Particle hair: parents in parallel, positions-only redraw** | Parent hair paths are computed in one serial loop and the cache is reallocated every update (`blenkernel/intern/particle.cc:3291-3520`). The draw cache has a single "everything dirty" mode, so UVs, colours and offsets are rebuilt with the positions (`draw/intern/draw_cache_impl_particles.cc:187-241, 1373-1429`). | M | Draw side yes. Parallel parents only if effectors and textures are thread-safe (unverified). |
| B12 | **Constructive modifier before a particle system runs once, not twice** | Particle systems always request original coordinates, which re-runs Subsurf and Mask on a second copy of the mesh every update although that result does not change while posing (`blenkernel/intern/particle.cc:2274-2282`, `blenkernel/intern/mesh_data_update.cc:521-552`). | M | Yes, if the cache is invalidated correctly. |
| B13 | **Shape key copies shared, not duplicated** | Re-copying a shape key data-block duplicates every key's vertex array (`blenkernel/intern/key.cc:64-85`). Hundreds of morphs on a dense mesh means tens to hundreds of MB per copy. Triggered by shape key edits and by toggling modifiers. | M–L | Yes, with a runtime-only sharing table. |
| B14 | **Data Transfer mapping in parallel or cached** | The full nearest-element mapping is recomputed serially every update (`blenkernel/intern/data_transfer.cc:1558-1786`, `blenkernel/intern/mesh_remap.cc`). | M | Parallel queries yes; caching is speculative. |
| B15 | **Sparse shape keys** | Every active key walks all vertices even if it moves a few (`blenkernel/intern/key.cc:693-736`). A runtime list of moved vertices per key would skip the rest. | M | Yes, except the sign of zero in rare cases. |
| B16 | **Faster rebuilds when add-ons change drivers** | Relation building runs a fresh graph search per driver pair and linear duplicate checks (`depsgraph/intern/builder/deg_builder_relations_drivers.cc:154-243`, `depsgraph/intern/depsgraph.cc:206-221`). Affects the pause after an add-on edits the rig, not steady posing. | S–M | Yes. |
| B17 | **Whole-graph passes per update** | Several single-threaded loops over every operation run on each update regardless of what changed (`depsgraph/intern/eval/deg_eval_flush.cc:85`, `depsgraph/intern/eval/deg_eval.cc:182, 216-241, 327`). | M | Yes. Matters for very large graphs. |

Looked at and already fine: normals, triangulation, bounds and BVH are recomputed lazily and
in parallel; Shrinkwrap, Displace and CPU subdivision are threaded; custom property and bone
lookups are hashed; each driver is its own task, so non-Python drivers already run in parallel.

## C. Rendering: time outside the actual sampling

| # | Candidate | What the code does today | Size | Identical? |
|---|---|---|---|---|
| C1 | **Keep the GPU device and images alive between frames without Persistent Data** | See section A. A code-side version would keep the device, kernels and possibly the image cache across frames in the default path (`intern/cycles/blender/session.cpp:210-221`). | M | Yes. Uses more memory between frames. |
| C2 | **Mesh export to Cycles in parallel** | Export is parallel only across objects. Inside one mesh every loop is serial, and a body mesh with particle hair is exported on the main sync thread (`intern/cycles/blender/mesh.cpp:748-919`, `intern/cycles/blender/object.cpp:519-534`). With a few very dense characters, 32 threads sit mostly idle. Repeated per motion blur step. | M | Yes. |
| C3 | **Particle hair export in parallel** | One serial loop over every child and key, repeated for each motion step (`intern/cycles/blender/curves.cpp:137-163, 1234-1236`). | M | Yes, if arithmetic order is kept. |
| C4 | **Motion blur: skip the discarded restore evaluation** | Each motion step is a full scene evaluation, then the centre frame is evaluated again only to restore state that is freed right after (`intern/cycles/blender/object.cpp:647-677`). | S–M | Pixels yes. Changes how often frame-change handlers run, which add-ons can observe, so this needs a careful look. |
| C5 | **Only re-convert materials that changed** | One animated image re-converts every material, the world and every light each frame, and any shader change recompiles all shaders (`intern/cycles/scene/image.cpp:233-247`, `intern/cycles/blender/shader.cpp:1739-1750`, `intern/cycles/scene/svm.cpp:72-89`). | M | Yes. |
| C6 | **Adaptive subdivision topology cached** | The OpenSubdiv topology is rebuilt single-threaded on every geometry update (`intern/cycles/subd/osd.cpp:312-362`). | M | Yes. Only matters if adaptive subdivision is used. |
| C7 | **OptiX: avoid rebuilding unrelated geometry** | When one mesh's triangle count changes, every geometry after it in the list is rebuilt (`intern/cycles/scene/geometry.cpp:390-446`). | M | Yes. |
| C8 | **Save frames in the background** | The next frame waits for the image write. PNG compression is single-threaded (`render/intern/pipeline.cc:2638-2650`, `imbuf/intern/format_png.cc:67-76`). EXR is already threaded. | M | Yes, if handler order and error handling are kept. |
| C9 | **Fewer copies when Cycles hands back the result** | Each pass is copied into a temporary, then into a tile, then merged row by row (`intern/cycles/blender/output_driver.cpp:102-114`, `render/intern/render_result.cc:696-759`). | S–M | Yes. |
| C10 | **Hair moving no longer forces a full BVH rebuild in the rendered viewport** | Any hair position change is treated as a rebuild, where meshes only refit (`intern/cycles/blender/curves.cpp:1211-1215`). | M | Final render yes. |
| C11 | **Rendered viewport: fewer full restarts** | Changing some scene or session settings (texture limit, hair shape, BVH options) frees and recreates the whole session (`intern/cycles/blender/session.cpp:782-785`). | M | Yes. |
| C12 | **EEVEE: keep the render instance across frames** | The instance and its GPU resources are recreated every frame (`draw/engines/eevee/eevee_engine.cc:55-58`). | L | Uncertain. Risky. |

Already fine: image loading, per-geometry BVH builds and shader compilation are parallel;
uploads are incremental; with Persistent Data the scene is reused between frames.

## Suggested order

1. **Section A today.** It costs nothing and may remove a large share of render overhead.
2. **Profile on the stock build** (see `00_viewport_threading_survey.md`). Which of B1–B17
   matter depends on the scene: a rig with thousands of drivers points at B2–B4 and B8–B9; a
   long modifier stack at B1, B5, B7, B12; hair at B11.
3. **First patches: B2, B3, B4, B6.** Small, local, identical results, and they help every
   driver-heavy rig. Then B1 if Corrective Smooth shows up in the profile.
4. **B8 and B10** are the largest wins for posing but need design time; do them after the
   small ones have proven the build, toggle and test workflow.
5. **Render: C2 and C3** first, since they are plain parallel loops.
