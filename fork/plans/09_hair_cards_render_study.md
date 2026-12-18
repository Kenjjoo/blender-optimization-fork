# Hair cards in Cycles: why they render slowly, and a first change

Status on 2026-12-09: measured (work log entry 29), code read, one change (H1) built and
measured: identical image, about 3% faster on the test scene (see the end; work log entry 32).
H1 is commit `edc6ab1f207`, switch `cycles_shadow_skip_unused_nodes`, **not in a release yet**.
On 2026-12-10 a kernel compiled for this scene alone (a stock Cycles switch) rendered it 25%
faster; the gain is the curve traversal being compiled out (work log entries 33, 34). Next: the
fork compiling its own CUDA kernels, then H7 (a kernel variant without the curve traversal,
see the end) and H2.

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

## Why curve support costs a scene without curves (read from source, 2026-12-10)

Measured (work log entries 33, 34): a CUDA kernel compiled without curve hair samples the
hair card scene in 41 s instead of 53 s. The scene has no curves. What follows is source
reading; nothing in this section was measured.

**The curve code is not run.** `kernel/bvh/bvh.h` builds each traversal several times from one
template (`bvh_intersect`, `bvh_intersect_hair`, `_motion`, `_hair_motion`, and the same four
for `bvh_intersect_shadow_all`) and picks one per ray from `kernel_data.bvh.have_curves` and
`have_motion`. A scene without curves already runs the variant with axis-aligned node tests
only and no `curve_intersect`.

**But all variants are compiled into the same kernel function.** `ptxas` gives one register
count per kernel, the largest any path needs: `integrator_intersect_closest` 88 registers
without the curve variants, 133 with them, 153 with everything; `integrator_intersect_shadow`
93, 149, 153 (entry 34). Cycles asks CUDA for the block size per kernel
(`cuOccupancyMaxPotentialBlockSize`, `device/cuda/kernel.cpp`), and a multiprocessor has
65,536 registers, so about 740 threads fit at 88 registers and about 440 at 149. Fewer rays in
flight per multiprocessor for the two kernels this scene spends its time in. This is the
likely cause; it is not proven (code size and cache use change too).

**Leaving out all of `__HAIR__`, as the scene-specific compile does, is not safe to ship.**
Outside the traversal, `__HAIR__` also removes shading code that meshes use:
`kernel/svm/closure.h` builds the Hair BSDF (reflection and transmission) and the Principled
Hair BSDF only under `#ifdef __HAIR__`, although the code handles a mesh (`bsdf->T =
normalize(sd->dPdv)` when the primitive is not a curve). Cycles asks for the hair feature only
when the scene has curve geometry (`scene/scene.cpp`), so with
`CYCLES_CUDA_ADAPTIVE_COMPILE` a hair shader on a **mesh**, which is what hair cards often
use, gets no closure at all and renders black. Read from source, not tried. The test scene's
cards use Principled and Transparent BSDFs, which is why its picture stayed right.

**The small difference on skin** (entry 34) has no logic behind it that the source shows: for
a mesh-only scene every other `__HAIR__` block is a branch that is not taken or gives the same
value (`light/sample.h`, `geom/primitive.h`, `geom/shader_data.h`, `bvh/util.h`). The kernels
are compiled with `--use_fast_math`, so removing code can change the order of float
operations in the shading kernels, and subsurface scattering turns last-bit changes into
different random walks. That is a guess; it fits "skin only, same mean".

### H7: a kernel variant without the curve traversal

What to build, instead of the whole-feature removal:

- A second CUDA kernel that differs from the full one in one thing: `bvh.h` does not
  instantiate the `_hair` (and, in a third variant or the same one, `_motion`) traversals.
  Shading code, including the hair shaders, stays complete.
- The host loads it when the scene has no curve geometry (and no motion), which it already
  knows (`have_curves`, `have_motion`); otherwise the full kernel, as now.
- The traversal a curve-less scene runs is the same source as today, so the result should be
  as close to the full kernel as two builds of the same code are. Whether the picture is then
  inside the run-to-run spread (the whole-feature kernel was 2.5 times outside it) has to be
  measured. Behind a switch either way.
- Expected gain on the test scene: up to the 11 to 12 s measured for the whole features, if
  the register count is the cause. Not known until built.
- Needs the fork to compile and ship its own CUDA kernels (as H2 does): two variants times the
  GPU architectures the official build covers, and CUDA 12.9.1 beside 13.4.1 for a release.
  OptiX is not affected: its traversal is the hardware's.

Order of work: build the fork's own kernels and show the full one matches the official one in
time and picture; then H7; then H2 on top.

### H7 built and measured (2026-12-18, work log entry 36)

- **The fork's own kernels match official's.** The regular kernel compiled with official's flags
  (`fork/scripts/compile_cuda_kernel.bat sm_120 full`, CUDA 13.4.1) is the same as official's in
  every code section; the only differing ELF section is NVIDIA's tool note, which recorded an
  extra `-v` flag used to print register counts. On 2026-12-10 the regular kernel compiled
  locally also rendered in the same time as official's (entry 34).
- **The variant**, `__KERNEL_FORK_NO_CURVE_TRAVERSAL__` in `kernel/bvh/bvh.h`, leaves out only the
  `_hair` and `_hair_motion` variants of the closest-hit and transparent-shadow traversals; motion
  blur, the local and volume traversals and all shading stay. Registers: `intersect_closest`
  153 → 125, `intersect_shadow` 153 → 112 (the whole-feature scene kernel had 88 and 93).
- **Host:** switch `cycles_cuda_no_curve_kernel`. Loaded beside the official kernel when the build
  has `lib/kernel_fork_nocurves_sm_XY.cubin.zst`; launch parameters are written to both; the
  variant is launched while the uploaded scene data has `have_curves` false.
- **Result, hair card scene** (CUDA, 512 samples, runs alternated): sampling 46.3, 46.1, 46.1 s
  with the variant against 53.2, 53.4, 54.4 s with official's kernel: **−7.5 s (−14%)**, about two
  thirds of the 11.8 s the whole-feature kernel gained.
- **Image:** the variant against official differs by a mean of 0.6e-6 to 0.9e-6, the same as two
  runs of one kernel (0.5e-6 to 0.9e-6). The skin difference of the whole-feature kernel
  (1.9e-6 to 2.3e-6) does not appear, so it came from a feature H7 keeps; its cause no longer
  matters for H7 and was not looked into further.

### H2 is bigger than planned (read from source, 2026-12-18)

`INTEGRATOR_SHADOW_ISECT_SIZE_GPU` is also the size of the per-ray shadow hit arrays
(`kernel/integrator/shadow_state_template.h`), which the host allocates and whose pointers are
part of the launch parameters both kernels share. So Blender and every kernel, the regular one
included, must be built with the same number. H2 therefore means shipping the fork's own regular
kernels for every architecture as well, and a runtime on/off switch would need two complete sets
of kernels and two host layouts. **Parked by the developer on 2026-12-18.**
