@echo off
setlocal
call "%~dp0fork_config.bat"
echo ==== Blender fork: tool check ====
echo Source folder: %SRC%
echo.
set "PROBLEMS=0"

where git >nul 2>&1
if errorlevel 1 (echo [MISSING] Git for Windows - install it and tick "add to PATH" & set "PROBLEMS=1") else (echo [ok] Git)

git lfs version >nul 2>&1
if errorlevel 1 (echo [MISSING] Git LFS - reinstall Git for Windows with "Git LFS" ticked & set "PROBLEMS=1") else (echo [ok] Git LFS)

where cmake >nul 2>&1
if errorlevel 1 (echo [MISSING] CMake - install it, or add the "C++ CMake tools for Windows" component in the Visual Studio Installer & set "PROBLEMS=1") else (for /f "delims=" %%c in ('where cmake') do echo [ok] CMake: %%c)

if defined VSPATH (echo [ok] Visual Studio with C++ tools: %VSPATH%) else (echo [MISSING] Visual Studio 2022 or 2026 with the "Desktop development with C++" workload & set "PROBLEMS=1")

if not "%SRC%"=="%SRC: =%" (echo [PROBLEM] The source path contains a space - move the folder & set "PROBLEMS=1")

set "DRIVE=%SRC:~0,1%"
set "FREEGB="
for /f %%f in ('powershell -NoProfile -Command "[math]::Floor((Get-PSDrive %DRIVE%).Free/1GB)"') do set "FREEGB=%%f"
if defined FREEGB (
  if %FREEGB% LSS 60 (echo [WARN] Only %FREEGB% GB free on %DRIVE%: - aim for 60 GB or more) else (echo [ok] %FREEGB% GB free on %DRIVE%:)
)

echo.
if "%PROBLEMS%"=="0" (echo All good. Next: 02_get_libraries.bat) else (echo Fix the items above, then run this again.)
pause
