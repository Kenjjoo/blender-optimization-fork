# Checks for two problems an independent code review found in the fork option
# `orco_subsurf_cache` (work log entry 23). Both must give the same dump for stock and fork.
#
# Case "cloth" (background):
#   blender -b --factory-startup --python fork/tests/test_orco_review_cases.py -- cloth <result.txt>
#   Subdivision, a second Subdivision, then Cloth with a rest shape key, then hair. The cloth
#   rest-shape layer is filled while the second Subdivision is prepared; with the kept
#   coordinates in use it must be filled from them, as stock fills it from the undeformed copy.
#   Dumped: the cloth vertices after each frame.
#
# Case "lastmod" (needs a window: run_on_hidden_desktop.ps1):
#   blender --factory-startup --python fork/tests/test_orco_review_cases.py -- lastmod <result.txt> <scenes_dir>
#   A Subdivision modifier that is the last enabled modifier returns its mesh unsubdivided.
#   In Material Preview the viewport asks for undeformed coordinates, so the fork keeps the
#   unsubdivided ones. Then a hair system behind the Subdivision is switched on: Subdivision is
#   no longer last, and the kept coordinates must not be used. Dumped: the hair strands, whose
#   child positions depend on the undeformed coordinates. Afterwards the hair is switched off
#   and on again, and the Subdivision level is changed.
#
# compare with: blender -b --factory-startup --python fork/tests/compare_float_dumps.py -- <a.bin> <b.bin>
import os
import struct
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
case = args[0]
result_path = args[1]
dump = open(os.path.splitext(result_path)[0] + ".bin", "wb")
out = []


def write_record(label, values):
    name = label.encode()
    dump.write(struct.pack("ii", len(name), len(values)) + name)
    dump.write(struct.pack("%df" % len(values), *values))
    out.append("%s values=%d" % (label, len(values)))


def finish():
    dump.close()
    with open(result_path, "w") as f:
        f.write("\n".join(out) + "\n")


def add_rig(scene):
    arm = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    for i in range(2):
        bone = arm.edit_bones.new("b%d" % i)
        bone.head = (0.0, 0.0, i - 1.0)
        bone.tail = (0.0, 0.0, i)
    bpy.ops.object.mode_set(mode='OBJECT')
    for i, pbone in enumerate(rig.pose.bones):
        pbone.rotation_mode = 'XYZ'
        pbone.rotation_euler = (0.0, 0.0, 0.0)
        pbone.keyframe_insert("rotation_euler", frame=1)
        pbone.rotation_euler = (0.5 * (i + 1), 0.2, -0.3)
        pbone.keyframe_insert("rotation_euler", frame=60)
    return rig


def add_weights(ob):
    group_a = ob.vertex_groups.new(name="b0")
    group_b = ob.vertex_groups.new(name="b1")
    for i, v in enumerate(ob.data.vertices):
        w = min(1.0, max(0.0, v.co.z * 0.5 + 0.5))
        group_a.add([i], 1.0 - w, 'REPLACE')
        group_b.add([i], w, 'REPLACE')


def run_cloth():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=6, y_subdivisions=6, size=2.0)
    ob = bpy.context.active_object
    ob.shape_key_add(name="Basis")
    rest = ob.shape_key_add(name="Rest")
    for i, point in enumerate(rest.data):
        point.co.x *= 1.15
        point.co.z += 0.05 * (i % 3)
    pin = ob.vertex_groups.new(name="pin")
    pin.add([0, 1, 2, 3, 4, 5, 6], 1.0, 'REPLACE')
    ob.modifiers.new("Subdivision", 'SUBSURF').levels = 1
    ob.modifiers.new("Subdivision 2", 'SUBSURF').levels = 1
    cloth = ob.modifiers.new("Cloth", 'CLOTH')
    cloth.settings.rest_shape_key = rest
    cloth.settings.vertex_group_mass = "pin"
    psys = ob.modifiers.new("Hair", 'PARTICLE_SYSTEM').particle_system
    psys.settings.type = 'HAIR'
    psys.settings.count = 50
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for frame in range(1, 13):
        scene.frame_set(frame)
        mesh = ob.evaluated_get(depsgraph).data
        values = [0.0] * (len(mesh.vertices) * 3)
        mesh.vertices.foreach_get("co", values)
        write_record("cloth f=%d verts=%d" % (frame, len(mesh.vertices)), values)
    finish()


def run_lastmod():
    scenes_dir = args[2]
    os.makedirs(scenes_dir, exist_ok=True)
    scene_file = os.path.join(scenes_dir, "orco-last-modifier-test.blend")
    if not os.path.exists(scene_file):
        scene = bpy.context.scene
        for ob in list(scene.objects):
            bpy.data.objects.remove(ob)
        rig = add_rig(scene)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=12, radius=1.0)
        ob = bpy.context.active_object
        ob.name = "Emitter"
        add_weights(ob)
        ob.modifiers.new("Armature", 'ARMATURE').object = rig
        ob.modifiers.new("Subdivision", 'SUBSURF').levels = 1
        psys = ob.modifiers.new("Hair", 'PARTICLE_SYSTEM').particle_system
        psys.seed = 31
        settings = psys.settings
        settings.type = 'HAIR'
        settings.count = 300
        settings.hair_length = 0.4
        settings.hair_step = 4
        settings.display_step = 3
        settings.child_type = 'INTERPOLATED'
        settings.child_percent = 4
        scene.frame_set(1)
        ob.modifiers["Hair"].show_viewport = False
        bpy.ops.wm.save_as_mainfile(filepath=scene_file, check_existing=False)
    bpy.ops.wm.open_mainfile(filepath=scene_file)

    frame = [1]
    steps = []

    def set_material_preview():
        for area in bpy.context.window_manager.windows[0].screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces[0].shading.type = 'MATERIAL'

    def advance():
        frame[0] += 3
        bpy.context.scene.frame_set(frame[0])

    def record(label):
        def run():
            scene = bpy.context.scene
            ob = scene.objects["Emitter"]
            depsgraph = bpy.context.evaluated_depsgraph_get()
            ob_eval = ob.evaluated_get(depsgraph)
            values = []
            for psys in ob_eval.particle_systems:
                steps_per_strand = 2 ** psys.settings.display_step
                total = len(psys.particles) + len(psys.child_particles)
                for index in range(0, total, max(1, total // 300)):
                    for step in range(steps_per_strand + 1):
                        values.extend(psys.co_hair(ob_eval, particle_no=index, step=step))
            write_record("%s f=%d" % (label, frame[0]), values)
        return run

    def hair(on):
        def run():
            bpy.context.scene.objects["Emitter"].modifiers["Hair"].show_viewport = on
        return run

    def level(value):
        def run():
            bpy.context.scene.objects["Emitter"].modifiers["Subdivision"].levels = value
        return run

    steps.append(set_material_preview)
    for _ in range(4):
        steps.append(advance)
    steps.append(hair(True))
    for _ in range(3):
        steps += [advance, record("hair switched on")]
    steps.append(hair(False))
    for _ in range(3):
        steps.append(advance)
    steps.append(hair(True))
    for _ in range(3):
        steps += [advance, record("hair off and on again")]
    steps.append(level(2))
    for _ in range(3):
        steps += [advance, record("subdivision level 2")]
    steps.append(hair(False))
    steps.append(level(1))
    for _ in range(3):
        steps.append(advance)
    steps.append(hair(True))
    for _ in range(3):
        steps += [advance, record("level 1, hair on again")]

    def tick():
        if not steps:
            finish()
            bpy.ops.wm.quit_blender()
            return None
        steps.pop(0)()
        return 0.25

    bpy.app.timers.register(tick, first_interval=2.0)


if case == "cloth":
    run_cloth()
elif case == "lastmod":
    run_lastmod()
else:
    raise SystemExit("first argument must be 'cloth' or 'lastmod'")
