Blender Optimization Fork
=========================

> [!WARNING]
> **Very early draft. Nothing is done yet.** This repository currently contains
> unmodified Blender 5.3 source plus the fork's setup scripts and notes. No
> optimization has been implemented or measured.

A personal, performance-focused fork of [Blender](https://www.blender.org) based on the official
`blender-v5.3-release` branch.

Goals
-----

- **Viewport performance.** Find where interactive work (posing dense rigs, shape keys, transforming,
  playback) is limited by a single CPU core, and make those paths use multiple cores.
- **Rendering pipeline.** Look for optimizations in the render pipeline where possible.

Which changes come first is decided by profiling real scenes, not by guessing.

Rules of the fork
-----------------

- Stays compatible with add-ons made for official Blender: the Python API is unchanged, the build reports
  the official version number, and it is built with Blender's official prebuilt libraries.
- Same `.blend` file format. Files open in official Blender and back.
- Every change sits behind an on/off toggle so it can be compared against stock behaviour.
- Kept up to date with official 5.3.x releases.

Branches
--------

| Branch | Purpose |
|---|---|
| `perf` | The fork. Official 5.3 plus one small, separate patch per change. |
| `blender-v5.3-release` | Untouched mirror of the official release branch (the baseline). |

More detail: [fork/README.md](../fork/README.md) · build setup: [fork/SETUP_GUIDE.md](../fork/SETUP_GUIDE.md)

Cloning
-------

Git LFS files are fetched from the official Blender server (see `.lfsconfig`), so a normal clone works:

    git clone https://github.com/Kenjjoo/blender-optimization-fork.git blender

About Blender
-------------

Blender is the free and open source 3D creation suite. This fork is not affiliated with or endorsed by the
Blender Foundation. For official Blender, see [blender.org](https://www.blender.org) and
[projects.blender.org](https://projects.blender.org).

License
-------

Blender as a whole is licensed under the GNU General Public License, Version 3, and so is this fork.
Individual files may have a different but compatible license.
See [blender.org/about/license](https://www.blender.org/about/license) for details.
