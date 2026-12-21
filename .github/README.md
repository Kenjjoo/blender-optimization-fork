FLOW Engine
===========

**FLOW Engine** is A Fork of [Blender](https://www.blender.org) 5.3 that aims to make Blender
faster without changing what it produces. So far: viewport playback of heavy character scenes
and particle hair. Now: rendering in Cycles.

**[Download FLOW Engine 0.1.2](https://github.com/Kenjjoo/blender-optimization-fork/releases/latest)** (Windows 64-bit, based on official Blender 5.3.1) · [How to try it](../fork/TESTING.md) · [All documents](../fork/INDEX.md)

Created by [Kenjjoo](https://github.com/Kenjjoo) (@KenjjooNSFW).

> [!NOTE]
> **Early stage.** Windows only so far, measured on one machine and a few production scenes.
> Cycles renders on the GPU from version 0.1.0 on (NVIDIA OptiX and CUDA tested; AMD HIP
> included, not tested); test builds 1 and 2 rendered on the CPU only. Intel GPU rendering is
> not included. The releases also lack NVIDIA's DLSS viewport denoiser: it is built
> and tested, but stays out of releases until NVIDIA's licence terms are checked. From 0.1.1 on
> it is built with Clang, like the official download, and Cycles CPU renders of the test scene
> match official Blender 5.3.1 exactly.
> Not affiliated with or endorsed by the Blender Foundation.

Results
-------

Measured with version 0.1.1 on 2026-12-08; playback and posing are unchanged in 0.1.2 ([work log entry 27](../fork/plans/05_playback_work_log.md#entry-27-version-011-built-with-clang)).

**Production scene**: two characters, 40,518 drivers, 17,468 shape keys, 2.9 million vertices.
Viewport playback in a window, the file's own layout and add-ons, mean of two 30 s runs. The
left column is the same build with all changes switched off, which behaves like Blender 5.3.1.

| | Changes off (Blender 5.3.1 behaviour) | FLOW Engine 0.1.1 |
|---|---|---|
| Time to compute one frame | 31.9 ms | 18.8 ms |
| Time to draw one frame | 26.4 ms | 11.7 ms |
| Viewport playback (target 24 fps) | 16.8 fps | 24.0 fps |

The evaluated result of this scene (every object, bone and vertex on six frames) is identical
to stock; that comparison was made with the earlier Microsoft-compiler build ([entry 13](../fork/plans/05_playback_work_log.md#entry-13-where-the-real-scene-stands-after-entries-8-to-10)).

**Character with particle hair** after a Subdivision modifier, one pose update, background
mode. Left: unmodified Blender 5.3.1 built with Clang (one run). Right: mean of three runs.

| | Blender 5.3.1 | FLOW Engine 0.1.1 |
|---|---|---|
| Time for one pose update | 83.8 ms | 25.0 ms |
| Result (every vertex and hair strand) | – | identical |

**A tester's scene**, measured on their machine with FLOW Engine 0.1.0, changes off and on, on
2026-12-08 ([entry 26](../fork/plans/05_playback_work_log.md#entry-26-first-measurement-on-a-testers-scene)):
a character with 6,500 drivers and 6,600 shape keys in a scene of 1,650 objects, most of it
not moving during playback.

| | Changes off | Changes on |
|---|---|---|
| Time to compute one frame | 204.5 ms | 10.1 ms |
| Viewport playback (target 24 fps) | 4.7 fps | 24.0 fps |

This gain is unusually large because most of that scene stands still: the fork does not
recompute animation that does not change. Scenes where everything moves gain less.

What each change does
---------------------

These figures were measured step by step while each change was built, with the earlier
builds made with Microsoft's compiler (2026-12-05 to 2026-12-08, work log entries 3 to 24).
Each row adds one change to the rows above it. Because of the compiler and the method
(background mode for most rows), the last row of a table is close to, but not the same as,
the 0.1.1 figures above.

**Production scene**, time to compute one frame, background mode:

| Change | Before | After |
|---|---|---|
| **Corrective Smooth** runs on all CPU cores instead of one | 31.9 ms | 21.0 ms |
| **Shape keys** are mixed in one parallel pass instead of one per key | 21.0 ms | about 20.6 ms |
| **Custom properties** on a mesh are no longer copied and freed every frame | 20.6 ms | 17.9 ms |

**Production scene**, time to draw one frame in the viewport (entry 24):

| Change | Before | After |
|---|---|---|
| **An add-on that re-applies its settings on every frame** no longer makes every editor redraw | 22.7 to 23.1 ms | 11.4 to 11.7 ms |

**Character with particle hair**, time for one pose update, background mode:

| Change | Before | After |
|---|---|---|
| **Hair after Subdivision** no longer makes Subdivision run twice | 88.5 ms | 53.4 ms |
| **Subdivision on the CPU** uses several threads for its main step | 53.4 ms | 41.2 ms |
| **Subdivision on the CPU** reuses its unchanged structure between updates | about 42 ms | about 30 ms |
| **Hair systems in a row** share one mesh conversion (that step only) | 3.1 ms | 2.0 ms |
| **Hair** keeps its converted copy of the mesh between updates instead of rebuilding it | 29.0 to 29.8 ms | 27.0 to 27.9 ms |

Viewport playback of that character after the Subdivision changes, before the last row: 9.9 →
28.2 fps (entry 18).

**Other changes**, measured on test scenes built for the purpose:

| Change | Before | After |
|---|---|---|
| **Animation that does not change** is not recomputed every frame (viewport playback) | 12.8 fps | 24.2 fps |
| **Geometry Nodes groups with drivers** are not re-run every frame | 10.1 ms | 0.001 ms |
| **Driver bookkeeping** only touches the drivers that need it | 1.67 ms | 0.66 ms |
| **Autosave** waits until playback stops | pause during playback | no pause |

**Cycles rendering, new in 0.1.2** (entries 32 and 36):

| Change | Before | After |
|---|---|---|
| **Cycles shadow rays** skip shader nodes that cannot change transparency. One hair-card scene, CUDA, 512 samples, sampling time, mean of three runs | 54.9 s | 53.2 s |
| **Hair cards on CUDA:** scenes without curve hair render with a GPU kernel built without the curve code, which leaves room for more rays at once. Same hair-card scene, 512 samples, sampling time, mean of three runs; same image within the GPU's run-to-run spread. Kernels for RTX 20 to 50 cards, measured on an RTX 50 | 53.6 s | 46.2 s |

**Not in a release yet**, comes with the DLSS denoiser (entry 35):

| Change | Before | After |
|---|---|---|
| **DLSS support check** waits until DLSS is used, instead of costing about a second at every start. Start to first drawn 3D view in a window, the developer's preferences and add-ons, NVIDIA RTX 5070 Ti, mean of three runs; "Before" is the same build with this change off (official 5.3.1: 4.17 s) | 4.34 s | 3.10 s |

Every change is tested against official Blender built the same way and can be switched off.
The full list with names is in [fork/README.md](../fork/README.md#switches).

What it does not change
-----------------------

- **Add-ons keep working.** Same Python API, same version number, same bundled libraries.
- **Files stay compatible.** Same `.blend` format, in both directions.
- **Results stay the same.** Changes must give bit-for-bit the output of official Blender.
  Two known exceptions, which scripts are not supposed to rely on, are described in the
  [list of switches](../fork/README.md#switches) (`eval_mesh_share_idprops`, and
  `cycles_dlss_lazy_check`, which only matters in a build with DLSS).

Switching changes off
---------------------

Start Blender with the environment variable `BLENDER_FORK_DISABLE` set to `all`, or to the name
of one change. The fork then behaves exactly like official Blender for that change. How to do
it: [fork/TESTING.md](../fork/TESTING.md#switching-changes-off).

More
----

[fork/INDEX.md](../fork/INDEX.md) lists every document and what it answers. The most used:

| | |
|---|---|
| [fork/TESTING.md](../fork/TESTING.md) | Trying a release: install, switching changes off, what to report |
| [fork/ROADMAP.md](../fork/ROADMAP.md) | What is done, next, queued and planned |
| [fork/plans/05_playback_work_log.md](../fork/plans/05_playback_work_log.md) | Every change: what, why, how it was tested, the numbers |

Branches
--------

| Branch | Purpose |
|---|---|
| `perf` | The fork: official 5.3 plus one commit per change |
| `blender-v5.3-release` | Untouched copy of the official release branch |

License
-------

GNU General Public License, version 3, the same as Blender. Individual files may have a
different but compatible license. See [blender.org/about/license](https://www.blender.org/about/license).
