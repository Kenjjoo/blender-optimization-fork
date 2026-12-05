# Benchmark and identity check for the fork option `driver_unshare_only_shared`.
#
# Runs without a window:
#   blender -b --factory-startup --python fork/tests/bench_driver_unshare.py -- <result.txt>
#
# Builds a rig with many pose-bone drivers (known to be safe for concurrent writes) plus ONE
# driver on an object-level property (which may write to shared data). That one driver makes
# stock Blender run the "un-share" step over every driver of the object on each update.
import hashlib
import struct
import sys
import time

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
BONES = 500
FRAMES = 300


def build_rig(with_shared_driver):
    arm = bpy.data.armatures.new("Rig")
    ob = bpy.data.objects.new("Rig", arm)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob["ctrl"] = 0.25
    bpy.ops.object.mode_set(mode='EDIT')
    for i in range(BONES):
        bone = arm.edit_bones.new("b%04d" % i)
        bone.head = (i * 0.1, 0.0, 0.0)
        bone.tail = (i * 0.1, 0.0, 1.0)
    bpy.ops.object.mode_set(mode='OBJECT')

    for pbone in ob.pose.bones:
        pbone.rotation_mode = 'XYZ'
        for prop in ("location", "rotation_euler"):
            for index in range(3):
                fcu = pbone.driver_add(prop, index)
                drv = fcu.driver
                drv.type = 'SCRIPTED'
                var = drv.variables.new()
                var.name = "var"
                var.type = 'SINGLE_PROP'
                var.targets[0].id = ob
                var.targets[0].data_path = '["ctrl"]'
                # Simple expression: evaluated without Python, depends on time.
                drv.expression = "var * %d + frame * 0.001" % (index + 1)

    if with_shared_driver:
        fcu = ob.driver_add("location", 2)
        fcu.driver.type = 'SCRIPTED'
        fcu.driver.expression = "frame * 0.01"
    return ob


def measure(ob):
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for frame in range(1, 21):  # Warm up.
        scene.frame_set(frame)
    samples = []
    digest = hashlib.sha256()
    for frame in range(21, 21 + FRAMES):
        t0 = time.perf_counter()
        scene.frame_set(frame)
        samples.append(time.perf_counter() - t0)
        if frame % 50 == 0:
            ob_eval = ob.evaluated_get(depsgraph)
            for source in (ob_eval, ob):  # Evaluated and original values.
                digest.update(struct.pack("3f", *source.location))
                for pbone in source.pose.bones:
                    digest.update(struct.pack("3f", *pbone.location))
                    digest.update(struct.pack("3f", *pbone.rotation_euler))
                    digest.update(struct.pack("16f", *[v for row in pbone.matrix for v in row]))
    samples.sort()
    return samples[len(samples) // 2] * 1000.0, digest.hexdigest()


lines = []
for with_shared in (True, False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ob = build_rig(with_shared)
    drivers = len(ob.animation_data.drivers)
    median_ms, digest = measure(ob)
    label = "with_shared_driver" if with_shared else "without_shared_driver"
    lines.append("%s drivers=%d median_ms_per_frame=%.3f values_sha256=%s" %
                 (label, drivers, median_ms, digest[:16]))

with open(result_path, "w") as f:
    f.write("\n".join(lines) + "\n")
