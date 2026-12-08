# Hair cards in Cycles: why they render slowly, and a first change

Status on 2026-12-09: measured (work done by a second session, reviewed), code read, one change
written as a patch. **The patch has not been compiled or run.**

## What was measured

One hairstyle of 7 rendered card meshes (about 215,000 vertices), every material with a
texture-driven alpha and a Transparent BSDF. Final render, 1920 x 1080, 512 samples, GPU.

| Variant | Sampling, CUDA | Against baseline |
|---|---|---|
| Baseline | 55.4 s | – |
| Hair not rendered | 9.0 s | −84% |
| Hair opaque (alpha 1, no Transparent mix) | 10.4 s | −81% |
| Hair casts no shadows | 21.6 s | −61% |
| Transparent bounces 32 → 16 | 31.9 s | −42% (densest hair gets darker) |
| Baseline on OptiX | 20.3 s | −63% |
| Hair opaque on OptiX | 4.4 s | |

So the cost is transparency, most of it on shadow rays, and it grows with the number of card
layers a ray crosses. One view, one lighting setup, one GPU.

## What Cycles does for a shadow ray through cards

Read in `intern/cycles/kernel/integrator/intersect_shadow.h`, `shade_shadow.h`,
`kernel/bvh/intersect_filter.h` and `kernel/svm/`.

1. `integrator_intersect_shadow` walks the whole ray and visits **every** surface on it. An
   opaque surface ends the ray. Transparent surfaces are counted; more than the remaining
   transparent bounces ends the ray as blocked. Of the others, the GPU keeps the **4 closest**
   (`INTEGRATOR_SHADOW_ISECT_SIZE_GPU`; the CPU keeps 1024).
2. `integrator_shade_shadow` runs the surface shader for each of those 4 hits and multiplies
   the light by each surface's transparency.
3. If there were more than 4 hits, the ray start is moved behind the fourth hit and both steps
   run again. A ray through 30 card layers therefore takes 8 rounds, and each round visits all
   layers still ahead again.
4. In step 2 the **whole** surface shader runs: every texture lookup, the normal map, and the
   full Principled BSDF set-up. `surface_shader_eval` allows zero closures for shadow rays, so
   everything except one number is thrown away: `closure_transparent_extinction`, written by
   the Transparent BSDF and by Principled's alpha.

Particle hair and curves avoid all of this: their transparency is baked per curve key before
the render and multiplied in during step 1, with no shader run. Meshes have no such bake.

OptiX is 2.7 times faster on this scene because step 1 runs on the card's ray tracing
hardware. Steps 2 and 4 are the same code on both. From the two OptiX rows, shading and
everything else in the transparent part is at most about 16 s of CUDA's 45 s; the rest is
step 1 and 3 in CUDA's own traversal.

## The constraint: the GPU kernels are not ours

The build ships the Cycles GPU kernels of the official release (work log entry 25). Steps 1
to 3 are kernel code. Changing them means compiling the CUDA and OptiX kernels in the fork's
build, which needs the NVIDIA CUDA toolkit (a download of several GB, the user's decision)
and a much longer build. What can be changed without that is everything on the host side,
including the **program** the kernel's shader interpreter runs, because Cycles compiles each
material to that program on the CPU (`intern/cycles/scene/svm.cpp`).

## Candidates

| # | Change | Where | Identical image? | Needs own GPU kernels |
|---|---|---|---|---|
| H1 | **Shadow rays skip shader nodes that cannot change the transparency** | host: `scene/svm.cpp` | Yes, by construction (below) | No |
| H2 | Keep 6 hits per round instead of 4 on the GPU | kernel: one constant (`SHADOW_RESUME_BITS_GPU` allows up to 6) | Expected yes: same hits in the same order, a third fewer rounds; more memory per shadow path | Yes |
| H3 | Bake mesh transparency like curves do | kernel and host | No: a per-vertex bake cannot hold a texture's detail | Yes |
| H4 | Skip the look-only nodes also for camera and bounce rays where alpha is 0 | host | Only when nothing else in the material uses those values; the test materials add a Translucent BSDF that is not masked by alpha, so no gain there | No |

H1 is written. H2 is the next step if the user agrees to the CUDA toolkit. H3 and H4 are
not planned.

## H1: what the patch does

`CYCLES_SHADOW_SKIP.patch` in the session folder (not applied to the checkout). Switch name:
`cycles_shadow_skip_unused_nodes`.

For the closures whose effect on a shadow ray is known, the compiler puts the nodes that only
feed the *other* inputs behind a jump that shadow rays take:

```
is_shadow = Light Path: Is Shadow Ray
if is_shadow: goto zero
<nodes only needed for the look of the surface: colour, normal, roughness ...>
if not is_shadow: goto end
zero:
<write zeros to the outputs of those nodes that are still read later>
end:
```

Only node types the kernel already has are used, so the precompiled GPU kernels run it.

Known closures:

- **Principled BSDF with Transmission Weight unlinked and 0**: lets `1 − Alpha` through. Only
  Alpha (and the mix weight) is needed. With transmission, thin-wall glass can turn into a
  transparent closure depending on roughness and IOR, so such a node is left as in stock.
- **Diffuse and Translucent BSDF**: let nothing through. Only the mix weight is needed.
- Every other closure, the Transparent BSDF included: all inputs needed, exactly as in stock.

Why the transparency cannot change:

- Before anything is skipped, the compiler collects, over the whole material, every node that
  feeds an input which can change the transparency (mix factors, mix weights, Alpha,
  everything of unknown closures, nodes written to render passes). These are never put behind
  the jump, also when the same texture feeds a look-only input elsewhere.
- Ray tracing nodes (AO, Bevel, Raycast) and what they depend on are never skipped, because
  they advance a random number state that a later node could read.
- On a shadow ray the skipped outputs hold zero, a value any texture can produce, not stale
  memory. The closure node reads them and its result is discarded as before.
- Other rays run the same nodes as before, plus one Light Path node and two jumps.
- If the shader's stack has no free slot for the flag, the material is compiled as in stock.

## What is not known

- **Whether it compiles.** Written against the 5.3.1 source by reading; not built.
- **The gain.** It removes texture lookups and node work from step 2, not the traversal of
  steps 1 and 3. An upper bound from the OptiX rows is about 16 s of 55 s on CUDA; the real
  number may be well below that. On OptiX the share is larger.
- Whether image and time are as predicted. To check after a build: CPU render with the switch
  on and off must be identical value by value (the existing `test_gpu_render.py compare`), on
  a test material with alpha-mapped cards, a Principled with transmission, a texture shared
  between Base Color and Alpha, a Bevel node, and a normal map; then the hair scene on the
  GPU with the switch on and off (needs the user's go-ahead).
