Flow Engine
===========

**Flow Engine** is a performance-focused fork of [Blender](https://www.blender.org) 5.3 for heavy character
scenes. The aim is smooth viewport playback, without changing what Blender produces.

> [!NOTE]
> **Early stage.** Windows only so far, tested on one machine and one production scene.
> Not affiliated with or endorsed by the Blender Foundation.

Results so far
--------------

Production scene: two characters, 40,518 drivers, 17,468 shape keys, 2.9 million vertices.

| | Official 5.3 | This fork |
|---|---|---|
| Time to compute one frame | 31.9 ms | 17.9 ms |
| Viewport playback (target 24 fps) | 16.0 fps | 23.2 fps |
| Result (every bone and vertex) | – | identical |

Character with particle hair after a Subdivision modifier:

| | Official 5.3 | This fork |
|---|---|---|
| Time for one pose update | 88.5 ms | 41.2 ms |
| Result (every vertex and hair strand) | – | identical |

What it changes
---------------

- **Corrective Smooth** runs on all CPU cores. It was single-threaded.
- **Shape keys** are mixed in one parallel pass instead of one per key.
- **Custom properties** on a mesh are no longer copied and freed on every frame.
- **Animation that does not change** is not recomputed on every frame.
- **Geometry Nodes groups with drivers** are not re-run on every frame.
- **Driver bookkeeping** only touches the drivers that need it.
- **Autosave** waits until playback stops.
- **Particle hair after Subdivision** no longer makes Subdivision run twice per update.
- **Subdivision Surface on the CPU** uses several threads for its main step.

Each change is measured, tested against official Blender, and can be switched off.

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
