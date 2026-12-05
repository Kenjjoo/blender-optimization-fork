@echo off
setlocal
call "%~dp0fork_config.bat"
echo ==== Blender fork: download / update prebuilt libraries ====
echo Downloads Blender's official prebuilt libraries for %UPSTREAM_BRANCH%
echo into %SRC%\lib\windows_x64 (many GB on the first run).
echo Run it from the perf branch with no uncommitted changes.
echo If it asks whether to download libraries, answer y.
echo.
pushd "%SRC%" || goto fail
git config core.longpaths true
call make.bat update || goto failpop
popd
echo.
echo Done. Next: 03_build.bat
pause
exit /b 0

:failpop
popd
:fail
echo.
echo FAILED. Copy the first error block above.
pause
exit /b 1
