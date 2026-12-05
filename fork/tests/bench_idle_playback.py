# Measures the per-frame cost of playback when nothing actually changes (survey 03, item P1).
#
#   blender -b --factory-startup --python fork/tests/bench_idle_playback.py -- <result.txt>
#
# A rig with drivers that do NOT depend on time, a skinned dense mesh, and three cases:
#   no_action      no animation at all
#   flat_action    one bone has two identical keyframes (nothing moves)
#   moving_action  one bone really moves (reference: the cost of a real change)
import sys
import time

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
BONES = 300
FRAMES = 200


def build(case):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    arm = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig["ctrl"] = 0.25
    bpy.ops.object.mode_set(mode='EDIT')
    for i in range(BONES):
        bone = arm.edit_bones.new("b%04d" % i)
        bone.head = (i * 0.01, 0.0, 0.0)
        bone.tail = (i * 0.01, 0.0, 1.0)
    bpy.ops.object.mode_set(mode='OBJECT')

    # Drivers that do not depend on time: 6 per bone, except the first bone (animated below).
    for pbone in rig.pose.bones[1:]:
        pbone.rotation_mode = 'XYZ'
        for prop in ("location", "rotation_euler"):
            for index in range(3):
                drv = pbone.driver_add(prop, index).driver
                drv.type = 'SCRIPTED'
                var = drv.variables.new()
                var.name = "var"
                var.type = 'SINGLE_PROP'
                var.targets[0].id = rig
                var.targets[0].data_path = '["ctrl"]'
                drv.expression = "var * 0.001"

    # Dense skinned mesh (about 150k vertices), deformed by the first two bones.
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=386, y_subdivisions=386, size=4.0)
    mesh_ob = bpy.context.active_object
    for name in ("b0000", "b0001"):
        group = mesh_ob.vertex_groups.new(name=name)
        group.add(range(len(mesh_ob.data.vertices)), 0.5, 'REPLACE')
    mod = mesh_ob.modifiers.new("Armature", 'ARMATURE')
    mod.object = rig

    if case != "no_action":
        pbone = rig.pose.bones["b0000"]
        end_value = 0.0 if case == "flat_action" else 1.0
        pbone.location = (0.0, 0.0, 0.0)
        pbone.keyframe_insert("location", index=0, frame=1)
        pbone.location = (end_value, 0.0, 0.0)
        pbone.keyframe_insert("location", index=0, frame=1000)
    return len(rig.animation_data.drivers), len(mesh_ob.data.vertices)


lines = []
for case in ("no_action", "flat_action", "moving_action"):
    drivers, verts = build(case)
    scene = bpy.context.scene
    bpy.context.evaluated_depsgraph_get()
    for frame in range(1, 21):
        scene.frame_set(frame)
    samples = []
    for frame in range(21, 21 + FRAMES):
        t0 = time.perf_counter()
        scene.frame_set(frame)
        samples.append(time.perf_counter() - t0)
    samples.sort()
    lines.append("%s drivers=%d mesh_verts=%d median_ms_per_frame=%.3f" %
                 (case, drivers, verts, samples[len(samples) // 2] * 1000.0))

with open(result_path, "w") as f:
    f.write("\n".join(lines) + "\n")
