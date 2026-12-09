# General survey: lag outside evaluation, playback and rendering

> **What became of this (2026-12-09): nothing started.** No item here has been measured or implemented. The items are on [../ROADMAP.md](../ROADMAP.md) under "Interaction outside playback".

Status: **source reading only. Nothing is measured, nothing is implemented.**
Based on `blender-v5.3-release` at `d76c863a8a2`. Covers undo, UI redraw, edit mode, library
overrides, file open/save and textures on heavy character scenes. Paths are relative to
`source/blender/`. "Identical" means bit-for-bit the same results as stock, with the Python API
and `.blend` format untouched. No web research was done for this document.

## Findings, ranked

| # | Finding | Evidence | Fix sketch | Size | Identical? |
|---|---|---|---|---|---|
| G1 | **Every undo step compares all shape-key data byte by byte.** Each undo push re-writes every local data-block into memory and compares it with the previous step. Mesh attributes are shared and cost nothing; shape keys are written raw, so hundreds of MB are read and compared after every slider release, bone click and operator. | `blenloader/intern/writefile.cc:1839-1856, 2387-2419`; `blenloader/intern/undofile.cc:135-171`; `blenkernel/intern/key.cc:126-139` | Give shape-key arrays the same implicit sharing mesh attributes have. Also fixes B13. | M | Yes. Needs a runtime pointer on the Key data-block. |
| G2 | **Undo/redo copies the whole undo memory-file**, and a changed data-block is re-read in full. Changing one shape-key value re-reads every key array. | `blenloader/intern/undofile.cc:196-198, 279-281`; `blenloader/intern/readfile.cc:653-707, 3596-3604` | Add seek support to the undo reader so unchanged data is never copied. | M | Yes. |
| G3 | **Dragging a custom-property slider redraws every region of every window on each mouse move.** All custom properties and add-on properties send a whole-window redraw. The outliner rebuilds its tree, and every Python panel in the Properties editor and sidebar is polled and drawn again. Shape-key sliders trigger a full outliner rebuild too. | `makesrna/intern/rna_access.cc:2602-2629`; `editors/screen/area.cc:114-116`; `makesrna/intern/rna_key.cc:733-737`; `editors/space_outliner/space_outliner.cc:211-213` | Narrower notifier, or let the outliner and panels redraw without rebuilding. | S–M | Results yes. Add-on `draw()` in unrelated editors would run less often. |
| G4 | **Hovering over a button re-runs every panel's Python `poll()` and `draw()`** in that region, including panels on other sidebar tabs. Only the outliner honours the "redraw without rebuild" request. | `editors/interface/interface_handlers.cc:9690, 9904`; `windowmanager/intern/wm_draw.cc:996-1008`; `editors/screen/area.cc:3358, 3436-3438, 3537-3541` | Skip the layout step on no-rebuild redraws. | M | Results yes. Add-on `draw()`/`poll()` run less often. |
| G5 | **Each button looks up its animation and driver state with linear searches on every redraw.** Cost is buttons × (F-curves + drivers) on a rig with thousands of drivers. Properties inside add-on property groups are worse: their path is found by searching the whole custom-property tree, and collections are walked from the start for each item. | `editors/interface/interface.cc:2212-2215`; `blenkernel/intern/fcurve.cc:290-309, 356-365, 440`; `animrig/intern/fcurve.cc:38-49`; `makesrna/intern/rna_path.cc:889-982, 1108-1110`; `makesrna/intern/rna_access.cc:5333-5348` | Runtime hash from (path, index) to F-curve or driver; direct index lookup for property collections. | S–M | Yes. |
| G6 | **With library overrides, every undo push compares each touched data-block against its linked original.** A selection-only change counts as touched, so each bone click compares the whole overridden rig. | `blenkernel/intern/undo_system.cc:551`; `blenkernel/intern/lib_override.cc:5120-5178`; `depsgraph/intern/depsgraph_tag.cc:671-672`; `editors/armature/pose_select.cc:289` | Skip selection-only tags, after checking selection is not overridable. | M | Needs an override-semantics check. |
| G7 | **On Save, every library override is compared twice**: once in parallel, then again serially. Autosave only does the serial pass. | `windowmanager/intern/wm_files.cc:2241`; `blenloader/intern/writefile.cc:1842-1851` | Skip the second pass when the first just ran; use the parallel one for autosave. | S | Yes. |
| G8 | **Each edit-mode undo step copies all shape keys and then overwrites them**, single-threaded. Happens on every edit-mode operation, including selection clicks. | `editors/mesh/editmesh_undo.cc:952-955`; `bmesh/intern/bmesh_mesh_convert.cc:1005-1045` | Allocate without copying; process keys in parallel. | S–M | Yes. |
| G9 | **Entering and leaving edit mode handles shape keys serially**, vertex by vertex. | `bmesh/intern/bmesh_mesh_convert.cc:548-578, 991-1090` | Parallel pass per key. | S | Yes. |
| G10 | **The outliner rebuilds its whole tree, including collapsed branches**, on each full redraw: every pose bone, constraint, driver target and vertex group. Bone selection forces it. | `editors/space_outliner/outliner_tree.cc:1243-1281`; `editors/space_outliner/tree/tree_element.cc:80-89`; `editors/space_outliner/space_outliner.cc:199-206` | Short term: treat bone selection as redraw-without-rebuild. Long term: build only expanded branches. | S / L | Yes. |
| G11 | **Textures are converted and uploaded to the GPU one at a time on the main thread.** File decoding is already parallel. | `draw/intern/draw_manager.cc:131-155`; `imbuf/intern/util_gpu.cc:225-290` | Parallelise the conversion loop, or move it into the parallel load phase. | S / M | Yes. |
| G12 | **On file open, overrides are applied one data-block at a time, then fully compared again.** | `blenkernel/intern/lib_override.cc:5612-5628`; `blenkernel/intern/blendfile.cc:1267-1286` | Parallel apply. Skipping the second pass is not identical. | M–L | Partly. |

Related: see `01_async_autosave.md` for the save path and B8, B13, B16 in
`02_optimization_candidates.md`.

## Settings, no fork needed

- **Preferences → System → Texture time-out.** Textures unused for 120 s (default) are freed,
  so returning to them causes a reload hitch (`blenkernel/intern/image.cc:719-792`). Raising
  it avoids that, at the cost of VRAM.
- **Close or shrink the outliner and large add-on sidebars while posing.** They are what G3,
  G4 and G10 rebuild.
- **Undo steps and memory limit** in Preferences only bound memory. They do not make each undo
  push cheaper.

## Looked at and already fine

Viewport click selection (one pass with a cached ID buffer); shader compilation (subprocesses
with a disk cache on OpenGL, pipeline cache on Vulkan); image file decoding (parallel); list
widgets (only visible rows drawn); notifier de-duplication; slider undo pushes happen once on
release, not per drag step; toggling a modifier's viewport visibility does not rebuild
relations.

Not inspected in depth: sculpt and weight-paint entry, snapping during transform, start-up.

## How to confirm on the stock build

| Test | What it tells |
|---|---|
| Start with `--debug-undo` (or the `undo` log category) and click bones / release sliders | Prints the time of each memory-file undo step → G1. |
| Preferences → System → Global Undo off, repeat the same clicks | If the pause after each click disappears, undo is the cause (G1, G6). |
| Drag an add-on slider with the outliner and sidebar open, then with both closed | G3, G4, G10. |
| Same file with `--factory-startup` | How much add-on panels and handlers contribute. |
| Tab in and out of edit mode on the character, with and without its shape keys (on a copy) | G8, G9. |

## Suggested order

1. Small and identical: **G7, G9, G8, G5, G11**.
2. **G1 + G2 together with B13**: shape-key sharing plus undo reader seek. Likely the biggest
   win for the pause after each click on morph-heavy characters.
3. **G3, G4, G10** change how often add-on `draw()` runs, so they need an add-on
   compatibility pass first.
4. **G6, G12** need a check of override behaviour first.
