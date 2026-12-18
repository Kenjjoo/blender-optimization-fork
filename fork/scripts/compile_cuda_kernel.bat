@echo off
rem Compiles the Cycles CUDA kernel variant the fork ships itself, for one card architecture,
rem with the flags official Blender uses (intern\cycles\kernel\device\cuda\CMakeLists.txt; many
rem architectures there, so no split compile), and compresses it like the official build.
rem
rem   compile_cuda_kernel.bat <arch> [full]
rem     <arch>  for example sm_120 (RTX 50), sm_89 (RTX 40), sm_86 (RTX 30)
rem     full    compile the regular kernel instead, to compare it with the official one
rem
rem Writes %FORK_KERNELS%\kernel_fork_nocurves_<arch>.cubin.zst (or kernel_full_<arch>.cubin.zst),
rem which build_unattended.bat copies into the build. Needs the CUDA toolkit official 5.3 uses
rem (13.4.1, see SETUP_GUIDE.md) in sdk\cuda-13.4.1 and Visual Studio. Takes about 6 minutes
rem for one architecture on one CPU core. See switch cycles_cuda_no_curve_kernel.
setlocal
call "%~dp0fork_config.bat"
if "%~1"=="" (
  echo Usage: compile_cuda_kernel.bat ^<arch^> [full]
  exit /b 1
)
set "ARCH=%~1"
set "NAME=kernel_fork_nocurves"
set "EXTRA=-D __KERNEL_FORK_NO_CURVE_TRAVERSAL__"
if /i "%~2"=="full" (
  set "NAME=kernel_full"
  set "EXTRA="
)
set "NVCC=%ROOT%\sdk\cuda-13.4.1\bin\nvcc.exe"
if not exist "%NVCC%" (
  echo CUDA compiler not found: %NVCC%
  exit /b 1
)
for %%i in ("%EXE%") do set "ZSTD=%%~dpizstd_compress.exe"
if not exist "%ZSTD%" (
  echo zstd_compress.exe not found next to %EXE%: build the fork first.
  exit /b 1
)
set "JUMP="
for /f "tokens=2 delims=_" %%v in ("%ARCH%") do if %%v GEQ 120 set "JUMP=--jump-table-density 80"
call "%VSPATH%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
if not exist "%FORK_KERNELS%" mkdir "%FORK_KERNELS%"
set "OUT=%FORK_KERNELS%\%NAME%_%ARCH%.cubin"
"%NVCC%" -arch=%ARCH% --cubin "%SRC%\intern\cycles\kernel\device\cuda\kernel.cu" -D CCL_NAMESPACE_BEGIN= -D CCL_NAMESPACE_END= -D NVCC -D _ALLOW_COMPILER_AND_STL_VERSION_MISMATCH -I "%SRC%\intern\cycles" -o "%OUT%" --force-cl-env-setup -std=c++17 --use_fast_math -Wno-deprecated-gpu-targets -D WITH_NANOVDB %JUMP% %EXTRA% || exit /b 1
"%ZSTD%" "%OUT%" "%OUT%.zst" || exit /b 1
del "%OUT%"
echo Written: %OUT%.zst
