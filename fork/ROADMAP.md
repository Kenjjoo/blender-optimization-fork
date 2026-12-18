# FLOW Engine roadmap

The plan is a long series of small, measured, separable changes. It is not a rewrite.
Every change must keep Blender's results identical, keep add-ons working, and have an off switch.

**Measured** means numbers from a real scene or a test. **Surveyed** means read from the source
only; those items are measured first, and dropped if the measurement does not confirm them.

Numbers are on the [front page](../.github/README.md); how each was measured is in the
[work log](plans/05_playback_work_log.md). The switch names are in [README.md](README.md#switches).

Updated 2026-12-09.

## Done

| Area | Change | Switch | Work log |
|---|---|---|---|
| Deformation | Corrective Smooth on all cores | `corrective_smooth_threaded` | 8 |
| Deformation | Shape keys mixed in one parallel pass | `shape_keys_single_parallel_loop` | 9 |
| Evaluation | Mesh custom properties no longer copied every frame | `eval_mesh_share_idprops` | 10 |
| Animation | Constant animation not recomputed | `skip_constant_animation` | 4 |
| Geometry Nodes | Node groups with drivers not re-run every frame | `nodes_animation_not_time_dependent` | 6 |
| Drivers | Bookkeeping limited to the drivers that need it | `driver_unshare_only_shared` | 3 |
| Playback | Autosave waits for playback to stop | `autosave_skip_playback` | 1 |
| Playback | An add-on writing an unchanged value during playback no longer redraws every editor | `python_unchanged_write_no_redraw` | 21 |
| Particle hair | Subdivision before hair runs once, not twice (Mask not covered) | `orco_subsurf_cache` | 15 |
| Particle hair | Subdivision on the CPU recomputes vertices on several threads | `subdiv_threaded_refine` | 16 |
| Particle hair | Systems in a row share the face conversion (small gain) | `particle_share_tessfaces` | 17 |
| Particle hair | Subdivision on the CPU keeps its unchanged structure between updates | `subdiv_reuse_structure` | 18 |
| Particle hair | The face conversion is kept between updates (small gain) | `particle_keep_tessfaces` | 20 |
| Cycles | Shadow rays skip shader nodes that cannot change transparency: identical image, about 3% on one hair-card scene with CUDA. **Built and tested, not in a release yet** | `cycles_shadow_skip_unused_nodes` | 32 |
| Cycles | DLSS viewport denoiser, as in official, without official's 1.15 s check at startup: asked when DLSS is first used. Start to first drawn view 4.34 → 3.10 s (official 4.17 s); the DLSS viewport matches official's. **Built and tested, not for public releases until the licence questions are answered** ([plans/10](plans/10_dlss_and_startup.md)) | `cycles_dlss_lazy_check` | 35 |
| Cycles | **Hair cards, H7:** CUDA renders of scenes without curves use a kernel compiled without the curve traversal: hair-card scene 53.6 → 46.2 s sampling (−14%), same image within the GPU run-to-run spread. RTX 50 only so far. **Built and tested, not in a release yet** | `cycles_cuda_no_curve_kernel` | 36 |
| Build | Cycles on the GPU: official precompiled kernels and OptiX headers (0.1.0) | – | 25 |
| Build | Built with Clang, as official Blender is (0.1.1): Cycles CPU images match official exactly | – | 27 |
| Tooling | Off switch per change, frame timing log, critical-path report, identity tests, `run_checks.sh`, test runner that protects the user's temp folder and settings | – | 7, 12, 25, 30 |
| Measurement | Playback cost of every installed add-on ([plans/06](plans/06_addon_costs.md)) | – | 14 |
| Measurement | Cycles animation render on the GPU, stage by stage ([plans/07](plans/07_render_pipeline_study.md)) | – | 31 |
| Measurement | Hair cards in Cycles: the cost is transparency, mostly shadow rays ([plans/09](plans/09_hair_cards_render_study.md)) | – | 29 |

## Next

| Item | Why | Basis |
|---|---|---|
| **Hair cards, H2: keep 6 shadow hits per round on the GPU instead of 4** ([plans/09](plans/09_hair_cards_render_study.md)) | Shadow rays through many transparent card layers are where the time goes; H2 cuts the rounds by a third. **Bigger than planned** (read from source, 2026-12-18): the hit count is also the size of per-ray memory that Blender allocates, so Blender and every kernel change together, including the regular one; a simple on/off switch is not possible. Needs a decision first | Measured cost, change not built |
| **Kernels for other cards** for `cycles_cuda_no_curve_kernel` | Only RTX 50 (`sm_120`) so far; a release needs the architectures official ships (about 7 min each on one core) and possibly CUDA 12.9.1 for the older ones | – |
| Find a scene that triggers the "last modifier" problem (work log entries 23, 24) | The fix is in, but the window check cannot trigger the problem on any build | – |

## Queued

| # | Item | Size | Basis |
|---|---|---|---|
| 1 | Geometry Nodes hair: six changes (below) | Small to large | Surveyed |
| 2 | Particle hair: six remaining changes (below) | Small to medium | Surveyed |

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

Five changes are done (above). Remaining:

| Change | Size |
|---|---|
| Build the undeformed emitter copy only when needed | Small |
| Do not invalidate the emitter's normals and search structures | Small |
| Compute each parent's transform once, not per child | Small |
| Cache vertex-group weight arrays between updates | Small |
| Compute parent strands on all cores (needs a thread-safety check first) | Medium |
| Positions-only redraw: keep UVs, colours and strand layout on the GPU | Medium |

The first four are each around 1 ms or less on the real hair model (work log entries 16 and
17), so no measurable gain is expected there.

## Later

### Rendering (Cycles)

Measured on the GPU on 2026-12-09 ([plans/07](plans/07_render_pipeline_study.md)): at the
production scene's own 350 samples, sampling is 93% of a frame. Persistent Data (a Blender
setting) already saves 4.1 s per frame. **The candidates outside sampling below are shelved for
now**; the next render items are inside sampling (hair cards, H2 and kernels for other cards, above).

| Item | Size | Basis |
|---|---|---|
| R1: keep the GPU device, kernels and textures between frames without Persistent Data | Medium | Measured cost (2.35 s per frame) |
| R6: save frames in the background | Medium | Measured cost (0.65 s per frame) |
| R7: fewer copies when Cycles hands back the result | Small | Surveyed |
| R2: mesh export in parallel inside one mesh | Medium | Measured cost (export 1.2 s per frame) |
| R3: particle hair export in parallel | Medium | Surveyed (not in the measured scene) |
| R4: motion blur, drop the discarded extra evaluation | Small to medium | Surveyed |
| R5: only re-convert materials that changed | Medium | Surveyed |
| R8 to R11: adaptive subdivision, OptiX rebuilds, volume preparation, EEVEE per-frame setup | Medium to large | Surveyed |

Volumes: [plans/08](plans/08_volumetrics_study.md), read from the source only; nothing started.

### Playback and posing

| Item | Size | Basis |
|---|---|---|
| Rig animation step runs on one core (3.4 ms per rig on the production scene) | Medium | Measured |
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
| Autosave without the freeze | Medium | Planned ([plans/01](plans/01_async_autosave.md)) |
| Texture upload on one thread | Small to medium | Surveyed |
| Other single-threaded modifiers (Mask, Data Transfer) | Small to medium | Surveyed |

## Ongoing

- Merge each official 5.3.x release (and unpack that release for its GPU kernels).
- Add-on compatibility pass before any change that alters when add-on code runs.
- Windows only so far.

## Tried and dropped

| Item | Why | Work log |
|---|---|---|
| "Frame Dropping" skips frames needlessly | Measured: stock already behaves correctly | 2 |
| Cache animation curve targets | Risk of stale pointers, which would crash | 5 |
| Tie frame timing to the monitor | Measured: not what limits the test scene | 7 |
| Run small hair systems without worker tasks | Child strands became about 10 times slower | 16 |
| Subdivision on the GPU while hair follows it | Results would not match stock; little left to gain | 18 |
| Fix a reported Cycles volume preparation stall | Not reproduced; no Cycles bug found | 28 |
