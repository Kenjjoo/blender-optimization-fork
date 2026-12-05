@echo off
setlocal
call "%~dp0fork_config.bat"
echo ==== Blender fork: build ====
echo The full log is also saved to %LOG%
echo First build takes a while; later builds only recompile what changed.
echo.
pushd "%SRC%" || goto fail

powershell -NoProfile -ExecutionPolicy Bypass -Command "cmd /c '%SRC%\make.bat' 2>&1 | Tee-Object -FilePath '%LOG%'"
popd

echo.
echo ==== First errors in the log (empty = none found) ====
powershell -NoProfile -Command "Select-String -Path '%LOG%' -Pattern ' error [A-Z]+[0-9]+|CMake Error|fatal error' | Select-Object -First 15 | ForEach-Object { $_.Line }"

echo.
echo ==== Built blender.exe ====
dir /b /s "%ROOT%\build_windows_*\bin\Release\blender.exe" 2>nul
if errorlevel 1 (echo Not found - the build failed. See build_log.txt.) else (echo Next: 04_run_build.bat)
pause
exit /b 0

:fail
echo Source folder not found.
pause
exit /b 1
