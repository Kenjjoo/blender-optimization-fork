@echo off
setlocal
call "%~dp0fork_config.bat"
echo ==== Blender fork: merge new official %UPSTREAM_BRANCH% commits ====
pushd "%SRC%" || goto fail
git diff --quiet || (echo You have uncommitted changes - commit or stash them first. & goto failpop)
git fetch upstream || goto failpop
git checkout %UPSTREAM_BRANCH% || goto failpop
git merge --ff-only upstream/%UPSTREAM_BRANCH% || goto failpop
git checkout %FORK_BRANCH% || goto failpop
git merge %UPSTREAM_BRANCH% || goto failpop
popd
echo.
echo Merged. Next: 02_get_libraries.bat (libraries may have changed), then 03_build.bat.
echo Push when the build works:
echo   git push --no-verify origin %UPSTREAM_BRANCH% %FORK_BRANCH%
pause
exit /b 0

:failpop
popd
:fail
echo.
echo FAILED or needs manual conflict resolution. See the messages above.
pause
exit /b 1
