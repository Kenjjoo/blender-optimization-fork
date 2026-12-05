@echo off
rem Downloads the prebuilt libraries (if missing) and builds Blender without
rem asking any questions. Safe to re-run: it continues where it stopped.
rem Progress goes to the window and to ..\..\..\build_log.txt
setlocal
call "%~dp0fork_config.bat"
set "STATUS=%ROOT%\build_status.txt"
pushd "%SRC%" || exit /b 1

echo [%date% %time%] started > "%STATUS%"
git config core.longpaths true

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
echo [%date% %time%] libraries ready >> "%STATUS%"

echo ==== Building ====
echo [%date% %time%] building >> "%STATUS%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "cmd /c '%SRC%\make.bat' 2>&1 | Tee-Object -FilePath '%LOG%'"

call "%~dp0fork_config.bat"
if not defined EXE goto fail
rem An older blender.exe may still exist after a failed build, so also look for compiler,
rem linker and CMake errors in the log.
powershell -NoProfile -Command "if (Select-String -Path '%LOG%' -Pattern ' error [A-Z]+[0-9]+:|CMake Error|fatal error' -Quiet) { exit 1 } else { exit 0 }"
if errorlevel 1 goto fail
echo [%date% %time%] BUILD OK >> "%STATUS%"
echo.
echo BUILD OK. Run 04_run_build.bat to start it.
popd
exit /b 0

:fail
echo [%date% %time%] FAILED >> "%STATUS%"
echo.
echo FAILED. See the messages above and %LOG%
popd
exit /b 1
