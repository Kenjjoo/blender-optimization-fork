# Test system

All measurements in `fork/plans/` and the readmes were taken on this one machine. Numbers will
differ on other hardware; the comparisons (stock versus fork on the same machine, same scene)
are what carry over.

| Part | Details |
|---|---|
| CPU | AMD Ryzen 9 9950X3D, 16 cores / 32 threads |
| Memory | 64 GB DDR5 (2 modules, 5200 MHz configured) |
| GPU | NVIDIA GeForce RTX 5070 Ti, 16 GB |
| GPU driver | NVIDIA 621.14 (Windows driver version 32.0.16.2114, dated 2026-10-27) |
| Display | 3840 × 1620 at 199 Hz |
| Storage | NVMe SSDs (Kingston KC3000 2 TB, Samsung 980 1 TB), plus SATA and external drives |
| Operating system | Windows 11 Home, build 26200 |
| Compiler | Visual Studio 2026 Community (MSVC 19.52), Blender's official prebuilt libraries for 5.3 |
| Blender base | `blender-v5.3-release` at `d76c863a8a2`, reports 5.3.1 Release Candidate |

Recorded on 2026-12-05.

## How the measurements are run

- **Evaluation-only benchmarks and identity tests** run in background mode (`blender -b`), with
  no window and no GPU drawing.
- **Viewport playback tests** need a real window. They run on a separate, invisible Windows
  desktop (`fork/tests/run_on_hidden_desktop.ps1`), so nothing appears on the working desktop.
  A window there is not shown by the display, so presentation timing may differ from normal
  use; the time to compute and to draw a frame is measured the same way either way.
- Timing runs are done one at a time. Several Blender windows running at once get throttled.
- "Stock" is an untouched build of the same source, kept in a separate folder. The fork with
  every option disabled (`BLENDER_FORK_DISABLE=all`) takes the same code paths as stock.
- 24 fps at 199 Hz does not divide evenly (8.29 refreshes per frame), so on this display a
  perfectly even 24 fps cadence is not possible without variable refresh; frame rates in the
  logs are averages over the run.
