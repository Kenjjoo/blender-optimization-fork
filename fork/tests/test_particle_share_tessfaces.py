# Behaviour check for the fork option `particle_share_tessfaces`.
#
#   blender -b --factory-startup --python fork/tests/test_particle_share_tessfaces.py -- \
#       <result.txt> <scenes_dir>
#   blender -b --factory-startup --python fork/tests/compare_float_dumps.py -- <a.bin> <b.bin>
#
# With the option on, several particle system modifiers in a row share one conversion of the
# emitter mesh to the legacy face format. This script puts four hair systems on one emitter that
# has triangles, quads and n-gons, changes the modifier stack in the ways that decide whether
# the conversion may be shared, and dumps the emitter vertices and the strands after each change
# (<result>.bin). The dump must be identical for the stock build and the fork.
#
# The scene is built once and saved to <scenes_dir>; later runs load the saved file, because the
# initial hair distribution of a newly created system is not reproducible between runs.
import os
import struct
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
result_path = args[0]
scenes_dir = args[1]
os.makedirs(scenes_dir, exist_ok=True)
scene_file = os.path.join(scenes_dir, "particle-share-tessfaces-test.blend")
dump = open(os.path.splitext(result_path)[0] + ".bin", "wb")
out = []


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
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

    # A cylinder with n-gon caps, some side quads cut into triangles: all three face kinds.
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=1.0, depth=2.0, end_fill_type='NGON')
    ob = bpy.context.active_object
    ob.name = "Emitter"
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.subdivide(number_cuts=3)
    bpy.ops.object.mode_set(mode='OBJECT')
    for i, face in enumerate(ob.data.polygons):
        face.select = (len(face.vertices) == 4 and i % 5 == 0)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.quads_convert_to_tris()
    bpy.ops.object.mode_set(mode='OBJECT')
    # Non-flat n-gons, so their triangulation depends on the vertex positions.
    for i, v in enumerate(ob.data.vertices):
        v.co.z += 0.03 * ((i * 7) % 5)

    group_a = ob.vertex_groups.new(name="b0")
    group_b = ob.vertex_groups.new(name="b1")
    extra = ob.vertex_groups.new(name="extra")
    for i, v in enumerate(ob.data.vertices):
        w = min(1.0, max(0.0, v.co.z * 0.5 + 0.5))
        group_a.add([i], 1.0 - w, 'REPLACE')
        group_b.add([i], w, 'REPLACE')
        extra.add([i], ((i * 31) % 10) / 10.0, 'REPLACE')
    ob.modifiers.new("Armature", 'ARMATURE').object = rig

    kinds = (
        ("HairA", 'FACE', 'NONE', 400),
        ("HairB", 'FACE', 'INTERPOLATED', 300),
        ("HairC", 'VERT', 'SIMPLE', 200),
        ("HairD", 'FACE', 'SIMPLE', 250),
    )
    for index, (name, emit_from, child_type, count) in enumerate(kinds):
        psys = ob.modifiers.new(name, 'PARTICLE_SYSTEM').particle_system
        psys.seed = 100 + index
        settings = psys.settings
        settings.type = 'HAIR'
        settings.count = count
        settings.hair_length = 0.4
        settings.hair_step = 4
        settings.display_step = 3
        settings.emit_from = emit_from
        settings.use_modifier_stack = (index == 3)
        settings.child_type = child_type
        settings.child_percent = 4
        if index == 1:
            psys.vertex_group_length = "extra"
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=scene_file, check_existing=False)


if not os.path.exists(scene_file):
    build()
bpy.ops.wm.open_mainfile(filepath=scene_file)
scene = bpy.context.scene
ob = bpy.data.objects["Emitter"]
bpy.context.view_layer.objects.active = ob
depsgraph = bpy.context.evaluated_depsgraph_get()


def record(label):
    ob_eval = ob.evaluated_get(depsgraph)
    mesh = ob_eval.data
    values = [0.0] * (len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", values)
    for psys in ob_eval.particle_systems:
        steps = 2 ** psys.settings.display_step
        total = len(psys.particles) + len(psys.child_particles)
        for index in range(0, total, max(1, total // 300)):
            for step in range(steps + 1):
                values.extend(psys.co_hair(ob_eval, particle_no=index, step=step))
    name = label.encode()
    dump.write(struct.pack("ii", len(name), len(values)) + name)
    dump.write(struct.pack("%df" % len(values), *values))
    out.append("%s verts=%d values=%d" % (label, len(mesh.vertices), len(values)))


frame = [1]


def play(label, count=3):
    for i in range(count):
        frame[0] += 3
        scene.frame_set(frame[0])
        record("%s f=%d" % (label, frame[0]))


def move(name, index):
    bpy.ops.object.modifier_move_to_index(modifier=name, index=index)


play("01 four systems in a row", 4)

# A deforming modifier between the second and third system: positions differ from there on.
displace = ob.modifiers.new("Displace", 'DISPLACE')
displace.strength = 0.15
displace.vertex_group = "extra"
move("Displace", 3)
play("02 displace between B and C")

# A modifier that changes the faces between the first and second system.
ob.modifiers.remove(displace)
tri = ob.modifiers.new("Triangulate", 'TRIANGULATE')
move("Triangulate", 2)
play("03 triangulate between A and B")
ob.modifiers.remove(tri)
play("04 four in a row again")

# One system in the middle switched off for the viewport, then on again.
ob.modifiers["HairB"].show_viewport = False
play("05 B hidden")
ob.modifiers["HairB"].show_viewport = True
play("06 B shown")

# Subdivision before all systems, then between them.
sub = ob.modifiers.new("Subdivision", 'SUBSURF')
sub.levels = 1
move("Subdivision", 1)
play("07 subdivision before the systems")
move("Subdivision", 3)
play("08 subdivision between B and C")
ob.modifiers.remove(sub)
play("09 subdivision removed")

# The armature moved after the systems: they now get the undeformed mesh.
move("Armature", 4)
play("10 armature last")
move("Armature", 0)
play("11 armature first")

# Reordered systems.
move("HairD", 1)
play("12 D first")

# Base mesh edited.
for v in ob.data.vertices[:30]:
    v.co.x *= 1.2
ob.data.update()
play("13 base mesh moved")

# A shape key.
ob.shape_key_add(name="Basis")
key = ob.shape_key_add(name="Bulge")
for point in key.data[:50]:
    point.co.y += 0.2
key.value = 0.6
play("14 shape key")

# Many frames in a row with nothing changed.
play("15 steady", 10)

dump.close()
with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
