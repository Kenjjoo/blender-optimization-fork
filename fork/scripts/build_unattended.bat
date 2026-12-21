@echo off
rem Downloads the prebuilt libraries (if missing) and builds Blender without
rem asking any questions. Safe to re-run: it continues where it stopped.
rem
rem Usage: build_unattended.bat [clang] [nodlss] [builddir <full path>] [source <full path>]
rem   no arguments      MSVC, Blender's default build folder (..\build_windows_x64_vc18_Release)
rem   clang             compile with clang-cl from Visual Studio, as official Blender does;
rem                     needs builddir, so an MSVC and a Clang build never share a folder
rem   nodlss            leave DLSS out even if NVIDIA's headers are there: for public releases,
rem                     see fork\plans\10_dlss_and_startup.md
rem   builddir <path>   build folder to use (and to copy the GPU kernels into)
rem   source <path>     build another checkout with these scripts, for example a worktree of
rem                     unmodified Blender; its lib\windows_x64 must already be present
rem Progress goes to ..\..\..\build_status.txt, compiler output to ..\..\..\build_log.txt
rem (with builddir: ..\..\..\build_log_<build folder name>.txt).
setlocal
rem Keep the script folder now: SHIFT below also shifts %0.
set "SCRIPTS=%~dp0"
set "COMPILER=msvc"
set "FORK_BUILD_DIR="
set "OTHER_SRC="
set "NO_DLSS="
:args
if "%~1"=="" goto args_done
if /i "%~1"=="clang" (
  set "COMPILER=clang"
  shift
  goto args
)
if /i "%~1"=="nodlss" (
  set "NO_DLSS=1"
  shift
  goto args
)
if /i "%~1"=="builddir" (
  set "FORK_BUILD_DIR=%~f2"
  shift
  shift
  goto args
)
if /i "%~1"=="source" (
  set "OTHER_SRC=%~f2"
  shift
  shift
  goto args
)
echo Unknown argument: %~1
exit /b 1
:args_done
if "%COMPILER%"=="clang" if not defined FORK_BUILD_DIR (
  echo A Clang build needs its own folder: add builddir ^<full path^>.
  exit /b 1
)

call "%SCRIPTS%fork_config.bat"
if defined OTHER_SRC set "SRC=%OTHER_SRC%"
set "STATUS=%ROOT%\build_status.txt"
if defined FORK_BUILD_DIR for %%i in ("%FORK_BUILD_DIR%") do set "LOG=%ROOT%\build_log_%%~nxi.txt"
set "MAKE_ARGS="
if defined FORK_BUILD_DIR set "MAKE_ARGS=builddir %FORK_BUILD_DIR%"
if not "%COMPILER%"=="clang" goto compiler_done
rem Blender's find_llvm.cmd looks for clang-cl on PATH or in the registry; the copy that comes
rem with Visual Studio ("C++ Clang tools for Windows") is in neither, so name it.
set "LLVM_EXE=%VSPATH%\VC\Tools\Llvm\x64\bin\clang-cl.exe"
if not exist "%LLVM_EXE%" (
  echo clang-cl not found in Visual Studio: %LLVM_EXE%
  echo Install the Visual Studio components "C++ Clang tools for Windows" and
  echo "MSBuild support for LLVM (clang-cl) toolset".
  exit /b 1
)
set "MAKE_ARGS=clang %MAKE_ARGS%"
:compiler_done
pushd "%SRC%" || exit /b 1

echo [%date% %time%] started (%COMPILER%, source %SRC%, build folder %FORK_BUILD_DIR%) > "%STATUS%"
git config core.longpaths true

if not defined OTHER_SRC goto own_libs
if exist "lib\windows_x64\python" goto libs_done
echo lib\windows_x64 is missing in %SRC%. Link or copy it from the fork checkout first.
goto fail
:own_libs
if exist "lib\windows_x64\.git" goto libs_present
echo ==== Downloading prebuilt libraries (many GB) ====
echo [%date% %time%] downloading libraries >> "%STATUS%"
git config --local "submodule.lib/windows_x64.update" "checkout"
set GIT_LFS_SKIP_SMUDGE=1
git submodule update --progress --init "lib/windows_x64" || goto fail
set GIT_LFS_SKIP_SMUDGE=
:libs_present
rem Also completes a download that was interrupted earlier.
git -C "lib/windows_x64" lfs pull || goto fail
:libs_done
echo [%date% %time%] libraries ready >> "%STATUS%"

echo ==== Building ====
echo [%date% %time%] building >> "%STATUS%"
rem DLSS is off by default in Blender's CMake (only its release config turns it on), and
rem make.bat passes no extra options. Turn it on in the build folder's settings when the
rem headers are present (DLSS_SDK_ROOT, see fork_config.bat). A new build folder gets its
rem settings during the first make, so it is configured, switched over and built a second time.
set "DLSS_PASS=1"
if not defined NO_DLSS goto make_again
rem Release build: turn DLSS off again if an earlier build of this folder had it.
set "DLSS_SDK_ROOT="
set "BDIR=%FORK_BUILD_DIR%"
if not defined BDIR for %%i in ("%SRC%\..\build_windows_x64_vc18_Release") do set "BDIR=%%~fi"
if not exist "%BDIR%\CMakeCache.txt" goto make_again
findstr /c:"WITH_DLSS:BOOL=ON" "%BDIR%\CMakeCache.txt" >nul || goto make_again
cmake -DWITH_DLSS=OFF "%BDIR%" >nul || goto fail
echo [%date% %time%] DLSS turned off in %BDIR% >> "%STATUS%"
:make_again
set "BDIR=%FORK_BUILD_DIR%"
if not defined BDIR for %%i in ("%SRC%\..\build_windows_x64_vc18_Release") do set "BDIR=%%~fi"
set "DLSS_SWITCHED="
if defined DLSS_SDK_ROOT if exist "%BDIR%\CMakeCache.txt" findstr /c:"WITH_DLSS:BOOL=ON" "%BDIR%\CMakeCache.txt" >nul || (
  cmake -DWITH_DLSS=ON "-DDLSS_SDK_ROOT=%DLSS_SDK_ROOT%" "%BDIR%" >nul || goto fail
  echo [%date% %time%] DLSS turned on in %BDIR% >> "%STATUS%"
  set "DLSS_SWITCHED=1"
)
if defined DLSS_SWITCHED if "%DLSS_PASS%"=="2" goto make_run
if "%DLSS_PASS%"=="2" goto make_done
:make_run
powershell -NoProfile -ExecutionPolicy Bypass -Command "cmd /c '%SRC%\make.bat' %MAKE_ARGS% 2>&1 | Tee-Object -FilePath '%LOG%'"
if "%DLSS_PASS%"=="2" goto make_done
set "DLSS_PASS=2"
goto make_again
:make_done

set "KEEP_SRC=%SRC%"
call "%SCRIPTS%fork_config.bat"
set "SRC=%KEEP_SRC%"
if not defined EXE goto fail
rem An older blender.exe may still exist after a failed build, so also look for compiler,
rem linker and CMake errors in the log (MSVC style "error C1234:", Clang style "): error:").
powershell -NoProfile -Command "if (Select-String -Path '%LOG%' -Pattern ' error [A-Z]+[0-9]+:|\): error:|CMake Error|fatal error' -Quiet) { exit 1 } else { exit 0 }"
if errorlevel 1 goto fail

rem Cycles GPU kernels and the copyright file come from the official release, see OFFICIAL
rem in fork_config.bat. Without the kernels Cycles renders on the CPU only.
for %%i in ("%EXE%") do set "BIN=%%~dpi"
set "KERNELS=5.3\scripts\addons_core\cycles\lib"
if exist "%OFFICIAL%\%KERNELS%" goto copy_kernels
echo [%date% %time%] WARNING no GPU kernels: %OFFICIAL% not found >> "%STATUS%"
echo WARNING: %OFFICIAL% not found. This build renders Cycles on the CPU only.
goto kernels_done
:copy_kernels
robocopy "%OFFICIAL%\%KERNELS%" "%BIN%%KERNELS%" /E /NFL /NDL /NJH /NJS /NP >nul
copy /y "%OFFICIAL%\copyright.txt" "%BIN%copyright.txt" >nul
echo [%date% %time%] GPU kernels copied from %OFFICIAL% to %BIN% >> "%STATUS%"
if not exist "%FORK_KERNELS%\kernel_fork_*.cubin.zst" goto kernels_done
copy /y "%FORK_KERNELS%\kernel_fork_*.cubin.zst" "%BIN%%KERNELS%\" >nul
echo [%date% %time%] fork GPU kernels copied from %FORK_KERNELS% >> "%STATUS%"
:kernels_done

echo [%date% %time%] BUILD OK: %EXE% >> "%STATUS%"
echo.
echo BUILD OK: %EXE%
popd
exit /b 0

:fail
echo [%date% %time%] FAILED >> "%STATUS%"
echo.
echo FAILED. See the messages above and %LOG%
popd
exit /b 1
