FLOW Engine
===========

**FLOW Engine** is an optimization fork of [Blender](https://www.blender.org) 5.3. The aim is a faster
Blender overall, without changing what it produces. The current work is viewport playback on
heavy character scenes; hair and rendering are next.

**[Download FLOW Engine 0.1.1](https://github.com/Kenjjoo/blender-optimization-fork/releases/latest)** (Windows 64-bit, based on official Blender 5.3.1) · [How to try it](../fork/TESTING.md)

Created by [Kenjjoo](https://github.com/Kenjjoo) (@KenjjooNSFW).

> [!NOTE]
> **Early stage.** Windows only so far, tested on one machine and one production scene.
> Cycles renders on NVIDIA cards (OptiX and CUDA) and AMD cards (HIP) from version 0.1.0 on;
> the earlier test builds 1 and 2 rendered on the CPU only. Intel GPU rendering is not included.
> From 0.1.1 on it is built with Clang, like the official download; Cycles CPU renders of
> the test scene match official Blender 5.3.1 exactly.
> Not affiliated with or endorsed by the Blender Foundation.

Results so far
--------------

Production scene: two characters, 40,518 drivers, 17,468 shape keys, 2.9 million vertices.

| | Official 5.3 | This fork |
|---|---|---|
| Time to compute one frame | 31.9 ms | 17.9 ms |
| Viewport playback (target 24 fps) | 16.0 fps | 24.0 fps |
| Result (every bone and vertex) | – | identical |

Character with particle hair after a Subdivision modifier:

| | Official 5.3 | This fork |
|---|---|---|
| Time for one pose update | 88.5 ms | about 27.5 ms |
| Viewport playback (measured before the last change) | 9.9 fps | 28.2 fps |
| Result (every vertex and hair strand) | – | identical |

A tester's scene, measured on their machine with the fork's changes off and on (a character
with 6,500 drivers and 6,600 shape keys in a scene of 1,650 objects, most of it not moving
during playback):

| | Changes off | Changes on |
|---|---|---|
| Time to compute one frame | 204.5 ms | 10.1 ms |
| Viewport playback (target 24 fps) | 4.7 fps | 24.0 fps |

This gain is unusually large because most of that scene stands still: the fork does not
recompute animation that does not change. Scenes where everything moves gain less.

What it changes
---------------

Each row compares official Blender 5.3 with this fork on the same file and machine.

**Production scene** (time to compute one frame, each change added to the ones above it):

| Change | Official 5.3 | This fork |
|---|---|---|
| **Corrective Smooth** runs on all CPU cores instead of one | 31.9 ms | 21.0 ms |
| **Shape keys** are mixed in one parallel pass instead of one per key | 21.0 ms | 20.6 ms |
| **Custom properties** on a mesh are no longer copied and freed every frame | 20.6 ms | 17.9 ms |
| **An add-on that re-applies its settings on every frame** no longer makes every editor redraw (time to draw one frame) | about 22 ms | about 10.5 ms |

**Character with particle hair** (time for one pose update, each change added to the one above):

| Change | Official 5.3 | This fork |
|---|---|---|
| **Hair after Subdivision** no longer makes Subdivision run twice | 88.5 ms | 53.4 ms |
| **Subdivision on the CPU** uses several threads for its main step | 53.4 ms | 41.2 ms |
| **Subdivision on the CPU** reuses its unchanged structure between updates | about 42 ms | about 30 ms |
| **Hair systems in a row** share one mesh conversion (that step only) | 3.1 ms | 2.0 ms |
| **Hair** keeps its converted copy of the mesh between updates instead of rebuilding it | about 29 ms | about 27.5 ms |

**Other changes** (measured on test scenes built for the purpose):

| Change | Official 5.3 | This fork |
|---|---|---|
| **Animation that does not change** is not recomputed every frame (viewport playback) | 12.8 fps | 24 fps |
| **Geometry Nodes groups with drivers** are not re-run every frame | 10.1 ms | 0.001 ms |
| **Driver bookkeeping** only touches the drivers that need it | 1.67 ms | 0.66 ms |
| **Autosave** waits until playback stops | pause during playback | no pause |

Every change gives the same result as official Blender, is tested against it, and can be
switched off.

What it does not change
-----------------------

- **Add-ons keep working.** Same Python API, same version number, same bundled libraries.
- **Files stay compatible.** Same `.blend` format, in both directions.
- **Results stay the same.** Changes must give bit-for-bit the output of official Blender.

Switching changes off
---------------------

Start Blender with the environment variable `BLENDER_FORK_DISABLE` set to `all`, or to the name
of one change. The fork then behaves exactly like official Blender for that change.

More
----

| | |
|---|---|
| [fork/ROADMAP.md](../fork/ROADMAP.md) | What is done, in progress, queued and planned |
| [fork/TESTING.md](../fork/TESTING.md) | Trying a test build: install, switching changes off, what to report |
| [fork/README.md](../fork/README.md) | Goals, rules, list of options, how to roll back |
| [fork/plans/05_playback_work_log.md](../fork/plans/05_playback_work_log.md) | Every change: what, why, how it was tested, the numbers |
| [fork/TEST_SYSTEM.md](../fork/TEST_SYSTEM.md) | Hardware, driver and how measurements are taken |
| [fork/plans/06_addon_costs.md](../fork/plans/06_addon_costs.md) | Playback cost of each installed add-on |
| [fork/SETUP_GUIDE.md](../fork/SETUP_GUIDE.md) | Building on Windows |
| [fork/plans/](../fork/plans/) | Surveys of what else could be improved |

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
