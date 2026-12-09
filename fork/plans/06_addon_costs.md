# Cost of installed add-ons during playback

> **What became of this (2026-12-09): historical measurement** (Microsoft-compiler build, all fork changes on). Later, `python_unchanged_write_no_redraw` (work log entry 21) removed most of Photographer's drawing cost with the add-on left enabled, so the table no longer describes the current build.

Status: **measured** on the production test scene, 2026-12-05. See
[../TEST_SYSTEM.md](../TEST_SYSTEM.md) for the machine and method.

## Result

Of the 40 enabled add-ons, **one has a clear cost during playback: Photographer, about 13 ms
per frame.** Every other add-on is within measurement noise.

| | Compute | Draw | Total per frame | Frame rate |
|---|---|---|---|---|
| All add-ons enabled (6 runs) | 19.3 ms | 22.3 ms | 41.6 ms | 22.3 fps |
| Photographer disabled | 16.6 ms | 11.6 ms | 28.2 ms | 24.0 fps (the target) |

The frame budget at 24 fps is 41.7 ms. With Photographer disabled a frame needs 28 ms.

Why Photographer costs this much here: on every frame its handler marks the camera and the
Scene as changed. That forces a second evaluation pass and a redraw of every editor, including
a full rebuild of the Outliner (7.4 ms on its own in this scene).

## Method

- Scene: the production test scene (two characters, 40,518 drivers, 17,468 shape keys,
  2.9 million vertices), its own layout with three 3D viewports, 24 fps, "Play Every Frame".
- Build: FLOW Engine with all options on.
- Each run: load the scene, disable one add-on **for that run only** (preferences are not
  saved), play for 12 seconds, record the frame timing log.
- Runs are on a separate invisible desktop, one at a time.
- **Noise:** with nothing disabled, six runs gave totals between 39.5 and 43.0 ms and
  21.5 to 22.7 fps. A difference under about 3 ms per frame is not distinguishable from noise.
- Runs disturbed by other programs were repeated. A run counts as disturbed when its compute
  time is well above the baseline, because disabling an add-on cannot make computing slower.
- "Per-frame hooks" lists whether the add-on registers code that runs on every frame change
  or scene update. An add-on without such hooks can still cost time through panels or timers.
- Frame rate cannot exceed the 24 fps target, so "Total per frame" is the better comparison.

## All add-ons

"vs all enabled" is the change in total time per frame when that add-on is disabled. Negative
means the scene got faster without it.

| Add-on | Version | Per-frame hooks | Compute (ms) | Draw (ms) | Total (ms) | vs all enabled (ms) | Frame rate | Verdict |
|---|---|---|---|---|---|---|---|---|
| Photographer | 5.6.1 | frame change, scene update | 16.6 | 11.6 | 28.2 | -13.4 | 24.0 | **costs 13 ms per frame** |
| Blendkit Online Asset Library | 3.21.8 | none | 19.2 | 19.9 | 39.1 | -2.5 | 23.9 | within noise |
| Personal add-on 1 | – | frame change | 19.1 | 20.5 | 39.6 | -2.0 | 23.7 | within noise |
| Personal add-on 7 | – | scene update | 19.6 | 20.4 | 40.0 | -1.6 | 21.8 | within noise |
| Camera Shakify | 0.5.1 | none | 19.2 | 20.9 | 40.1 | -1.5 | 23.4 | within noise |
| glTF 2.0 format | 5.3.43 | none | 19.3 | 22.3 | 41.6 | +0.0 | 23.2 | within noise |
| The City Generator | 1.0.0 | none | 19.1 | 22.6 | 41.7 | +0.1 | 23.0 | within noise |
| Personal add-on 4 | – | none | 19.1 | 22.7 | 41.8 | +0.2 | 23.2 | within noise |
| RGB MoCap to MHX Retarget | 1.4.0 | none | 19.2 | 22.8 | 42.0 | +0.4 | 22.9 | within noise |
| Koelet3D | 1.0.33 | none | 19.1 | 23.0 | 42.1 | +0.5 | 22.7 | within noise |
| Node Wrangler | 4.1.0 | none | 19.3 | 22.8 | 42.1 | +0.5 | 22.8 | within noise |
| DAZ Importer | 5.2.1 | none | 19.6 | 22.6 | 42.2 | +0.6 | 22.5 | within noise |
| MustardUI | 2026.7.0 | none | 19.1 | 23.1 | 42.2 | +0.6 | 22.5 | within noise |
| Personal add-on 3 | – | frame change, scene update | 19.2 | 23.0 | 42.2 | +0.6 | 22.7 | within noise |
| Personal add-on 5 | – | none | 19.2 | 23.1 | 42.3 | +0.7 | 22.1 | within noise |
| Scalable Vector Graphics (SVG) 1.1 format | – | none | 19.5 | 22.8 | 42.3 | +0.7 | 22.8 | within noise |
| Third-party add-on 1 (name withheld) | – | none | 19.2 | 23.1 | 42.3 | +0.7 | 22.6 | within noise |
| engon | 1.8.0 | none | 19.3 | 23.1 | 42.4 | +0.8 | 22.8 | within noise |
| BioVision Motion Capture (BVH) format | 1.0.1 | none | 19.1 | 23.4 | 42.5 | +0.9 | 22.7 | within noise |
| CloudRig | 2.2.28 | none | 19.4 | 23.1 | 42.5 | +0.9 | 22.3 | within noise |
| BoneDynamics Pro | 1.6.0 | none | 19.3 | 23.3 | 42.6 | +1.0 | 22.7 | within noise |
| DazToBlender | 2024.2.17.107 | none | 19.2 | 23.4 | 42.6 | +1.0 | 22.5 | within noise |
| EyeForge | 1.8.0 | none | 19.5 | 23.1 | 42.6 | +1.0 | 21.7 | within noise |
| Fluid Painter | 1.4.0 | scene update | 19.3 | 23.3 | 42.6 | +1.0 | 22.5 | within noise |
| Pose Library | 2.0 | none | 19.3 | 23.3 | 42.6 | +1.0 | 22.6 | within noise |
| Third-party add-on 2 (name withheld) | – | none | 19.5 | 23.1 | 42.6 | +1.0 | 22.1 | within noise |
| Cycles Render Engine | – | none | 19.2 | 23.5 | 42.7 | +1.1 | 22.7 | within noise |
| Proxy Picker | 1.1.10 | scene update | 19.4 | 23.3 | 42.7 | +1.1 | 22.0 | within noise |
| MHX Runtime System | 5.2.0 | none | 19.4 | 23.4 | 42.8 | +1.2 | 22.3 | within noise |
| Personal add-on 6 | – | scene update | 19.4 | 23.4 | 42.8 | +1.2 | 22.6 | within noise |
| Unreal PSK/PSA (.psk/.psa) | 9.1.3 | none | 19.3 | 23.5 | 42.8 | +1.2 | 22.4 | within noise |
| FBX format | 5.15.0 | none | 19.4 | 23.5 | 42.9 | +1.3 | 22.1 | within noise |
| UV Layout | 1.2.0 | none | 20.1 | 22.8 | 42.9 | +1.3 | 21.8 | within noise |
| Auto-Rig Pro Tools | 3.76.31 | frame change | 20.4 | 22.6 | 43.0 | +1.4 | 21.2 | within noise |
| Auto-Rig Pro | 3.76.43 | frame change | 20.2 | 22.8 | 43.0 | +1.4 | 22.2 | within noise |
| Uber Compositor | 1.4.1 | none | 19.5 | 23.6 | 43.1 | +1.5 | 22.3 | within noise |
| Personal add-on 2 | – | none | 19.6 | 23.7 | 43.3 | +1.7 | 21.1 | within noise |
| Vaerhon's FX Hair Curves Tool | 0.1 | none | 19.8 | 23.9 | 43.7 | +2.1 | 21.7 | within noise |
| Cyberpunk Theme | 2.0.2 | none | 20.3 | 23.8 | 44.1 | +2.5 | 21.5 | within noise |
| Auto-Rig Pro: Quick Rig | 1.26.46 | none | 20.1 | 25.3 | 45.4 | +3.8 | 19.9 | within noise |

Add-ons listed as "Personal add-on" are private projects; they are not part of this
repository and are not named here.

## What to do with this

- Disable Photographer while animating, or its automatic camera update if it has such a
  setting. That alone brings this scene from about 22 fps to a steady 24 with room to spare.
- The other add-ons do not need attention for playback in this scene.
- This says nothing about other situations: add-ons can cost time while posing, in panels, on
  file load or during rendering. Those were not measured.
