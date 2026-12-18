# FLOW Engine tests

Each script's own header has the exact command line. This page says what each one is for.

## Rules for running them

- **Background where possible** (`blender -b`): no window, no GPU drawing.
- **Anything that needs a window runs through `run_on_hidden_desktop.ps1`**, never by starting
  Blender directly. It puts the window on a separate, invisible Windows desktop (no focus taken,
  nothing on screen), gives the run its own temporary folder (so `quit.blend`, Blender's
  "Recover Last Session" file, does not replace the user's), and a fresh copy of the user's
  Blender settings folder in `BLENDER_USER_CONFIG` (so a window that saves preferences or recent
  files on exit writes to the copy). A minimized window does not draw, so it cannot be used for
  timing.
- A window draws with the GPU, also on the invisible desktop.
- Timing runs one at a time: several Blender windows at once get throttled.
- "Stock" is unmodified Blender built from the same commit with the same compiler. Since 0.1.1
  that is the Clang build (see [../SETUP_GUIDE.md](../SETUP_GUIDE.md)).
- Files the user supplies are opened read-only and never saved; check their checksum and date
  after a run.

## The check set: `run_checks.sh`

```
bash fork/tests/run_checks.sh <fork blender.exe> <tag> <work dir> <stock blender.exe> [gpu]
```

Git Bash. Runs every comparison check against the stock build and prints OK or FAILED per
check. Run it on the build folder after a change, and on the unpacked zip before every release.
With `gpu` it also renders a test scene with Cycles on OptiX and CUDA (about a minute of GPU);
without it, it only checks that the GPU kernels are present. `FORK_SCENES_DIR` names a folder
for the saved hair test scenes (default `<work dir>/scenes`); keep it between runs so every run
uses the same scenes. The stock results are computed once per work folder and reused.

## Every script

Window: needs a real window (run through `run_on_hidden_desktop.ps1`). GPU: uses the graphics
card for more than drawing that window. Checks: run by `run_checks.sh`.

### Comparison checks (results must match stock)

| Script | What it checks | Window | GPU | Checks | Work log |
|---|---|---|---|---|---|
| `test_constant_animation.py` | `skip_constant_animation`: 15 scenarios, every observed value | no | no | yes | 4, 23 |
| `test_deform_identity.py` | `corrective_smooth_threaded`, `shape_keys_single_parallel_loop`: exact vertex hashes | no | no | yes | 11 |
| `test_eval_mesh_idprops.py` | `eval_mesh_share_idprops`: reading, copying and freeing custom properties | no | no | yes | 10 |
| `test_orco_cache.py` | `orco_subsurf_cache`: 22 kinds of change, value dump | no | no | yes | 15, 20 |
| `test_orco_review_cases.py` | `orco_subsurf_cache` review cases. `cloth`: cloth rest shape. `lastmod`: Subdivision as last modifier | `cloth` no, `lastmod` yes | no | `cloth` only | 23, 24 |
| `test_particle_share_tessfaces.py` | `particle_share_tessfaces`: 15 kinds of change, value dump | no | no | yes | 17 |
| `test_particle_keep_tessfaces.py` | `particle_keep_tessfaces`: 25 kinds of change, value dump | no | no | yes | 20 |
| `test_subdiv_identity.py` | `subdiv_threaded_refine`: 5 meshes × 17 settings | no | no | yes | 16 |
| `test_subdiv_reuse.py` | `subdiv_reuse_structure`: 33 kinds of change, whole-mesh hash | no | no | yes | 18 |
| `test_nodes_time_dependence.py` | `nodes_animation_not_time_dependent`: geometry hashes, plus a timing | no | no | no | 6 |
| `test_python_unchanged_write.py` | `python_unchanged_write_no_redraw`: update calls, message bus, editor redraws | yes | no | no | 21 |
| `test_autosave_playback.py` | `autosave_skip_playback`: no autosave during playback | yes | no | no | 1 |
| `test_shadow_skip.py` | `cycles_shadow_skip_unused_nodes`: layered transparent cards, image on against off | no | only with a GPU device | no | 32 |
| `test_dlss_lazy_check.py` | `cycles_dlss_lazy_check`: device search time and every DLSS answer, on against off (it starts the "off" Blender itself) | no | asks the driver about the card, no rendering | no | 35 |
| `test_no_curve_kernel.py` | `cycles_cuda_no_curve_kernel`: renders a mesh scene and a scene with particle hair on CUDA with the switch on and off; checks from the Cycles log that the variant runs only without curves, compares the images with a run-to-run pair | no | CUDA, about a minute | no | 36 |
| `test_gpu_render.py` | Does Cycles render on the GPU with the precompiled kernels; `compare` compares two EXR images value by value | no | with OPTIX, CUDA or HIP | yes, with `gpu` | 25, 27 |

### Benchmarks and measurements

| Script | What it measures | Window | GPU | Checks | Work log |
|---|---|---|---|---|---|
| `bench_driver_unshare.py` | `driver_unshare_only_shared`: time per frame and a value hash | no | no | no | 3 |
| `bench_idle_playback.py` | Cost of a frame when nothing changes (survey item P1) | no | no | no | 4 |
| `bench_fcurve_eval.py` | Cost of 3,000 moving animation curves (survey item P2) | no | no | no | 5 |
| `bench_particle_hair.py` | Synthetic particle hair in five stack layouts: time and value dump | no | no | no | 15 |
| `bench_hair_file.py` | Particle hair in an existing file: time per pose update, value dump | no | no | no | 15 to 20, 27 |
| `bench_real_scene.py` | An existing file: evaluation time per frame and a result fingerprint | no | no | no | 7, 13 |
| `bench_real_scene_breakdown.py` | An existing file: cost per kind of thing (modifier types, drivers, handlers) | no | no | no | 7, 12 |
| `bench_render.py` | A background render of an existing file, per frame; moved textures redirected in memory with `BENCH_RENDER_REMAP` | no | the device the preferences select | no | 24, 31 |
| `hair_cards_probe.py` | Hair cards: `inspect` and `settings` list objects and settings; `render` renders variants (hidden, opaque, no shadows, ...); `play` and `viewport` time a window | `play`, `viewport` yes | `render` yes | no | 29 |
| `test_viewport_playback.py` | Synthetic deforming mesh played in a viewport, with the frame log | yes | no | no | 7 |
| `play_real_scene.py` | Plays an existing file in its own layout, with the frame log; can remove add-on frame handlers or disable one add-on for the run | yes | no | no | 7, 13, 14, 21, 24, 27 |
| `play_hair_file.py` | Plays a character file with no animation by keying a few bones in memory | yes | no | no | 18 |
| `test_light_linking_file.py` | Blender issue #166866 on an existing file: memory after a Light Linking assignment | yes | no | no | 19 |
| `test_light_linking_memory.py` | The same issue on a built scene; with a shading mode as argument it runs in a window (see the comment above `run_window` in the script) | optional | no | no | 19 |
| `test_frame_drop.py` | Frames skipped in "Frame Dropping" playback. The change it was written for was dropped; kept as a record | yes | no | no | 2 |

### Helpers

| Script | What it does | Checks |
|---|---|---|
| `run_checks.sh` | The check set (above) | – |
| `run_on_hidden_desktop.ps1` | Runs a command line on an invisible desktop with its own temp folder and settings copy (above) | – |
| `compare_float_dumps.py` | Compares two `.bin` value dumps: number of differing values and the largest difference | yes |
| `compare_result_lines.py` | Compares line results of the fork with several stock runs, allowing for lines stock does not reproduce | yes |
| `analyze_frame_log.py` | Summarizes a `BLENDER_FORK_FRAME_LOG` file: evaluate, draw, wait, present, frame rate | no |
| `analyze_render_log.py` | Splits the log of a `bench_render.py` run into evaluation, export, preparation, sampling, result/compositor/save | no |

The environment variables these scripts and the program read are listed in
[../README.md](../README.md#diagnostic-and-helper-variables).
