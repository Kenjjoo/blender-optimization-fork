# Trying the test build

FLOW Engine is an unofficial, experimental fork of Blender 5.3.1 for Windows 11 (64-bit).
It is not made or supported by the Blender Foundation. Please do not report problems with it to
blender.org; report them [here](https://github.com/Kenjjoo/blender-optimization-fork/issues).

What it changes and the measured gains are on the [front page](../.github/README.md). To build
it yourself (with Clang, as the releases are), see [SETUP_GUIDE.md](SETUP_GUIDE.md).

## Before you start

- **Use the latest version (0.1.1).** Test builds 1 and 2 rendered Cycles on the CPU only,
  whatever device was selected, and had four problems that are fixed since.
- **Cycles GPU rendering:** NVIDIA cards with OptiX or CUDA, AMD cards with HIP (without
  hardware ray tracing). OptiX and CUDA are tested; HIP is included (the official kernels) but
  has not been tried on an AMD card. Intel GPU rendering is not included; use official Blender
  for that. The NVIDIA DLSS viewport denoiser is not included either (up to 0.1.1); final
  renders never use it.
- **Comparing with the official download:** from 0.1.1 on this fork is built with the same
  compiler as official Blender (Clang), so Cycles CPU renders match official ones exactly on
  the test scene; GPU renders differ in the last digits, as official GPU renders do between
  runs. 0.1.0 was built with Microsoft's compiler, and its Cycles images differ from official
  ones in their noise pattern. To see what the fork's changes do, compare this build with
  itself started with `BLENDER_FORK_DISABLE=all`.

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
The names are in the [list of switches](README.md#switches).

## What is useful to report

- **A wrong result**: anything that looks or behaves differently from official Blender 5.3.
  This is the most valuable report. Please check whether it goes away with
  `BLENDER_FORK_DISABLE=all`, and if you can, which single option causes it.
- **An add-on that misbehaves** in this build but works in official Blender 5.3.
- **Frame rates**: viewport playback fps on a heavy scene, in this build with and without
  `BLENDER_FORK_DISABLE=all`. Say what the scene contains (characters, modifiers, hair type,
  add-ons enabled) and your CPU.
- **Crashes**: what you did, and the crash file Blender writes to your temp folder.

## Sending a performance report

[tools/performance_report.py](tools/performance_report.py) measures playback of the open file
and writes a text report. It changes nothing and saves nothing.

1. Open your `.blend` file, go to the Scripting workspace, open the script in the Text Editor
   and press Run Script.
2. Leave Blender alone for about 25 seconds while the animation plays.
3. The report is saved in your home folder as `blender_perf_report_<version>.txt`.

Quicker way to get the two FLOW Engine reports: put [tools/compare_fork_on_off.bat](tools/compare_fork_on_off.bat)
and `performance_report.py` next to `blender.exe` and drag your `.blend` file onto the batch
file. Blender opens twice, plays the file with the changes on and then off, and closes by
itself; both reports end up in your home folder.

The script works in official Blender too. The most useful set is three reports from the same file,
with the same window size and viewport shading: official Blender, this build, and this build
started with `BLENDER_FORK_DISABLE=all`. The third shows whether a difference comes from this
fork's changes or from the Blender version.

The report lists the program version, graphics card, enabled add-ons, counts of what is in
the scene (no object names), the time each add-on's own code takes per frame, and the
playback timings. Delete any line you do not want to share.

## What to expect

The gains depend on the scene. The changes so far help most with:

- characters that use the Corrective Smooth modifier, many shape keys, or meshes with many
  custom properties (Daz characters),
- particle hair on a mesh with a Subdivision Surface modifier that runs on the CPU,
- add-ons that re-apply their settings on every frame during playback.

Scenes without these will play back like official Blender. Rendering is not changed in 0.1.1
(a first Cycles change is in development, see the [roadmap](ROADMAP.md)).
