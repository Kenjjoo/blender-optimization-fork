# Check for the fork change "cycles_cuda_no_curve_kernel": CUDA renders of scenes without curves
# use a kernel compiled without the curve traversal (lib/kernel_fork_nocurves_sm_XY.cubin.zst),
# scenes with curves the official kernel.
#
#   blender -b --factory-startup --python fork/tests/test_no_curve_kernel.py -- <work folder>
#
# Renders a small generated scene (cubes, a sphere with a subsurface material, a floor) on CUDA
# four times in separate Blender processes, with Cycles logging on:
#   mesh, change on      expected: the variant is launched ("without curve traversal")
#   mesh, change off     expected: no variant
#   hair, change on      the same scene plus particle hair: expected "with curve traversal"
#   hair, change off     expected: no variant
# and compares each pair of images (`test_gpu_render.py compare` style: a GPU render differs
# from itself in the last digits between runs, so the numbers to look at are the mean
# difference and the largest one, against two runs of the same kernel).
#
# Needs an NVIDIA card and a build that has the variant for it. Uses the GPU for about a minute.
import json
import os
import subprocess
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]


def build_scene(with_hair):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'GPU'
    scene.cycles.samples = 64
    scene.cycles.use_denoising = False
    scene.cycles.seed = 1
    scene.render.resolution_x = 480
    scene.render.resolution_y = 320
    scene.render.image_settings.file_format = 'OPEN_EXR'
    scene.render.image_settings.color_depth = '32'

    bpy.ops.mesh.primitive_plane_add(size=20)
    for i, x in enumerate((-2.0, 0.0, 2.0)):
        bpy.ops.mesh.primitive_cube_add(size=1.2, location=(x, 0.0, 0.6 + 0.4 * i))
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.8, location=(0.0, -2.0, 0.8))
    sphere = bpy.context.object
    material = bpy.data.materials.new("skin")
    material.use_nodes = True
    principled = material.node_tree.nodes["Principled BSDF"]
    principled.inputs["Subsurface Weight"].default_value = 1.0
    sphere.data.materials.append(material)

    if with_hair:
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.7, location=(2.0, -2.0, 0.8))
        emitter = bpy.context.object
        modifier = emitter.modifiers.new("hair", 'PARTICLE_SYSTEM')
        settings = modifier.particle_system.settings
        settings.type = 'HAIR'
        settings.count = 2000
        settings.hair_length = 0.4

    bpy.ops.object.light_add(type='SUN', rotation=(0.6, 0.2, 0.8))
    bpy.context.object.data.energy = 3.0
    bpy.ops.object.camera_add(location=(0.0, -9.0, 4.0), rotation=(1.2, 0.0, 0.0))
    scene.camera = bpy.context.object

    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = 'CUDA'
    prefs.refresh_devices()
    for device in prefs.devices:
        device.use = device.type == 'CUDA'


if args[0] == "child":
    # child <with_hair 0|1> <output.exr>
    build_scene(args[1] == "1")
    bpy.context.scene.render.filepath = args[2]
    bpy.ops.render.render(write_still=True)
    sys.exit(0)

work = args[0]
os.makedirs(work, exist_ok=True)
results = {}
for name, hair, disable in (("mesh_on", "0", ""), ("mesh_off", "0", "cycles_cuda_no_curve_kernel"),
                            ("mesh_on_2", "0", ""),
                            ("hair_on", "1", ""), ("hair_off", "1", "cycles_cuda_no_curve_kernel"),
                            ("hair_off_2", "1", "cycles_cuda_no_curve_kernel")):
    env = dict(os.environ, BLENDER_FORK_DISABLE=disable)
    exr = os.path.join(work, name + ".exr")
    log = os.path.join(work, name + ".log")
    subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--log", "cycles",
                    "--log-level", "info", "--log-file", log, "--python", __file__, "--",
                    "child", hair, exr], env=env, capture_output=True)
    text = open(log, encoding="utf8", errors="replace").read() if os.path.exists(log) else ""
    results[name] = {
        "variant_loaded": "Fork: loaded CUDA kernel without curve traversal" in text,
        "without": "launching the CUDA kernel without curve traversal" in text,
        "cuda": "(CUDA)" in text,
        "image": os.path.exists(exr),
    }


def compare(a, b):
    ia = bpy.data.images.load(os.path.join(work, a + ".exr"))
    ib = bpy.data.images.load(os.path.join(work, b + ".exr"))
    pa = list(ia.pixels)
    pb = list(ib.pixels)
    diffs = [abs(x - y) for x, y in zip(pa, pb)]
    return {"mean_value": sum(pa) / len(pa), "mean_difference": sum(diffs) / len(diffs),
            "largest_difference": max(diffs), "differing": sum(1 for d in diffs if d)}


for name, r in results.items():
    print("%-10s %s" % (name, json.dumps(r)))
comparisons = {}
if all(r["image"] for r in results.values()):
    # The hair scene differs much more between two runs of the same build than the mesh scene
    # (measured 2026-12-18: mean 0.008 with the change off twice), so compare hair_on against
    # that pair, not against zero.
    for a, b in (("mesh_on", "mesh_off"), ("mesh_on", "mesh_on_2"), ("hair_on", "hair_off"),
                 ("hair_off", "hair_off_2")):
        comparisons[a + " vs " + b] = compare(a, b)
        print("%-22s %s" % (a + " vs " + b, json.dumps(comparisons[a + " vs " + b])))

errors = []
if not all(r["cuda"] and r["image"] for r in results.values()):
    errors.append("a render did not run on CUDA or wrote no image")
if not results["mesh_on"]["variant_loaded"]:
    errors.append("the variant was not loaded (no file for this card?)")
if not (results["mesh_on"]["without"] and results["mesh_on_2"]["without"]):
    errors.append("the mesh scene did not launch the variant")
if any(results[n]["variant_loaded"] for n in ("mesh_off", "hair_off", "hair_off_2")):
    errors.append("the variant was loaded with the change off")
if results["hair_on"]["without"]:
    errors.append("the scene with hair launched the variant")
print("FAIL: " + "; ".join(errors) if errors else
      "OK: variant used only without curves (compare the image numbers with the run-to-run pair)")
sys.exit(1 if errors else 0)
