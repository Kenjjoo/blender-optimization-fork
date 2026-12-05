# Behaviour check for the fork option `orco_subsurf_cache`.
#
#   blender -b --factory-startup --python fork/tests/test_orco_cache.py -- <result.txt> <scenes_dir>
#   blender -b --factory-startup --python fork/tests/compare_float_dumps.py -- <a.bin> <b.bin>
#
# The option reuses the undeformed coordinates that a Subdivision Surface modifier produces for
# later modifiers. Particle hair is placed with those coordinates, so the evaluated strands show
# whether the reused coordinates are right. This script changes everything the cached result
# depends on, one thing at a time, and dumps the emitter vertices and the strands after each
# change (<result>.bin). The dump must be identical for the stock build and the fork.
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
scene_file = os.path.join(scenes_dir, "orco-cache-test.blend")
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

    bpy.ops.mesh.primitive_cube_add(size=2.0)
    ob = bpy.context.active_object
    ob.name = "Emitter"
    # A few subdivisions baked into the base mesh, so there is something to deform.
    sub = ob.modifiers.new("Base", 'SUBSURF')
    sub.levels = 3
    bpy.ops.object.modifier_apply(modifier="Base")
    group_a = ob.vertex_groups.new(name="b0")
    group_b = ob.vertex_groups.new(name="b1")
    extra = ob.vertex_groups.new(name="extra")
    for i, v in enumerate(ob.data.vertices):
        w = min(1.0, max(0.0, v.co.z * 0.5 + 0.5))
        group_a.add([i], 1.0 - w, 'REPLACE')
        group_b.add([i], w, 'REPLACE')
        extra.add([i], ((i * 31) % 10) / 10.0, 'REPLACE')
    ob.modifiers.new("Armature", 'ARMATURE').object = rig
    ob.modifiers.new("Subdivision", 'SUBSURF').levels = 1
    psys_mod = ob.modifiers.new("Hair", 'PARTICLE_SYSTEM')
    psys = psys_mod.particle_system
    psys.seed = 4321
    settings = psys.settings
    settings.type = 'HAIR'
    settings.count = 1500
    settings.hair_length = 0.5
    settings.hair_step = 5
    settings.display_step = 3
    settings.emit_from = 'FACE'
    settings.use_modifier_stack = False
    settings.child_type = 'INTERPOLATED'
    settings.child_percent = 5
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=scene_file, check_existing=False)


if not os.path.exists(scene_file):
    build()
bpy.ops.wm.open_mainfile(filepath=scene_file)
scene = bpy.context.scene
ob = bpy.data.objects["Emitter"]
depsgraph = bpy.context.evaluated_depsgraph_get()


def record(label):
    ob_eval = ob.evaluated_get(depsgraph)
    mesh = ob_eval.data
    values = [0.0] * (len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", values)
    for psys in ob_eval.particle_systems:
        steps = 2 ** psys.settings.display_step
        total = len(psys.particles) + len(psys.child_particles)
        for index in range(0, total, max(1, total // 500)):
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


sub = ob.modifiers["Subdivision"]
play("01 as built", 4)

sub.levels = 2
play("02 levels 2")
sub.levels = 1
play("03 levels 1 again")

sub.quality = 1
play("04 quality 1")
sub.quality = 3

sub.boundary_smooth = 'PRESERVE_CORNERS'
play("05 boundary keep corners")
sub.boundary_smooth = 'ALL'

sub.subdivision_type = 'SIMPLE'
play("06 simple subdivision")
sub.subdivision_type = 'CATMULL_CLARK'

# Move vertices of the original mesh: the undeformed coordinates change.
for v in ob.data.vertices[:40]:
    v.co.x *= 1.15
ob.data.update()
play("07 base mesh moved")

# Edge creases.
crease = ob.data.attributes.new("crease_edge", 'FLOAT', 'EDGE')
for i, item in enumerate(crease.data):
    item.value = 1.0 if i % 9 == 0 else 0.0
ob.data.update()
play("08 edge creases")
sub.use_creases = False
play("09 creases ignored")
sub.use_creases = True
for i, item in enumerate(ob.data.attributes["crease_edge"].data):
    item.value = 0.5 if i % 4 == 0 else 0.0
ob.data.update()
play("10 creases changed")

# A modifier that only changes vertex weights, before the subdivision.
mix = ob.modifiers.new("WeightMix", 'VERTEX_WEIGHT_MIX')
mix.vertex_group_a = "extra"
mix.vertex_group_b = "b0"
bpy.context.view_layer.objects.active = ob
bpy.ops.object.modifier_move_to_index(modifier="WeightMix", index=1)
play("11 vertex weight mix before")

# A modifier the cache does not handle, before the subdivision.
displace = ob.modifiers.new("Triangulate", 'TRIANGULATE')
bpy.ops.object.modifier_move_to_index(modifier="Triangulate", index=1)
play("12 triangulate before")
ob.modifiers.remove(displace)
play("13 triangulate removed")

# A second subdivision after the first one.
second = ob.modifiers.new("Subdivision2", 'SUBSURF')
bpy.ops.object.modifier_move_to_index(modifier="Subdivision2", index=3)
play("14 two subdivisions")
second.levels = 2
play("15 second at level 2")
ob.modifiers.remove(second)
play("16 one subdivision again")

# Hide and show the subdivision.
sub.show_viewport = False
play("17 subdivision hidden")
sub.show_viewport = True
play("18 subdivision shown")

# Scene simplify.
scene.render.use_simplify = True
scene.render.simplify_subdivision = 0
play("19 simplify to 0")
scene.render.simplify_subdivision = 6
scene.render.use_simplify = False
play("20 simplify off")

# A shape key on the emitter (the base positions stay, the deformed ones change).
ob.shape_key_add(name="Basis")
key = ob.shape_key_add(name="Bulge")
for point in key.data[:60]:
    point.co.y += 0.2
key.value = 0.7
play("21 shape key")

# Many frames in a row with nothing changed.
play("22 steady", 12)

dump.close()
with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
