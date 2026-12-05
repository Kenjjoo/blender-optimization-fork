# Behaviour check for the fork option `particle_keep_tessfaces`.
#
#   blender -b --factory-startup --python fork/tests/test_particle_keep_tessfaces.py -- \
#       <result.txt> <scenes_dir>
#   blender -b --factory-startup --python fork/tests/compare_float_dumps.py -- <a.bin> <b.bin>
#
# With the option on, a particle system keeps the legacy face data of its emitter copies from
# one update to the next while the emitter's structure is unchanged. This script plays frames on
# an emitter of triangles and quads and, in between, changes everything the face data is made
# from: UV values, UV maps, colors, material indices, smooth shading, the modifier stack, the
# base mesh. After each frame it dumps the emitter vertices, the strands and the UV and color
# the strands read from the face data (<result>.bin). The dump must be identical for the stock
# build and the fork.
#
# The emitter is a fan around vertex 0 whose faces start at different corners, because the
# conversion rotates the corners of a face when vertex 0 would land in its third or fourth place.
#
# The scene is built once and saved to <scenes_dir>; later runs load the saved file, because the
# initial hair distribution of a newly created system is not reproducible between runs.
import math
import os
import struct
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
result_path = args[0]
scenes_dir = args[1]
os.makedirs(scenes_dir, exist_ok=True)
scene_file = os.path.join(scenes_dir, "particle-keep-tessfaces-test.blend")
dump = open(os.path.splitext(result_path)[0] + ".bin", "wb")
out = []


def rotated(face, turns):
    turns %= len(face)
    return face[turns:] + face[:turns]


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

    # Vertex 0 in the middle, three rings of 14 vertices around it.
    ring = 14
    verts = [(0.0, 0.0, 0.3)]
    for level, radius in enumerate((1.0, 1.8, 2.6)):
        for i in range(ring):
            angle = 2.0 * math.pi * i / ring
            verts.append((radius * math.cos(angle), radius * math.sin(angle),
                          0.1 * ((i * 3 + level) % 4) - 0.4 * level))

    def r(level, i):
        return 1 + level * ring + (i % ring)

    faces = []
    # Four quads and six triangles around vertex 0, each starting at a different corner.
    for k in range(4):
        faces.append(rotated([0, r(0, 2 * k), r(0, 2 * k + 1), r(0, 2 * k + 2)], k))
    for k in range(6):
        faces.append(rotated([0, r(0, 8 + k), r(0, 9 + k)], k))
    for level in range(2):
        for i in range(ring):
            quad = [r(level, i), r(level + 1, i), r(level + 1, i + 1), r(level, i + 1)]
            if level == 1 and i % 3 == 0:
                faces.append(rotated(quad[:3], i))
                faces.append(rotated([quad[0], quad[2], quad[3]], i + 1))
            else:
                faces.append(rotated(quad, i))
    mesh = bpy.data.meshes.new("Emitter")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    ob = bpy.data.objects.new("Emitter", mesh)
    scene.collection.objects.link(ob)

    uv = mesh.uv_layers.new(name="UVMap")
    for i, loop in enumerate(mesh.loops):
        co = mesh.vertices[loop.vertex_index].co
        uv.data[i].uv = (co.x * 0.15 + 0.5 + 0.01 * (i % 3), co.y * 0.15 + 0.5)
    color = mesh.color_attributes.new("Col", 'BYTE_COLOR', 'CORNER')
    for i in range(len(mesh.loops)):
        color.data[i].color = ((i * 37 % 255) / 255.0, (i * 11 % 255) / 255.0, 0.5, 1.0)
    for name in ("MatA", "MatB"):
        mesh.materials.append(bpy.data.materials.new(name))

    group_a = ob.vertex_groups.new(name="b0")
    group_b = ob.vertex_groups.new(name="b1")
    extra = ob.vertex_groups.new(name="extra")
    for i, v in enumerate(mesh.vertices):
        w = min(1.0, max(0.0, v.co.x * 0.2 + 0.5))
        group_a.add([i], 1.0 - w, 'REPLACE')
        group_b.add([i], w, 'REPLACE')
        extra.add([i], ((i * 31) % 10) / 10.0, 'REPLACE')
    ob.modifiers.new("Armature", 'ARMATURE').object = rig

    kinds = (
        ("HairA", 'FACE', 'NONE', 400),
        ("HairB", 'FACE', 'INTERPOLATED', 300),
        ("HairC", 'VERT', 'SIMPLE', 40),
        ("HairD", 'FACE', 'SIMPLE', 250),
    )
    for index, (name, emit_from, child_type, count) in enumerate(kinds):
        psys = ob.modifiers.new(name, 'PARTICLE_SYSTEM').particle_system
        psys.seed = 200 + index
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
mesh = ob.data
bpy.context.view_layer.objects.active = ob
depsgraph = bpy.context.evaluated_depsgraph_get()


def record(label):
    ob_eval = ob.evaluated_get(depsgraph)
    mesh_eval = ob_eval.data
    values = [0.0] * (len(mesh_eval.vertices) * 3)
    mesh_eval.vertices.foreach_get("co", values)
    for psys in ob_eval.particle_systems:
        modifier = next(m for m in ob_eval.modifiers
                        if m.type == 'PARTICLE_SYSTEM' and m.particle_system.name == psys.name)
        if not modifier.show_viewport:
            continue
        steps = 2 ** psys.settings.display_step
        parents = len(psys.particles)
        total = parents + len(psys.child_particles)
        for index in range(0, total, max(1, total // 300)):
            for step in range(steps + 1):
                values.extend(psys.co_hair(ob_eval, particle_no=index, step=step))
            # For a child strand the particle argument is required but not used.
            particle = psys.particles[min(index, parents - 1)]
            for uv_no in range(len(mesh_eval.uv_layers)):
                values.extend(psys.uv_on_emitter(
                    modifier, particle=particle, particle_no=index, uv_no=uv_no))
            if mesh_eval.vertex_colors:
                values.extend(psys.mcol_on_emitter(
                    modifier, particle=particle, particle_no=index, vcol_no=0))
    name = label.encode()
    dump.write(struct.pack("ii", len(name), len(values)) + name)
    dump.write(struct.pack("%df" % len(values), *values))
    out.append("%s verts=%d values=%d" % (label, len(mesh_eval.vertices), len(values)))


frame = [1]


def play(label, count=3):
    for i in range(count):
        frame[0] += 3
        scene.frame_set(frame[0])
        record("%s f=%d" % (label, frame[0]))


def move(name, index):
    bpy.ops.object.modifier_move_to_index(modifier=name, index=index)


play("01 armature only", 4)

sub = ob.modifiers.new("Subdivision", 'SUBSURF')
sub.levels = 1
move("Subdivision", 1)
play("02 subdivision before the systems", 4)
sub.levels = 2
play("03 subdivision level 2", 4)

for i, item in enumerate(mesh.uv_layers["UVMap"].data):
    if i % 4 == 0:
        item.uv.x += 0.07
mesh.update()
play("04 UV values changed")

for i, face in enumerate(mesh.polygons):
    face.material_index = 1 if i % 3 == 0 else 0
mesh.update()
play("05 material indices changed")

for i, face in enumerate(mesh.polygons):
    face.use_smooth = (i % 2 == 0)
mesh.update()
play("06 smooth shading changed")

for i, item in enumerate(mesh.color_attributes["Col"].data):
    if i % 5 == 0:
        item.color = (0.1, 0.9, 0.3, 1.0)
mesh.update()
play("07 colors changed")

second = mesh.uv_layers.new(name="Second")
for i, item in enumerate(second.data):
    item.uv = ((i * 13 % 50) / 50.0, (i * 7 % 50) / 50.0)
play("08 second UV map added")
mesh.uv_layers.active = mesh.uv_layers["Second"]
mesh.uv_layers["Second"].active_render = True
play("09 second UV map active")
mesh.uv_layers.remove(mesh.uv_layers["Second"])
play("10 second UV map removed")

tri = ob.modifiers.new("Triangulate", 'TRIANGULATE')
move("Triangulate", 2)
play("11 triangulate before the systems")
ob.modifiers.remove(tri)
play("12 triangulate removed")

# Faces with more than four corners in front of the systems.
dissolve = ob.modifiers.new("Decimate", 'DECIMATE')
dissolve.decimate_type = 'DISSOLVE'
dissolve.angle_limit = 0.6
move("Decimate", 1)
play("13 faces with many corners")
ob.modifiers.remove(dissolve)
play("14 back to triangles and quads")

ob.modifiers["HairB"].show_viewport = False
play("15 B hidden")
ob.modifiers["HairB"].show_viewport = True
play("16 B shown")

move("Subdivision", 3)
play("17 subdivision between B and C")
move("Subdivision", 1)
play("18 subdivision first again")

displace = ob.modifiers.new("Displace", 'DISPLACE')
displace.strength = 0.1
displace.vertex_group = "extra"
move("Displace", 4)
play("19 displace between the systems")
ob.modifiers.remove(displace)

move("Armature", 5)
play("20 armature last")
move("Armature", 0)
play("21 armature first")

for v in mesh.vertices[:12]:
    v.co.x *= 1.15
mesh.update()
play("22 base mesh moved")

ob.shape_key_add(name="Basis")
key = ob.shape_key_add(name="Bulge")
for point in key.data[:20]:
    point.co.z += 0.2
key.value = 0.6
play("23 shape key")

ob.modifiers.remove(sub)
play("24 subdivision removed")

play("25 steady", 10)

dump.close()
with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
