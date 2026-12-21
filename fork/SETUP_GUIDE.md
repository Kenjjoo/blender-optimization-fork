# Building FLOW Engine (Windows)

Releases are built with **Clang** (`clang-cl` from Visual Studio), the same compiler official
Blender uses for Windows. With it, Cycles CPU images of the fork match the official download
exactly (work log entry 27). A build with Microsoft's compiler also works, but its Cycles
images differ from official ones in their noise pattern (entry 25).

Folder names below are relative to the folder that holds the checkout (`blender\`).

## 1. Tools (once)

| Tool | Notes |
|---|---|
| **Visual Studio 2022 or 2026** (Community is fine) | Workload **Desktop development with C++**, plus the components **C++ Clang tools for Windows** and **MSBuild support for LLVM (clang-cl) toolset**. |
| **Git for Windows** | With **Git LFS**, added to PATH. Git Bash is also what `run_checks.sh` uses. |
| **CMake** | Either installed and on PATH, or the copy bundled with Visual Studio ("C++ CMake tools for Windows"). The scripts find the bundled one. |

**Disk:** about 60 GB free for the source and libraries, plus about 11 GB per build folder. The
source path must not contain spaces.

**Optional speed-up:** add the source and build folders to the Windows Security exclusions.

## 2. For Cycles on the GPU (once per Blender version)

The build does not compile the Cycles GPU kernels; it copies the official ones. Without these
two folders the build still works, but Cycles renders on the CPU only (test builds 1 and 2 had
that problem, entry 24).

| Folder | What to put there | Why |
|---|---|---|
| `builds\official_5.3.1` | The official Blender 5.3.1 Windows zip, unpacked | Its precompiled GPU kernels (`5.3\scripts\addons_core\cycles\lib`) are copied into every build. They must come from exactly the release the fork is merged with; after merging a newer 5.3.x, unpack that release and change `OFFICIAL` in `fork\scripts\fork_config.bat`. |
| `sdk\optix-dev-9.0.0` | NVIDIA's OptiX headers, from github.com/NVIDIA/optix-dev, the version named in `build_files\buildbot\config\blender_version.cmake` (NVIDIA's license applies) | Needed at compile time for the OptiX device. Without them there is CUDA but no OptiX. |
| `sdk\dlss-sdk-310.9.16\include` | Seven header files from NVIDIA's DLSS SDK, github.com/NVIDIA/DLSS tag v310.9.16 (listed in `fork\scripts\fork_config.bat`; NVIDIA's license applies, never commit them) | Optional. With them the build turns `WITH_DLSS` on and has the DLSS viewport denoiser, as official Blender. Without them there is no DLSS. Public releases leave it out for now, see [plans/10_dlss_and_startup.md](plans/10_dlss_and_startup.md). |
| `sdk\cuda-13.4.1` | NVIDIA's CUDA toolkit 13.4.1, the version official Blender 5.3 compiles its kernels with (NVIDIA's license applies) | Optional. Only for `fork\scripts\compile_cuda_kernel.bat <arch>`, which compiles the kernel without curve traversal (switch `cycles_cuda_no_curve_kernel`) into `fork_kernels\` with official's flags, about 7 minutes per architecture on one core. |
| `fork_kernels` | Written by `compile_cuda_kernel.bat` | Optional. `build_unattended.bat` copies `kernel_fork_*.cubin.zst` from here next to the official kernels. Without it the build has only the official kernels, and the switch does nothing. |

Still not in the build: Intel GPU rendering (oneAPI) and AMD hardware ray tracing (HIP-RT).

## 3. Get the source

    git clone https://github.com/Kenjjoo/blender-optimization-fork.git blender
    cd blender
    git remote add upstream https://projects.blender.org/blender/blender.git
    git config core.longpaths true

## 4. Build

The scripts are in `fork\scripts`. Run them from a Command Prompt.

1. `01_check_tools.bat`: checks Git, Git LFS, CMake, Visual Studio, free space and the path.
2. `02_get_libraries.bat`: downloads Blender's official prebuilt libraries with `make update`
   (many GB, can take an hour). Answer **y** when asked.
3. Build with Clang, from the checkout:

   ```
   fork\scripts\build_unattended.bat clang builddir ..\build_windows_x64_vc18_clang_Release
   ```

   It downloads the libraries if they are missing, builds, checks the log for errors, and
   copies the GPU kernels into the build. Progress goes to `..\build_status.txt`, the compiler
   output to `..\build_log_<build folder name>.txt` (UTF-16). A first build takes about 15
   minutes on 32 threads; later builds only recompile what changed.
4. To start the build: `set FORK_BUILD_DIR=<full path of the build folder>`, then
   `fork\scripts\04_run_build.bat` from the same prompt. Without `FORK_BUILD_DIR` it starts the
   Microsoft-compiler build, if there is one.

`build_unattended.bat` arguments:

| Argument | Meaning |
|---|---|
| (none) | Microsoft's compiler, Blender's default build folder (`..\build_windows_x64_vc18_Release`) |
| `clang` | Build with Clang. Needs `builddir`, so the two compilers never share a folder. |
| `nodlss` | Leave DLSS out even if NVIDIA's headers are in `sdk\`. **Always use it for public releases** ([plans/10](plans/10_dlss_and_startup.md)). |
| `builddir <path>` | The build folder. The GPU kernels are copied into it after the build. A relative path is taken from the current folder. |
| `source <path>` | Build another checkout with these scripts, for example a git worktree of unmodified Blender for the stock reference. Its `lib\windows_x64` must exist already; a directory junction to this checkout's works. |

`03_build.bat` is the older interactive build with Microsoft's compiler. It does not copy the
GPU kernels, so its build renders Cycles on the CPU only. It is not used for releases.

### Packaging a release

```
fork\scripts\build_unattended.bat clang nodlss builddir <build folder>
python fork\scripts\package_release.py <build folder>\bin\Release <release folder> <version>
```

`package_release.py` leaves out build by-products, names the programs `FLOW Engine.exe` and
`FLOW Engine Launcher.exe` (in a build folder they keep Blender's names; the code knows both),
adds the readme from `release_readme.txt`, zips, checks and unpacks a copy for the tests. Push
before building: Blender shows the last pushed commit as its build number.

## 5. The stock reference

The checks compare the fork with unmodified Blender built the same way. The current reference
is 5.3.1 (`6dba84d904e`) built with Clang, from a second git worktree:

    git worktree add --detach ..\blender_stock_5.3.1 6dba84d904e
    fork\scripts\build_unattended.bat clang builddir ..\build_stock_5.3.1_clang source ..\blender_stock_5.3.1

Before the second command, link the worktree's `lib\windows_x64` to this checkout's (a
directory junction). `git status` in the worktree then warns about the library submodule; the
build is not affected.

## 6. Checks

`fork\tests\run_checks.sh`, see [tests/README.md](tests/README.md).

## 7. Updating to a new official 5.3.x

`05_sync_upstream.bat` fast-forwards `blender-v5.3-release` and merges it into `perf`. Then run
`02_get_libraries.bat` (the libraries may have changed), unpack the matching official release
(step 2), build, and run the checks.

## Settings shared with official Blender

The build reports the official version and reads the same user folder, so it shares
preferences, add-ons and extensions with an installed official 5.3. To keep it apart, create an
empty folder named `portable` next to `blender.exe` before the first start.
