# FLOW Engine: project notes

Which document answers what: [INDEX.md](INDEX.md). Measured results: the
[front page](../.github/README.md). Building: [SETUP_GUIDE.md](SETUP_GUIDE.md).

**Status (2026-12-21):** 16 changes are in the latest release, 0.1.2. One of them,
`cycles_dlss_lazy_check`, does nothing there, because releases are built without DLSS. The `perf`
branch is official Blender 5.3.1 plus those changes, this `fork/` folder, `.lfsconfig`,
`CLAUDE.md` and the GitHub front page.

Everything that belongs to the fork and not to Blender lives in this folder, so merges from the
official release branch stay conflict-free.

## Goals

1. **Viewport performance.** Interactive work on heavy scenes should not be limited by one CPU
   core or by work repeated without need.
2. **Rendering.** Optimize where measurement shows a real gain.

## Hard requirements

- Compatible with all add-ons released for official Blender:
  - Python API unchanged.
  - Reports the official version number.
  - Built with Blender's official prebuilt libraries (same Python), so add-ons with compiled parts load.
  - Kept up to date with official 5.3.x releases.
- Same `.blend` file format. No new data stored in files.
- Every change behind an on/off switch, so it can be compared with stock behaviour.
- Results that add-ons, export, render or physics read must be identical to stock. GPU shortcuts
  are allowed for viewport drawing only.

## How a change is made

1. Measure first, on the stock build and a real scene. Source reading alone has been wrong
   more than once in this project.
2. One small change at a time on `perf`, in its own commit, with its own switch (below).
3. A test that compares the result with stock value by value, run on stock, on the fork with
   the switch off and on. Where possible it joins `tests/run_checks.sh`
   (see [tests/README.md](tests/README.md)).
4. A before/after measurement, and an entry in the
   [work log](plans/05_playback_work_log.md): what, how tested, the numbers, what was dropped.

## Switches

Every change can be switched off without rebuilding. Set the environment variable
`BLENDER_FORK_DISABLE` before starting Blender, to a comma separated list of the names below or
to `all`. With a switch off, the code takes exactly the stock path. The switches are
runtime-only (`source/blender/blenlib/BLI_fork_options.hh`): never saved in files or
preferences, not visible to Python.

| # | Name | What it changes | Test | Work log |
|---|---|---|---|---|
| 1 | `autosave_skip_playback` | Autosave waits until animation playback stops (at most one extra autosave interval). | `test_autosave_playback.py` | 1 |
| 2 | `driver_unshare_only_shared` | The driver "un-share" step only handles drivers that write to possibly shared data, not every driver of the object. | `bench_driver_unshare.py` | 3 |
| 3 | `skip_constant_animation` | A frame change does not re-evaluate an Action whose curves are all constant, unless something was edited. | `test_constant_animation.py` | 4 |
| 4 | `nodes_animation_not_time_dependent` | A Geometry Nodes modifier is no longer re-evaluated every frame just because its node group has drivers or other animation data. | `test_nodes_time_dependence.py` | 6 |
| 5 | `corrective_smooth_threaded` | The Corrective Smooth modifier uses multiple threads, with bit-identical results. | `test_deform_identity.py` | 8 |
| 6 | `shape_keys_single_parallel_loop` | Shape key mixing starts one parallel loop for all active keys instead of one per key. | `test_deform_identity.py` | 9 |
| 7 | `eval_mesh_share_idprops` | The temporary evaluated copy of a mesh points at its source's custom properties instead of duplicating them every frame. Reads are unchanged. **One known difference from stock:** a custom property written on the *evaluated* mesh is also seen through the dependency graph's copy until the next evaluation (entry 23). | `test_eval_mesh_idprops.py` | 10 |
| 8 | `orco_subsurf_cache` | Particle hair after a Subdivision modifier no longer makes that modifier run twice per update. Corrected in entries 20 and 23. | `test_orco_cache.py`, `test_orco_review_cases.py` | 15 |
| 9 | `subdiv_threaded_refine` | Subdivision Surface on the CPU recomputes its vertices on several threads. | `test_subdiv_identity.py` | 16 |
| 10 | `particle_share_tessfaces` | Hair systems that follow each other on one object share one conversion of the emitter mesh. | `test_particle_share_tessfaces.py` | 17 |
| 11 | `subdiv_reuse_structure` | Subdivision Surface on the CPU keeps its previous result; when only vertex positions changed, everything else is reused and only positions are computed. | `test_subdiv_reuse.py` | 18 |
| 12 | `particle_keep_tessfaces` | A hair system keeps the converted face data of its emitter between updates while the emitter's structure is unchanged. | `test_particle_keep_tessfaces.py` | 20 |
| 13 | `python_unchanged_write_no_redraw` | During playback, a script that writes a value a property already has no longer makes the editors redraw. Update functions, message bus and dependency graph updates still run. | `test_python_unchanged_write.py` | 21 |
| 14 | `cycles_shadow_skip_unused_nodes` | Since 0.1.2. Cycles: shadow rays skip the shader nodes that cannot change how much light a surface lets through. Identical image with the texture cache off. **With Cycles' texture cache on, the noise can shift slightly**, as it also does between two renders of official Blender; no change in brightness on the GPU (entry 38). Read by Cycles itself (`intern/cycles/scene/svm.cpp`). | `test_shadow_skip.py` | 32 |
| 15 | `cycles_dlss_lazy_check` | Only does something in a build with DLSS, which releases are not (see [SETUP_GUIDE.md](SETUP_GUIDE.md)). Cycles: the device search no longer asks the NVIDIA driver whether DLSS is supported, which takes about a second at startup; that is asked the first time DLSS is shown or used. **One known difference from stock:** item 9 of a device from `_cycles.available_devices` (DLSS support) is `False` until DLSS was asked for that device; the Cycles add-on asks with `_cycles.device_supports_dlss` instead. Read by Cycles itself (`intern/cycles/util/fork_options.h`). | `test_dlss_lazy_check.py` | 35 |
| 16 | `cycles_cuda_no_curve_kernel` | Since 0.1.2; only does something when the build ships the fork's own kernel for the card (`fork_kernels`, see [SETUP_GUIDE.md](SETUP_GUIDE.md); compiled for `sm_75`, `sm_86` and `sm_120`, so RTX 20 to 50 and GTX 16 cards; measured on RTX 50 only; older cards keep the official kernel). Cycles with CUDA: while the scene has no curves, the kernels run from a second kernel compiled without the curve traversal, which needs fewer registers (153 → 125 and 112). The image is the same within the run-to-run spread of GPU renders. Not used with OptiX. Read by Cycles itself (`intern/cycles/util/fork_options.h`). | `test_no_curve_kernel.py` | 36 |

What each change gains is on the [front page](../.github/README.md); how it was measured is in
the work log entry.

## Diagnostic and helper variables

None of these changes what Blender computes.

**Read by the program:**

| Variable | Set it to | What happens | Work log |
|---|---|---|---|
| `BLENDER_FORK_DISABLE` | `all` or names | Switches changes off (above) | – |
| `BLENDER_FORK_FRAME_LOG` | a file path | Time-stamped events of every playback frame (evaluation stages, drawing per editor, present) are written there. Summarize with `tests/analyze_frame_log.py` | 7, 12 |
| `BLENDER_FORK_CRITICAL_PATH` | a file path | Together with `--debug-depsgraph-time`: after each evaluation, the longest chain of dependent operations and the 25 slowest operations are appended | 12 |
| `BLENDER_FORK_ORCO_LOG` | a file path | One line per mesh update that asked for undeformed coordinates or touched the `orco_subsurf_cache` cache | 24 |

**Read by the fork's scripts:**

| Variable | Read by | Meaning |
|---|---|---|
| `FORK_BUILD_DIR` | `scripts/fork_config.bat` (set by `build_unattended.bat builddir`) | Full path of the build folder whose `blender.exe` the scripts use. Unset: the default Microsoft-compiler folder, never a folder with "clang" in its name |
| `FORK_SCENES_DIR` | `tests/run_checks.sh` | Folder for the saved hair test scenes (default `<work dir>/scenes`) |
| `BENCH_RENDER_REMAP` | `tests/bench_render.py` | `<old folder>\|<new folder>;...`: textures that moved since the file was saved are looked up there, in memory only |
| `BLENDER_PERF_REPORT_QUIT` | `tools/performance_report.py` (set by `tools/compare_fork_on_off.bat`) | Quit Blender when the report is written, without writing a "Recover Last Session" file |

`tests/run_on_hidden_desktop.ps1` also sets `TEMP`, `TMP` and Blender's own
`BLENDER_USER_CONFIG` for the program it starts (see [tests/README.md](tests/README.md)).

## Going back to stock behaviour

From quickest to most thorough:

1. **Switch a change off without rebuilding**: `BLENDER_FORK_DISABLE` (above).
   Example: `set BLENDER_FORK_DISABLE=all` then start `"FLOW Engine.exe"` (in a build folder `blender.exe`) from the same prompt.
2. **Run the stock build.** Unmodified Blender 5.3.1 built with Clang, like the fork, is kept
   in `..\build_stock_5.3.1_clang\bin\Release\blender.exe` (the reference for the checks since
   0.1.1); an older build with Microsoft's compiler is in `..\builds\stock_5.3.1_d76c863\blender.exe`.
   Rebuilding the fork touches neither.
3. **Remove a change from the source.** Every change is its own commit on `perf`, so
   `git revert <commit>` removes one and leaves the others. The tag `fork-stock-baseline` marks
   the last commit with no Blender code changes.

## Building

See [SETUP_GUIDE.md](SETUP_GUIDE.md).

## Repository layout

| Remote | URL | Use |
|---|---|---|
| `origin` | github.com/Kenjjoo/blender-optimization-fork | The fork. Push here. |
| `upstream` | projects.blender.org/blender/blender | Official Blender. Fetch only. |

| Branch | Purpose |
|---|---|
| `perf` | The fork's work. Default branch. |
| `blender-v5.3-release` | Fast-forward-only copy of the official branch. Never commit to it. |

| Tag | Marks |
|---|---|
| `fork-stock-baseline` | Last commit with no Blender code changes |
| `test-1`, `test-2` | Test builds 1 and 2 (Cycles rendered on the CPU only) |
| `0.1.0`, `0.1.1`, `0.1.2` | Releases. 0.1.1 is the first built with Clang, 0.1.2 the first with changes to Cycles |

Getting new official 5.3.x commits: run `scripts\05_sync_upstream.bat` (fast-forwards
`blender-v5.3-release`, then merges it into `perf`). After a merge, the official release of the
same version must be unpacked for the GPU kernels (see [SETUP_GUIDE.md](SETUP_GUIDE.md)).

### Git LFS

Blender stores binary files (icons, `.blend` assets) in Git LFS. This fork does not host LFS
objects; `.lfsconfig` points LFS at the official server. Two consequences:

- Push with `git push --no-verify`, which skips the LFS upload step (it would try to upload to
  the official server and fail).
- Do not add or change LFS-tracked binary files in the fork. Code-only changes are unaffected.
