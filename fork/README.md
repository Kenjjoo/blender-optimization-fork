# FLOW Engine: project notes

**Status: very early stage.** Two small changes are implemented (see "Fork changes" below). The `perf` branch is stock
Blender 5.3 plus those changes, this `fork/` folder, `.lfsconfig`, `CLAUDE.md` and the GitHub readme.

Everything that belongs to the fork and not to Blender lives in this folder, so
merges from the official release branch stay conflict-free.

## Goals

1. **Viewport performance.** Interactive work on heavy scenes should not be limited by one CPU
   core. Blender already evaluates separate objects in parallel, but several steps inside one
   heavy object (and some whole-scene steps) still run on a single thread. Find those with a
   profiler and make them multithreaded or cheaper.
2. **Rendering pipeline.** Optimize where profiling shows a real gain.

## Hard requirements

- Compatible with all add-ons released for official Blender:
  - Python API unchanged.
  - Reports the official version number.
  - Built with Blender's official prebuilt libraries (same Python), so add-ons with compiled parts load.
  - Kept up to date with official 5.3.x releases.
- Same `.blend` file format. No new data stored in files.
- Every change behind an on/off toggle, so it can be compared with stock behaviour.
- Results that add-ons, export, render or physics read must be identical to stock. GPU shortcuts
  are allowed for viewport drawing only.

## Candidate changes (to be chosen after profiling)

1. Async autosave: write in the background, no freeze. (Done so far: autosave no longer fires during playback.)
2. Shape-key mixing: already multithreaded in 5.3. Remaining idea: skip vertices a key does not move.
3. Lighter display while transforming.
4. GPU armature deformation for posing dense rigs, with a CPU fallback for everything that reads the mesh.
5. Built-in hitch profiler.

## Workflow

1. Build stock 5.3 from this repository (baseline). See [SETUP_GUIDE.md](SETUP_GUIDE.md).
   Findings so far are in [plans/](plans/):
   - [00](plans/00_viewport_threading_survey.md): what already runs on multiple cores.
   - [01](plans/01_async_autosave.md): autosave without the freeze.
   - [02](plans/02_optimization_candidates.md): viewport and render candidates.
   - [03](plans/03_playback_survey.md): why playback does not hold a stable frame rate, and what to measure.
   - [04](plans/04_general_survey.md): undo, UI redraw, edit mode, overrides, textures.
   - [05](plans/05_playback_work_log.md): work log: every change, how it was tested, the numbers.
   - [06](plans/06_addon_costs.md): playback cost of each installed add-on.
2. Profile the heaviest scenes to choose the first change.
3. One small, separate patch at a time on `perf`, each with its own toggle and a before/after measurement.
4. Add-on compatibility test: run typical add-on actions in official Blender and in the fork, compare results.

## Fork changes and how to roll them back

| Option name | What it changes | Plan |
|---|---|---|
| `autosave_skip_playback` | Autosave waits until animation playback stops (at most one extra autosave interval). | [03](plans/03_playback_survey.md) T8 |
| `driver_unshare_only_shared` | The driver "un-share" step only handles drivers that write to possibly shared data, not every driver of the object. Measured with `tests/bench_driver_unshare.py`: 1.67 → 0.66 ms per frame for 3000 pose-bone drivers plus one object-level driver, identical values. | [02](plans/02_optimization_candidates.md) B4 |
| `skip_constant_animation` | A frame change does not re-evaluate an Action whose curves are all constant, unless something was edited. In a viewport test a character with constant keys went from 12.8 fps to a steady 24 fps. Output identical to stock in `tests/test_constant_animation.py`. | [05](plans/05_playback_work_log.md) entry 4 |
| `nodes_animation_not_time_dependent` | A Geometry Nodes modifier is no longer re-evaluated every frame just because its node group has drivers or other animation data. `tests/test_nodes_time_dependence.py`: 10.1 → 0.001 ms per frame, identical geometry. | [05](plans/05_playback_work_log.md) entry 6 |
| `corrective_smooth_threaded` | The Corrective Smooth modifier uses multiple threads, with bit-identical results. Largest gain on the real test scene. `tests/test_deform_identity.py`. | [05](plans/05_playback_work_log.md) entry 8 |
| `shape_keys_single_parallel_loop` | Shape key mixing starts one parallel loop for all active keys instead of one per key. Identical results. `tests/test_deform_identity.py`. | [05](plans/05_playback_work_log.md) entry 9 |
| `eval_mesh_share_idprops` | The temporary evaluated copy of a mesh points at its source's custom properties instead of duplicating thousands of them every frame. Reads are unchanged; see the entry for the one known difference. `tests/test_eval_mesh_idprops.py`. | [05](plans/05_playback_work_log.md) entry 10 |
| `orco_subsurf_cache` | Particle hair after a Subdivision modifier no longer makes that modifier run twice per update. (Corrected in entry 20: the kept coordinates are now also renewed when UV values are edited.) Real hair model: 88.5 → 53.4 ms per pose update, identical values. `tests/test_orco_cache.py`. | [05](plans/05_playback_work_log.md) entry 15 |
| `subdiv_threaded_refine` | Subdivision Surface on the CPU recomputes its vertices on several threads instead of one. Real hair model: 53.4 → 41.2 ms per pose update, identical values. `tests/test_subdiv_identity.py`. | [05](plans/05_playback_work_log.md) entry 16 |
| `particle_share_tessfaces` | Hair systems that follow each other on one object share one conversion of the emitter mesh instead of each computing it. Small gain: 3.1 → 2.0 ms for that step on the real hair model, identical values. `tests/test_particle_share_tessfaces.py`. | [05](plans/05_playback_work_log.md) entry 17 |
| `subdiv_reuse_structure` | A Subdivision Surface that runs on the CPU keeps its previous result; when only vertex positions changed, faces, edges, UVs, vertex groups and attributes are reused and only positions are computed. Real hair model: about 42 → 30 ms per pose update, identical values. Viewport playback of that model: 19.8 → 28.2 fps. `tests/test_subdiv_reuse.py`. | [05](plans/05_playback_work_log.md) entry 18 |
| `particle_keep_tessfaces` | A hair system keeps the converted (old face format) data of its emitter copies from one update to the next while the emitter's structure is unchanged, instead of converting again every update. Real hair model: about 29.1 → 27.5 ms per pose update, identical values. `tests/test_particle_keep_tessfaces.py`. | [05](plans/05_playback_work_log.md) entry 20 |
| `python_unchanged_write_no_redraw` | While animation is playing, a script that writes a value a property already has no longer makes the editors redraw. The property's update function, message bus notifications and dependency graph updates still run. Production scene with its add-ons: drawing 21.3 to 22.5 → 9.4 to 11.8 ms per frame. `tests/test_python_unchanged_write.py`. | [05](plans/05_playback_work_log.md) entry 21 |

Real test scene (two characters, 40,518 drivers, 17,468 shape keys, 2.9 million vertices), all
options on versus all off: evaluation 31.9 → 17.9 ms per frame, viewport playback 16.0 → 23.2
fps, results identical to the stock build. See entry 13.

Diagnostics (no behaviour change): set `BLENDER_FORK_FRAME_LOG` to a file path to record where
each playback frame's time goes, then run `tests/analyze_frame_log.py` on it. The full record of
what was built, measured and dropped is in [plans/05_playback_work_log.md](plans/05_playback_work_log.md).

Three ways back to stock behaviour, from quickest to most thorough:

1. **Switch a change off without rebuilding.** Set the environment variable
   `BLENDER_FORK_DISABLE` before starting Blender, to a comma separated list of option names
   or to `all`. With an option disabled the code takes exactly the stock path.
   Example: `set BLENDER_FORK_DISABLE=all` then start `blender.exe` from the same prompt.
2. **Run the stock build.** Unmodified Blender 5.3.1 built with Clang, like the fork, is kept
   in `..\build_stock_5.3.1_clang\bin\Release\blender.exe` (the reference for the checks); an
   older build with Microsoft's compiler is in `..\builds\stock_5.3.1_d76c863\blender.exe`.
   Rebuilding the fork touches neither.
3. **Remove a change from the source.** Every change is its own commit on `perf`, so
   `git revert <commit>` removes one and leaves the others. The tag `fork-stock-baseline` marks
   the last commit with no Blender code changes.

The options are runtime-only (`source/blender/blenlib/BLI_fork_options.hh`): never saved in
files or preferences, not visible to Python.

## Building

Releases are built with Clang, as official Blender is: `clang-cl` from Visual Studio, with the
components "C++ Clang tools for Windows" and "MSBuild support for LLVM (clang-cl) toolset".
From the checkout, in a Command Prompt:

```
fork\scripts\build_unattended.bat clang builddir ..\build_windows_x64_vc18_clang_Release
```

A relative `builddir` or `source` is taken from the current folder and turned into a full path.

| Argument | Meaning |
|---|---|
| (none) | Microsoft's compiler, Blender's default build folder (`..\build_windows_x64_vc18_Release`) |
| `clang` | Build with Clang. Needs `builddir`, so the two compilers never share a folder. |
| `builddir <full path>` | The build folder. The Cycles GPU kernels are copied into it after the build. |
| `source <full path>` | Build another checkout with these scripts, for example a git worktree of unmodified Blender for the stock reference. Its `lib\windows_x64` must exist already; a directory junction to this checkout's works. |

Progress goes to `..\build_status.txt`, the compiler output to
`..\build_log_<build folder name>.txt` (UTF-16). See work log entries 25 and 27.

## Repository layout

| Remote | URL | Use |
|---|---|---|
| `origin` | github.com/Kenjjoo/blender-optimization-fork | The fork. Push here. |
| `upstream` | projects.blender.org/blender/blender | Official Blender. Fetch only. |

| Branch | Purpose |
|---|---|
| `perf` | The fork's work. Default branch. |
| `blender-v5.3-release` | Fast-forward-only copy of the official branch. Never commit to it. |

Getting new official 5.3.x commits: run `scripts\05_sync_upstream.bat` (fast-forwards
`blender-v5.3-release`, then merges it into `perf`).

### Git LFS

Blender stores binary files (icons, `.blend` assets) in Git LFS. This fork does not host LFS
objects; `.lfsconfig` points LFS at the official server. Two consequences:

- Push with `git push --no-verify`, which skips the LFS upload step (it would try to upload to
  the official server and fail).
- Do not add or change LFS-tracked binary files in the fork. Code-only changes are unaffected.
