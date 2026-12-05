# Build setup (Windows)

Goal of the first round: build **stock Blender 5.3** from this repository without changes. That proves
the toolchain works and gives the baseline build every fork change is compared against.

## 1. Tools (once)

| Tool | Notes |
|---|---|
| **Visual Studio 2022 or 2026** (Community is fine) | With the **Desktop development with C++** workload. |
| **Git for Windows** | With **Git LFS**, added to PATH. |
| **CMake** | Either installed separately and on PATH, or the copy bundled with Visual Studio ("C++ CMake tools for Windows"). The scripts find the bundled one automatically. |

**Disk:** about 60 GB free. The source path must not contain spaces.

**Optional speed-up:** add the source and build folders to the Windows Security exclusions.

## 2. Get the source

    git clone https://github.com/Kenjjoo/blender-optimization-fork.git blender
    cd blender
    git remote add upstream https://projects.blender.org/blender/blender.git
    git config core.longpaths true

## 3. Run the scripts in `fork\scripts` in order

1. `01_check_tools.bat`: checks Git, Git LFS, CMake, Visual Studio, free space and the path.
2. `02_get_libraries.bat`: downloads Blender's official prebuilt libraries with `make update`
   (many GB, can take an hour). Answer **y** when asked.
3. `03_build.bat`: builds Blender into `..\build_windows_*`, saves the log to `..\build_log.txt`
   and prints the first errors, if any.
4. `04_run_build.bat`: shows the version the build reports and starts it.

Later: `05_sync_upstream.bat` merges new official 5.3.x commits into `perf`.

## Known gaps in the first build (expected)

- **Cycles GPU rendering (CUDA/OptiX) is probably missing.** Those kernels need NVIDIA's CUDA Toolkit
  and OptiX SDK at build time. They get added in a separate step once the basic build works.
- **The build shares settings and add-ons with an installed official 5.3**, because it reports the
  same version and reads the same user folder. Good for add-on parity; a portable config is the
  alternative if they should be kept apart.
