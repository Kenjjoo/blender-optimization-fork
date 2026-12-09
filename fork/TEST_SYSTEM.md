# Test system

All measurements in `fork/plans/` and the readmes were taken on this one machine, except
the tester's scene on the front page (work log entry 26). Numbers will
differ on other hardware; the comparisons (stock versus fork on the same machine, same scene)
are what carry over.

| Part | Details |
|---|---|
| CPU | AMD Ryzen 9 9950X3D, 16 cores / 32 threads |
| Memory | 64 GB DDR5 (2 modules, 5200 MHz configured) |
| GPU | NVIDIA GeForce RTX 5070 Ti, 16 GB |
| GPU driver | NVIDIA 621.14 (Windows driver version 32.0.16.2114, dated 2026-10-27) |
| Main monitor | MSI MPG 491C OLED, 5120 × 1440 at 144 Hz, HDR capable |
| Second monitor | MSI MAG301RF, running at 3840 × 1620 (scaled) at 200 Hz |
| Storage | NVMe SSDs (Kingston KC3000 2 TB, Samsung 980 1 TB), plus SATA and external drives |
| Operating system | Windows 11 Home, build 26200 |
| Compiler | Visual Studio 2026 Community. Up to 0.1.0: Microsoft's compiler (MSVC 19.52). From 0.1.1 (2026-12-08): Clang 22.1.3 from Visual Studio, as official Blender. Blender's official prebuilt libraries for 5.3 |
| Blender base | Until 2026-12-07: `blender-v5.3-release` at `d76c863a8a2` (5.3.1 Release Candidate). Since then: official 5.3.1, `6dba84d904e` (work log entry 23) |

Recorded on 2026-12-05; compiler and base updated 2026-12-09. Hardware and driver as recorded
on 2026-12-05, not checked again.

Which compiler a figure was measured with matters when comparing figures from different work
log entries: Clang is up to about 9% faster in some steps (entry 27).

## How the measurements are run

- **Evaluation-only benchmarks and identity tests** run in background mode (`blender -b`), with
  no window and no GPU drawing.
- **Viewport playback tests** need a real window. They run on a separate, invisible Windows
  desktop (`fork/tests/run_on_hidden_desktop.ps1`), so nothing appears on the working desktop.
  A window there is not shown by the display, so presentation timing may differ from normal
  use; the time to compute and to draw a frame is measured the same way either way.
- Timing runs are done one at a time. Several Blender windows running at once get throttled.
- **Renders** run in the background (`blender -b`) on the device the preferences select
  (CUDA on this machine, unless a run says otherwise).
- "Stock" is an untouched build of the same source with the same compiler, kept in a separate
  folder. The fork with
  every option disabled (`BLENDER_FORK_DISABLE=all`) takes the same code paths as stock.
- On the main monitor, 24 fps divides evenly into 144 Hz (6 refreshes per frame), so an even
  cadence is possible there. On the second monitor at 200 Hz it does not (8.33 refreshes per
  frame). Frame rates in the logs are averages over a run.
