# Trying the test build

Flow Engine is an unofficial, experimental build based on Blender 5.3.1 for Windows 11 (64-bit).
It is not made or supported by the Blender Foundation. Please do not report problems with it to
blender.org; report them [here](https://github.com/Kenjjoo/blender-optimization-fork/issues).

What it changes and the measured gains are on the [front page](../.github/README.md).

## Before you start

- **Back up your files.** The build opens and saves the same `.blend` format as Blender 5.3,
  but it is a test build.
- **It shares settings and add-ons with Blender 5.3.** If you have official Blender 5.3
  installed, this build uses the same preferences, add-ons and extensions. To keep it fully
  separate, create an empty folder named `portable` next to `blender.exe` before the first
  start; it then keeps its own settings there and starts with factory defaults.

## Install and run

1. Download the zip from the [Releases page](https://github.com/Kenjjoo/blender-optimization-fork/releases).
2. Unzip it anywhere. Nothing is installed and nothing outside the folder is changed.
3. Start `blender.exe`.

To remove it, delete the folder.

## Switching changes off

Every change has a name and can be switched off without a different download. Set the
environment variable `BLENDER_FORK_DISABLE` before starting, in a Command Prompt opened in the
build's folder:

```
set BLENDER_FORK_DISABLE=all
blender.exe
```

`all` gives stock Blender 5.3.1 behaviour. To switch off single changes, list their names
separated by commas, for example `set BLENDER_FORK_DISABLE=subdiv_reuse_structure,orco_subsurf_cache`.
The names are in the [options table](README.md).

## What is useful to report

- **A wrong result**: anything that looks or behaves differently from official Blender 5.3.
  This is the most valuable report. Please check whether it goes away with
  `BLENDER_FORK_DISABLE=all`, and if you can, which single option causes it.
- **An add-on that misbehaves** in this build but works in official Blender 5.3.
- **Frame rates**: viewport playback fps on a heavy scene, in this build with and without
  `BLENDER_FORK_DISABLE=all`. Say what the scene contains (characters, modifiers, hair type,
  add-ons enabled) and your CPU.
- **Crashes**: what you did, and the crash file Blender writes to your temp folder.

## What to expect

The gains depend on the scene. The changes so far help most with:

- characters that use the Corrective Smooth modifier, many shape keys, or meshes with many
  custom properties (Daz characters),
- particle hair on a mesh with a Subdivision Surface modifier that runs on the CPU,
- add-ons that re-apply their settings on every frame during playback.

Scenes without these will play back like official Blender. Rendering is not changed yet.
