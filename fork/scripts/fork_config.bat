@echo off
rem ===== Blender optimization fork: shared settings =====
rem Paths are derived from where this script lives (<SRC>\fork\scripts), so
rem nothing needs editing. The source path must NOT contain spaces
rem (Blender's build does not support them).
for %%i in ("%~dp0..\..") do set "SRC=%%~fi"
for %%i in ("%SRC%\..") do set "ROOT=%%~fi"

rem Official release branch this fork is based on, and the fork's own branch.
set "UPSTREAM_BRANCH=blender-v5.3-release"
set "FORK_BRANCH=perf"

set "LOG=%ROOT%\build_log.txt"

rem Visual Studio (2022 or 2026) with the C++ toolset.
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "VSPATH="
if exist "%VSWHERE%" for /f "usebackq delims=" %%p in (`"%VSWHERE%" -latest -version [17.0^,19.0^) -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSPATH=%%p"

rem Blender's make.bat needs cmake on PATH. If it is not installed separately,
rem fall back to the copy that ships with Visual Studio.
where cmake >nul 2>&1
if errorlevel 1 if defined VSPATH if exist "%VSPATH%\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe" set "PATH=%VSPATH%\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin;%PATH%"

rem Newest built blender.exe, if any (empty when nothing is built yet).
set "EXE="
for /d %%d in ("%ROOT%\build_windows_*") do if exist "%%d\bin\Release\blender.exe" set "EXE=%%d\bin\Release\blender.exe"
