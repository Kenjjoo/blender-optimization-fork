# FLOW Engine roadmap

The plan is a long series of small, measured, separable changes. It is not a rewrite.
Every change must keep Blender's results identical, keep add-ons working, and have an off switch.

**Measured** means numbers from the production test scene or a test. **Surveyed** means read
from the source only; those items are measured first, and dropped if the measurement does not
confirm them.

Details and numbers for everything done are in
[plans/05_playback_work_log.md](plans/05_playback_work_log.md).

## Done

| Area | Change |
|---|---|
| Deformation | Corrective Smooth on all cores |
| Deformation | Shape keys mixed in one parallel pass |
| Evaluation | Mesh custom properties no longer copied every frame |
| Animation | Constant animation not recomputed |
| Geometry Nodes | Node groups with drivers not re-run every frame |
| Drivers | Bookkeeping limited to the drivers that need it |
| Playback | Autosave waits for playback to stop |
| Tooling | Off switch per change, frame timing log, critical-path report, identity tests |
| Measurement | Playback cost of every installed add-on ([plans/06_addon_costs.md](plans/06_addon_costs.md)) |

Production scene: 31.9 → 17.9 ms per frame, 16.0 → 23.2 fps, results identical to stock.

## Next, before new features

| Item | Why |
|---|---|
| Build with Clang, as official Blender does (work log entry 25) | The fork is built with Microsoft's compiler; official builds use Clang for speed, so the official download may be faster in code the fork has not changed, and Cycles images differ in noise |
| Repeat the render measurement on the GPU ([plans/07_render_pipeline_study.md](plans/07_render_pipeline_study.md)) | The first run was on the CPU because the kernels were missing |
| Find a scene that triggers the "last modifier" problem (work log entry 23) | The fix is in, but the current check does not trigger the problem even on test build 1 |

## Queued

| # | Item | Size | Basis |
|---|---|---|---|
| 1 | Geometry Nodes hair: six changes (below) | Small to large | Surveyed |
| 2 | Particle hair: eight changes (below) | Small to medium | Surveyed |

### Geometry Nodes hair

| Change | Size |
|---|---|
| Cache the rest-side lookup in "Deform Curves on Surface" | Small to medium |
| Run Accumulate Field in parallel per group | Small to medium |
| Keep surface lookup data on the mesh so nodes share it | Medium |
| Avoid the double copy in Set Position | Medium |
| Keep structure-only GPU buffers between updates | Medium |
| Remember each modifier's output when its inputs have not changed | Large |

### Particle hair

| Change | Size |
|---|---|
| Build the undeformed emitter copy only when needed | Small |
| Do not invalidate the emitter's normals and search structures | Small |
| Compute each parent's transform once, not per child | Small |
| Cache vertex-group weight arrays between updates | Small |
| Compute parent strands on all cores (needs a thread-safety check first) | Medium |
| Positions-only redraw: keep UVs, colours and strand layout on the GPU | Medium |
| Cache the undeformed second mesh so Subdivision runs once | **Done** (Mask not covered) |
| Share the face conversion between systems in a row | **Done** (small gain) |
| Keep the face conversion between updates | **Done** (small gain) |
| Subdivision on the CPU: recompute vertices on several threads | **Done** |
| Subdivision on the CPU: keep the unchanged structure between updates | **Done** |

Real hair model, one pose update: 88.5 → about 27.5 ms so far; viewport playback 9.9 → 28.2 fps (before entry 20). Work log entries 15 to 20 have
the step by step timings; the remaining small items above are each around 1 ms or less there.

## Later

### Playback and posing

| Item | Size | Basis |
|---|---|---|
| Rig animation step runs on one core | Medium | Measured |
| An add-on writing a property redraws every editor | **Done** for unchanged values during playback | Measured |
| Hair cards: heavy hair-card hairstyles slow the viewport (transparency is a guess, not measured) | Unknown | Reported by the user, test file available |
| Reuse GPU buffers when only positions change | Large | Measured cost |
| Posing a rig re-runs every driver on it | Large | Surveyed |
| Skip steps whose inputs did not change | Large | Surveyed |

### Interaction outside playback

| Item | Size | Basis |
|---|---|---|
| Undo compares all shape key data on every click | Medium | Surveyed |
| Undo and redo copy the whole undo memory | Medium | Surveyed |
| Property lookups per button on redraw | Small to medium | Surveyed |
| Outliner rebuilds collapsed branches | Small to large | Surveyed |
| Edit mode entry and exit with many shape keys | Small | Surveyed |
| Autosave without the freeze | Medium | Planned |
| Texture upload on one thread | Small to medium | Surveyed |
| Other single-threaded modifiers (Mask, Data Transfer) | Small to medium | Surveyed |

### Rendering pipeline

No measurements yet. The first step is a timing breakdown of a real render. The pipeline, what
is kept between frames and the candidates are described in
[plans/07_render_pipeline_study.md](plans/07_render_pipeline_study.md).

| Item | Size | Basis |
|---|---|---|
| Mesh and hair export to Cycles in parallel | Medium | Surveyed |
| Keep the GPU device and textures between frames by default | Medium | Surveyed |
| Only re-convert materials that changed | Medium | Surveyed |
| Motion blur: drop the discarded extra evaluation | Small to medium | Surveyed |
| Save frames in the background | Medium | Surveyed |
| Adaptive subdivision and acceleration-structure rebuilds | Medium | Surveyed |
| EEVEE per-frame setup | Large | Surveyed |

## Ongoing

- Merge each official 5.3.x release.
- Add-on compatibility pass before any change that alters when add-on code runs.
- Windows only so far.

## Tried and dropped

| Item | Why |
|---|---|
| "Frame Dropping" skips frames needlessly | Measured: stock already behaves correctly |
| Cache animation curve targets | Risk of stale pointers, which would crash |
| Tie frame timing to the monitor | Measured: not what limits the test scene |
