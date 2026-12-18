# 10 – DLSS denoising and the startup delay

Status (2026-12-18): steps 1 to 3 and 5 done (work log entry 35); the viewport with DLSS
(step 4), startup in a window (step 6) and the GPU part of step 7 need the GPU and are not done.

## What was found

Measured 2026-12-17 on the test system ([../TEST_SYSTEM.md](../TEST_SYSTEM.md)), release 0.1.1
against official 5.3.1. The time is from program start to the first drawn 3D view, on the
invisible desktop, with Blender's files already in memory. Each figure is typical of 3 to 4 runs.

| Setup | FLOW Engine 0.1.1 | Official 5.3.1 |
|---|---|---|
| The developer's own preferences and add-ons (OpenGL) | 2.9 s | 4.2 s |
| The same, Vulkan | 2.7 s | 4.0 s |
| Factory settings (Vulkan) | 0.9 s | 1.1 s |

With all switches off (`BLENDER_FORK_DISABLE=all`) FLOW Engine took the same time, so the
switches are not what makes it faster. **Most of the difference is a missing feature:**

- Official Blender is built with `WITH_DLSS=ON` (`build_files/cmake/config/blender_release.cmake`).
  The fork's builds, and the Clang stock reference, have it off, because the DLSS SDK headers
  are not in `lib/windows_x64`. So FLOW Engine 0.1.1 has no DLSS viewport denoiser. This was
  not listed as a known gap.
- In official, the first search for NVIDIA devices (`Device::available_devices` → `device_cuda_info`,
  `intern/cycles/device/cuda/device.cpp`) asks the driver whether DLSS Ray Reconstruction is
  supported (`DLSSDenoiser::is_device_supported`, `intern/cycles/integrator/denoiser_dlss.cpp`;
  its own comment calls this "an expensive call"). Official's Cycles log shows 1.3 s between
  "CUDA version supported by the driver" and "Added device". FLOW Engine runs the same code
  without the DLSS check in 0.014 s. Measured: the device search costs 1.15 to 1.3 s in official,
  0.01 s in FLOW Engine; the cause is read from the source and the log, by elimination.
- That search runs before the first frame is drawn whenever the preferences have a GPU set for
  Cycles, as in the setup measured here. With factory settings it is not run at startup.

DLSS is only offered for the **viewport** denoiser (`enum_preview_denoiser` in
`intern/cycles/blender/addon/properties.py`); final renders never use it. Read from the source.

## Goal

Add DLSS so FLOW Engine has everything official has, without the 1.15 s startup cost.

## Design: check DLSS only when it is needed (switch `cycles_dlss_lazy_check`)

Read from the source, the answer of the expensive check is used in only two places:

1. `info.denoisers & DENOISER_DLSS`, set in `device_cuda_info`, read only by
   `available_devices_func` (`intern/cycles/blender/python.cpp`, item 9 of each device tuple). In
   Python, item 9 is read only by `has_dlss_gpu_devices` (`properties.py`), which the interface
   calls only when DLSS is the chosen viewport denoiser.
2. Rendering itself (`use_dlss_denoiser` in `integrator/denoiser.cpp`, `sync.cpp` line 1219)
   calls `DLSSDenoiser::is_device_supported` directly. It does not use the flag from point 1,
   and that function keeps its answer per device.

The change, with the switch on:

- `device_cuda_info` no longer runs the check during the device search.
- A small new Python function, for example `_cycles.device_supports_dlss(device_id)`, runs the
  check (with its existing cache) for one device. `has_dlss_gpu_devices` calls it instead of
  reading item 9. That is the only Python change.
- Item 9 of the device tuple holds the cached answer if the check already ran, otherwise
  `False`. **The one visible difference:** a script that reads item 9 before DLSS was ever
  checked gets `False`. No add-on of the developer's reads it (to be confirmed by search before
  building). It goes in the switch list in [../README.md](../README.md), as for switch 7.

With the switch off, the check runs during the device search, as in official.

Who pays the 1.15 s then: the first time a viewport with DLSS selected is drawn or rendered, once
per session. Someone who never uses DLSS never pays it.

Upstream: the same change would help official Blender. It could be offered to Blender once it
has been measured here.

## Steps

| # | Step | Needs | Time (estimate) |
|---|---|---|---|
| 1 | Get the DLSS SDK headers (`nvsdk_ngx.h`, `nvsdk_ngx_defs.h`, `nvsdk_ngx_defs_dlssd.h`) from NVIDIA's public DLSS SDK into `sdk\`; read the licence; check it has the header-only mode Cycles uses (`NVSDK_NGX_HEADER_ONLY`) | the user's yes to download | 15 min |
| 2 | `fork_config.bat` sets `DLSS_SDK_ROOT` if the headers are there; the build turns `WITH_DLSS` on, as `OPTIX_ROOT_DIR` is handled today | – | 15 min |
| 3 | Build with DLSS, without the deferral. Check `_cycles.with_dlss` is true and the device search costs about 1.15 s, as in official | a build (all cores) | build time |
| 4 | Viewport with DLSS on the hidden desktop: does it denoise, does it look like official's DLSS? | GPU, ask first | 15 min |
| 5 | Write the deferral behind `cycles_dlss_lazy_check`, own commit, test script `test_dlss_lazy_check.py` (device search time; item 9; `has_dlss_gpu_devices` same answer as with the switch off) | a build | 1 to 2 h with build |
| 6 | Startup timing again, switch on and off, against official | GPU, ask first | 15 min |
| 7 | Identity check: CPU renders against the stock Clang build, as for every change; GPU final render against 0.1.1 | GPU for the second part, ask first | 30 min |

The kernels need no change: the DLSS filter kernels are compiled without a condition
(nothing in `intern/cycles/kernel` depends on `WITH_DLSS`), so the official precompiled kernels
the fork uses already have them.

## Open questions

- **Licence** ("NVIDIA RTX SDKs License", v. 2024-03-14, read 2026-12-18 from SDK tag
  v310.9.16). Building it for the developer's own use is covered. For a public release, four
  points need an answer first; this is a reading, not legal advice:
  - 4.e forbids using the SDK so that it becomes subject to an open source licence; Blender is
    GPL. Official Blender ships it (the commit is NVIDIA's own), but how that applies to a fork
    is not known.
  - Supplement 4: NVIDIA must be notified before a *commercial* release. Whether a free release
    counts is not known.
  - Supplement 7.1(b): applications that incorporate the SDK must name its use and show NVIDIA's
    marks on the splash screen and in the About box.
  - The SDK headers may not be published as source: they stay in `sdk\`, never in this
    repository.
- Until these are answered, public releases stay without DLSS; the code change can still be
  made, since a build without the headers simply has no DLSS, as today.
- **Application ID.** Cycles identifies itself to the driver with the ID NVIDIA gave Blender
  (`NGX_APPLICATION_ID` in `denoiser_dlss.cpp`). Whether a fork may use it unchanged is not known.
  It does not matter for a build only the developer uses; it does for a public release.
- **Which SDK version.** Blender's commit e1fa0c2805e does not say which DLSS SDK version it was
  built against. If the current public SDK does not match, an older one may be needed.
- Who searches for devices at startup in the measured setup (Cycles' own preferences, or an
  add-on) is not known; it does not change the design.
