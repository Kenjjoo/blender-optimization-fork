# Survey: does the 5.3 viewport use multiple CPU cores?

> **What became of this (2026-12-09): historical.** The profiling it asks for was done on the production scene (work log entries 7 and 13); that, not this survey, chose the changes. Current state: [../ROADMAP.md](../ROADMAP.md).

Status: **source reading only, nothing profiled.** Based on `blender-v5.3-release` at
`d76c863a8a2`. Paths are relative to `source/blender/`.

## Short answer

Yes. Stock 5.3 already uses multiple cores in every stage between "something changed" and
"pixels on screen". There is no single switch left to flip. What remains are specific steps
that are serial by design, and which of them matter can only be found by profiling real scenes.

## What already runs in parallel

| Stage | Where | How |
|---|---|---|
| Scene evaluation (dependency graph) | `depsgraph/intern/eval/deg_eval.cc` | Every operation (object transform, each bone, each object's geometry, ...) is a task in a thread pool. Independent ones run at the same time. |
| Animation curves | `animrig/intern/evaluation.cc:184` | `parallel_for` over F-curves. |
| Shape key mixing | `blenkernel/intern/key.cc:724` | `parallel_for` over vertices, per key. Muted and zero-value keys are skipped. Added upstream in Jan 2026 (`3cdbdd8be3d`), so it is not in 4.5. |
| Armature deform | `blenkernel/intern/armature_deform.cc:526` | `parallel_for` over vertices. |
| Mesh → GPU buffers | `draw/intern/draw_cache_extract_mesh.cc`, `draw/intern/mesh_extractors/` | Task graph, most extractors are parallel. |
| Subdivision surface | `blenkernel/intern/subdiv_modifier.cc` | On the GPU when "GPU Subdivision" is enabled and the modifier is last in the stack. |

## What is still serial

| Step | Why | Could the fork change it? |
|---|---|---|
| One object's modifier stack | Modifiers run one after another; each must finish before the next. | Not the order. Individual slow modifiers can be made faster. |
| A chain of dependent bones | A child bone needs its parent's result. IK chains are solved serially. | Only by making each step cheaper. |
| Python: drivers with expressions, frame-change and depsgraph handlers, add-on callbacks | Python runs one thread at a time (GIL). | No, not without breaking add-ons. |
| Metaballs, modifiers that need sub-frame evaluation | Forced into a single-threaded pass (`deg_eval.cc:254`). | Rarely relevant. |
| Drawing commands to the GPU | One thread owns the GPU context. | No, and the GPU is rarely the limit here. |
| Autosave data-block walk | See `01_async_autosave.md`. | See that plan. |

A heavy character is usually **one object with a long modifier stack**. For that object the
graph-level parallelism gives nothing, and speed depends on how well each modifier uses the
cores internally. That is the most likely place for remaining single-core time.

## Effect on the candidate list

- "Faster shape-key mixing: multithreaded, skip zero-weight keys" is **already done upstream in
  5.3**. Remaining idea there: each active key still walks every vertex, even if it moves only
  a few. Storing which vertices a key actually changes would skip the rest. Needs measuring.
- The earlier evidence (1.3 to 1.4 s re-evaluations) was recorded on 4.5.1. It has to be
  re-measured on stock 5.3 before choosing anything, since 5.3 may already be much faster.

## Next step

Profile the heavy scenes on the stock 5.3 build:

- `--debug-depsgraph-time` prints per-operation evaluation times.
- `--debug-depsgraph-no-threads` shows how much the existing threading already gains.
- A sampling profiler on the build shows which functions sit on one core.

The step with the largest single-core time in those results becomes the first patch.

## Add-on compatibility

Any fix here must leave results bit-for-bit what stock produces wherever add-ons, export,
render or physics can read them (evaluated meshes, bone matrices, shape key values), and must
not change evaluation order as seen by Python handlers. Making an existing loop parallel
qualifies only if the result is identical, not merely close.
