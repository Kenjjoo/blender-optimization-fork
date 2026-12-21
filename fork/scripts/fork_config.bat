@echo off
rem ===== FLOW Engine: shared settings =====
rem Paths are derived from where this script lives (<SRC>\fork\scripts), so
rem nothing needs editing. The source path must NOT contain spaces
rem (Blender's build does not support them).
for %%i in ("%~dp0..\..") do set "SRC=%%~fi"
for %%i in ("%SRC%\..") do set "ROOT=%%~fi"

rem Official release branch this fork is based on, and the fork's own branch.
set "UPSTREAM_BRANCH=blender-v5.3-release"
set "FORK_BRANCH=perf"

set "LOG=%ROOT%\build_log.txt"

rem Official Blender release of the same version as the fork is based on, unpacked. Its
rem precompiled Cycles GPU kernels are copied into the build (see build_unattended.bat):
rem compiling them needs the CUDA toolkit and the OptiX SDK, which a normal setup lacks.
rem Must be exactly the release the fork is merged with, or the kernels do not fit.
set "OFFICIAL=%ROOT%\builds\official_5.3.1"

rem NVIDIA OptiX headers, needed to compile Cycles with OptiX support. Not part of Blender's
rem library download: get the version in build_files\buildbot\config\blender_version.cmake
rem from https://github.com/NVIDIA/optix-dev (NVIDIA's license applies) and unpack it here.
rem Without them the build has no OptiX device, only CUDA.
if exist "%ROOT%\sdk\optix-dev-9.0.0\include\optix.h" set "OPTIX_ROOT_DIR=%ROOT%\sdk\optix-dev-9.0.0"

rem NVIDIA DLSS SDK headers, needed for the DLSS viewport denoiser (official Blender has it).
rem Not part of Blender's library download: from https://github.com/NVIDIA/DLSS, tag v310.9.16,
rem only these files of its include folder: nvsdk_ngx.h, nvsdk_ngx_defs.h,
rem nvsdk_ngx_defs_dlssd.h, nvsdk_ngx_params.h, nvsdk_ngx_loader.h, nvsdk_ngx_standalone_cuda.h,
rem nvsdk_ngx_standalone_common.h. NVIDIA's license applies; never add them to the repository.
rem Without them, or with the nodlss argument (releases), the build has no DLSS. See fork\plans\10_dlss_and_startup.md.
if exist "%ROOT%\sdk\dlss-sdk-310.9.16\include\nvsdk_ngx.h" set "DLSS_SDK_ROOT=%ROOT%\sdk\dlss-sdk-310.9.16"

rem Cycles CUDA kernels the fork compiles itself (fork\scripts\compile_cuda_kernel.bat), added
rem beside the official ones: kernel_fork_nocurves_sm_XY.cubin.zst, see switch
rem cycles_cuda_no_curve_kernel. Without them the build uses only the official kernels.
set "FORK_KERNELS=%ROOT%\fork_kernels"

rem Visual Studio (2022 or 2026) with the C++ toolset.
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "VSPATH="
if exist "%VSWHERE%" for /f "usebackq delims=" %%p in (`"%VSWHERE%" -latest -version [17.0^,19.0^) -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSPATH=%%p"

rem Blender's make.bat needs cmake on PATH. If it is not installed separately,
rem fall back to the copy that ships with Visual Studio.
where cmake >nul 2>&1
if errorlevel 1 if defined VSPATH if exist "%VSPATH%\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe" set "PATH=%VSPATH%\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin;%PATH%"

rem The blender.exe to use (empty when nothing is built yet). FORK_BUILD_DIR, if set (full
rem path of a build folder, see build_unattended.bat), names it explicitly. Otherwise the
rem default MSVC build folder is used: folders with "clang" in their name are skipped, so a
rem second (Clang) build folder never takes its place.
set "EXE="
if defined FORK_BUILD_DIR (
  if exist "%FORK_BUILD_DIR%\bin\Release\blender.exe" set "EXE=%FORK_BUILD_DIR%\bin\Release\blender.exe"
  goto :eof
)
for /f "delims=" %%d in ('dir /b /ad "%ROOT%\build_windows_*" 2^>nul ^| findstr /v /i "clang"') do if exist "%ROOT%\%%d\bin\Release\blender.exe" set "EXE=%ROOT%\%%d\bin\Release\blender.exe"
