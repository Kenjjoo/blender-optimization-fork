# Hair cards in Cycles: why they render slowly, and a first change

Status on 2026-12-09: measured (work log entry 29), code read, one change (H1) built and
measured: identical image, about 3% faster on the test scene (see the end; work log entry 32).
H1 is commit `edc6ab1f207`, switch `cycles_shadow_skip_unused_nodes`, **not in a release yet**.
On 2026-12-10 a kernel compiled for this scene alone (a stock Cycles switch) rendered it 25%
faster; path-state count and spatial splits changed nothing (work log entry 33). Next: the
fork compiling its own CUDA kernels, for that and for H2.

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
build, which needs NVIDIA's CUDA compiler and a much longer build. (The compiler is now on the
build machine: CUDA 13.4.1, the version official Blender 5.3 is built with. A release would also need CUDA 12.9.1 and every card
architecture; not tried.) What can be changed without that is everything on the host side,
including the **program** the kernel's shader interpreter runs, because Cycles compiles each
material to that program on the CPU (`intern/cycles/scene/svm.cpp`).

## Candidates

| # | Change | Where | Identical image? | Needs own GPU kernels |
|---|---|---|---|---|
| H1 | **Shadow rays skip shader nodes that cannot change the transparency** | host: `scene/svm.cpp` | Yes, by construction (below) | No |
| H2 | Keep 6 hits per round instead of 4 on the GPU | kernel: one constant (`SHADOW_RESUME_BITS_GPU` allows up to 6) | Expected yes: same hits in the same order, a third fewer rounds; more memory per shadow path | Yes |
| H3 | Bake mesh transparency like curves do | kernel and host | No: a per-vertex bake cannot hold a texture's detail | Yes |
| H4 | Skip the look-only nodes also for camera and bounce rays where alpha is 0 | host | Only when nothing else in the material uses those values; the test materials add a Translucent BSDF that is not masked by alpha, so no gain there | No |

H1 is done (below). H2 is the next step; the CUDA 13.4.1 compiler it needs is now on the
build machine, and a kernel build has not been tried yet. H3 and H4 are not planned.

## H1: what the patch does

Commit `edc6ab1f207` on `perf` (written first as a separate patch, then applied, built and
tested). Switch name: `cycles_shadow_skip_unused_nodes`.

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

## H1 built and measured (2026-12-09)

Built with Clang; it compiled as written. Two things were added after the first test: a log
line (`--log cycles --log-level info` prints "Fork: shadow rays skip N node(s) of <node> in
shader <name>"), and materials in which no node can be transparent are left exactly as in
stock, because a shadow ray never runs their shader.

**Image, CPU** (`fork/tests/test_shadow_skip.py`, eight stacks of layered cards, one material
per case; 480 x 320):

| Comparison | Values that differ (of 614,400) |
|---|---|
| Switch on against off, 64 samples | 0 |
| Switch on against off, 256 samples | 0 |
| Switch on against the Clang build of unmodified 5.3.1, 64 samples | 0 |
| `test_gpu_render.py` scene, switch on against off | 0 |

The log shows the change active in six of the test's materials (1 to 5 nodes each) and absent
with the switch off; the transmission and thin-wall materials and the opaque ones are not
touched, as intended. `run_checks.sh` (all comparison checks): OK.

The first version of the test scene proved nothing: its textures were set in memory only and
rendered black, so every card was invisible. It was fixed (textures saved and loaded) and the
picture looked at before the results above were taken.

**Time, GPU** (the hair scene of the measurement above, CUDA, 512 samples, same camera and
lighting; sampling time in seconds, runs alternated):

| Run | Switch on | Switch off |
|---|---|---|
| 1 | (223.2, discarded: slow from the first sample on, cause not found) | 53.4 |
| 2 | 52.5 | 55.8 |
| 3 | 54.2 | 55.4 |
| 4 | 53.1 | |
| **Mean** | **53.2** | **54.9** |

**About 3% (1.7 s), and the ranges almost touch** (slowest "on" 54.2, fastest "off" 53.4). The
change is active in all four hair materials (4 to 5 nodes of the Principled BSDF each). The
rendered pictures differ between on and off exactly as two runs of the same setting differ on
the GPU (about 1% of the 8-bit values, by at most 0.006). The scene file is unchanged.

**Reading.** Shading the cards is not where the time goes; walking the ray through the card
layers again and again is (steps 1 and 3 above). H1 is correct and harmless but nearly
worthless on this scene with CUDA. The lever is in the kernel: H2, or a different way of
walking shadow rays through many transparent layers.

Not measured: OptiX (where shading is a larger share), other scenes, the rendered viewport.
