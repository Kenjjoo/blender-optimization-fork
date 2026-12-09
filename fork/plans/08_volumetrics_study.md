# Volumetrics study (Cycles and EEVEE)

Read from the source of the fork at official 5.3.1, on 2026-12-08. **Research only; nothing
started.** The only measured figures are the volume preparation times from 2026-12-07 (work
log entry 28): about 0.5 s per object with a simple shader, about 2.6 to 3.4 s with a heavy
foam shader, on the CPU.

## Cycles

### How a volume is rendered

Cycles has two methods, chosen per scene (Render > Volumes):

| | Null scattering (default) | Ray marching ("Biased") |
|---|---|---|
| Before rendering | Builds an **octree** per volume object that stores the lowest and highest density in each region | Nothing to build |
| While rendering | Uses the octree to skip empty space and take few shader evaluations where density is even | Steps through the volume at a fixed step size |
| Result | Unbiased | Depends on step size |

### The preparation cost (`scene/volume.cpp`, `bvh/octree.cpp`)

For every volume object whose density varies in space:

1. The mesh is converted to a mask of "inside" cells (OpenVDB), so cells outside are skipped.
2. The volume shader is evaluated on a fixed grid of 128 x 128 x 128 cells, 16 samples per
   cell: up to 33.5 million shader evaluations, on the render device, in parallel.
3. The octree is built from the grid, also in parallel.

Objects are processed one after another. The grid size is fixed, whatever the size of the
object or the fineness of the pattern, so the cost per object depends only on how expensive
the shader is.

### When it is paid again

| Change | What is rebuilt | Needed? |
|---|---|---|
| Any update of the object, **including only moving it** | That object's octree | Often not: Blender's own code notes "no need to update if the spatial variation is not in world space". A density that uses Object coordinates moves with the object. |
| The mesh deforms | That object's octree | Yes |
| The volume shader changes | The octree of every object using it | Yes |
| Two instances of one mesh with a spatially varying shader | One octree each | Blender's own code notes they could share when the variation is in object space |
| A new frame without Persistent Data | Everything | See the render study |

So an animated scene with several moving volume objects pays the full cost for each of them on
every frame, and the rendered viewport pays it on every edit.

### Candidates

| # | Candidate | Expected effect | Identical image? |
|---|---|---|---|
| V1 | **Do not rebuild when an object only moves** and its density does not depend on world position | Removes the per-frame cost for rigidly moving volumes; the rendered viewport stops stalling when such an object is moved | Yes, if "depends on world position" is detected correctly. That detection is the work: it needs to know which coordinates the shader reads. |
| V2 | **Share the octree between instances** in the same case | Fewer builds in scenes with many copies | Yes, same condition as V1 |
| V3 | **Prepare several objects at once** | Shorter wall time when there are many small volume objects and the device is the CPU; little on the GPU, where the evaluation already fills the device | Yes |
| V4 | **Smaller grid for small or simple objects** (a TODO in Blender's code) | Much less preparation per object | No: a different octree changes the noise pattern, though not the converged image. Could only be an opt-in setting, not a transparent change. |
| V5 | **Fewer than 16 samples per cell** | Up to 16 times less shader evaluation | No: risks missing thin features, which then render wrong. Not recommended. |
| V6 | **Show progress and allow cancel inside the step** | No speed-up, but the step is no longer a silent pause | Yes |

V1 is the one with a clear gain and no change in the image. V4 would be the largest saving
but breaks the fork's "identical result" rule unless it is offered as a setting.

### What is not a candidate

The sampling itself (`kernel/integrator/shade_volume.h`, 3,000 lines): changing how light is
gathered inside volumes changes the image, and the octree method is already the modern one.

### Settings that matter today, no fork needed

- **Volume bounces**: each bounce multiplies the cost inside dense volumes.
- **Homogeneous volumes** (density not connected to a texture) need no octree at all.
- **Persistent Data**: without it, every frame rebuilds every octree.
- **Biased (ray marching)** skips the preparation completely, at the price of a step size to
  tune; useful for the rendered viewport while working.

## EEVEE (Material Preview, Rendered viewport, EEVEE renders)

### How it works (`draw/engines/eevee/eevee_volume.cc`, `shaders/eevee_volume*.bsl.hh`)

EEVEE does not trace volumes. It fills a 3D grid aligned with the camera ("froxels") and
accumulates it:

- Grid size: screen size divided by the **tile size** in each direction, times **samples**
  in depth.
- Every volume object is drawn into that grid; overlapping volumes use up to **ray depth**
  layers.
- Lights are evaluated per grid cell, with optional **volumetric shadows** (a number of
  steps towards each light per cell).
- All of it runs on the GPU, every frame that is drawn.

### Where the cost is, and what follows

The cost is GPU shader work that scales with grid size x lights x shadow steps. There is no
CPU-side stage comparable to Cycles' octree, so the kind of change this fork makes (threading,
caching, skipping repeated work on the CPU) has little to attach to here. Changing the shaders
or the grid would change the picture.

What helps is settings, per scene: a larger tile size (16 px instead of 8), fewer samples,
volumetric shadows off or fewer steps, a custom start and end range that hugs the volumes,
and lower ray depth.

### Possible code-side items, both unverified

| # | Candidate | Note |
|---|---|---|
| V7 | **Volume objects from OpenVDB files** (smoke and fire caches): the grid is read from disk and turned into a dense 3D texture for the viewport on a frame change | If this is single-threaded or repeated without need, it would be CPU work of the fork's kind. Only relevant for VDB sequences, not for mesh volumes like the foam. Not read in detail. |
| V8 | **Skip volume passes when no volume is visible** | To be checked whether EEVEE already does this fully; a scene without volumes should pay nothing. |

## What to measure before deciding

1. A scene with a moving volume object and one with a deforming one, Cycles, Persistent Data
   on: octree time per frame from the Cycles log. This shows what V1 would save.
2. The same in the rendered viewport while moving the object.
3. EEVEE: frame time with volumes on and off at the scene's settings, to see how much of the
   viewport cost volumes are at all.

Which kind of volume matters most in practice decides the order: mesh volumes with procedural
shaders (the foam), smoke and fire caches, or world fog in EEVEE.
