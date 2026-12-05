# Measures the per-frame cost of evaluating many moving F-curves (survey 03, item P2).
#
#   blender -b --factory-startup --python fork/tests/bench_fcurve_eval.py -- <result.txt>
#
# A rig with 500 bones and 3,000 moving F-curves on pose-bone properties, no drivers, no mesh.
# Reported: median time of scene.frame_set() and a hash of all animated values.
import hashlib
import struct
import sys
import time

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
BONES = 500
FRAMES = 300

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
arm = bpy.data.armatures.new("Rig")
rig = bpy.data.objects.new("Rig", arm)
scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='EDIT')
for i in range(BONES):
    bone = arm.edit_bones.new("b%04d" % i)
    bone.head = (i * 0.01, 0.0, 0.0)
    bone.tail = (i * 0.01, 0.0, 1.0)
bpy.ops.object.mode_set(mode='OBJECT')

for i, pbone in enumerate(rig.pose.bones):
    pbone.rotation_mode = 'XYZ'
    for frame, scale in ((1, 0.0), (400, 1.0)):
        pbone.location = (scale * (i % 7), scale * 2.0, scale * 3.0)
        pbone.rotation_euler = (scale * 0.1, scale * 0.2, scale * (i % 5) * 0.1)
        pbone.keyframe_insert("location", frame=frame)
        pbone.keyframe_insert("rotation_euler", frame=frame)

depsgraph = bpy.context.evaluated_depsgraph_get()
for frame in range(1, 21):
    scene.frame_set(frame)
samples = []
digest = hashlib.sha256()
for frame in range(21, 21 + FRAMES):
    t0 = time.perf_counter()
    scene.frame_set(frame)
    samples.append(time.perf_counter() - t0)
    if frame % 50 == 0:
        rig_eval = rig.evaluated_get(depsgraph)
        for source in (rig_eval, rig):
            for pbone in source.pose.bones:
                digest.update(struct.pack("3f", *pbone.location))
                digest.update(struct.pack("3f", *pbone.rotation_euler))
                digest.update(struct.pack("16f", *[v for row in pbone.matrix for v in row]))
samples.sort()

curves = sum(len(bag.fcurves) for layer in rig.animation_data.action.layers
             for strip in layer.strips for bag in strip.channelbags)
with open(result_path, "w") as f:
    f.write("fcurves=%d median_ms_per_frame=%.3f values_sha256=%s\n" %
            (curves, samples[len(samples) // 2] * 1000.0, digest.hexdigest()[:16]))
