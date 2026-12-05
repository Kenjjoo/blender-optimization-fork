# Benchmark and identity check for particle hair on a deforming emitter.
#
#   blender -b --factory-startup --python fork/tests/bench_particle_hair.py -- <result.txt> <scenes_dir>
#
# Builds a skinned, animated emitter mesh with a hair particle system (parents plus interpolated
# children), steps through frames and reports the time per frame, the time of the particle
# modifier, and a hash of the evaluated hair (emitter vertices and every strand key).
#
# The "values" lines must be identical for the stock build and the fork. The "bench" lines show
# the cost. Cases cover the stack orders that matter: hair on a deform-only stack, and hair
# after a Subdivision Surface modifier.
import hashlib
import os
import struct
import sys
import time

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
# Raw values are also written next to the result file, for compare_float_dumps.py. Hair is not
# bit-reproducible between two runs of the same stock build, so hashes alone cannot be compared.
dump_path = os.path.splitext(result_path)[0] + ".bin"
dump = open(dump_path, "wb")
out = []


def build(case):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    arm = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    for i in range(2):
        bone = arm.edit_bones.new("b%d" % i)
        bone.head = (0.0, 0.0, i * 1.0 - 1.0)
        bone.tail = (0.0, 0.0, i * 1.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    for i, pbone in enumerate(rig.pose.bones):
        pbone.rotation_mode = 'XYZ'
        pbone.rotation_euler = (0.0, 0.0, 0.0)
        pbone.keyframe_insert("rotation_euler", frame=1)
        pbone.rotation_euler = (0.6 * (i + 1), 0.3, -0.4)
        pbone.keyframe_insert("rotation_euler", frame=40)

    bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=64, radius=1.0)
    ob = bpy.context.active_object
    group_a = ob.vertex_groups.new(name="b0")
    group_b = ob.vertex_groups.new(name="b1")
    density = ob.vertex_groups.new(name="density")
    for i, v in enumerate(ob.data.vertices):
        w = min(1.0, max(0.0, v.co.z * 0.5 + 0.5))
        group_a.add([i], 1.0 - w, 'REPLACE')
        group_b.add([i], w, 'REPLACE')
        density.add([i], 1.0 if v.co.z > -0.2 else 0.0, 'REPLACE')
    ob.modifiers.new("Armature", 'ARMATURE').object = rig

    if case["subsurf_before"]:
        ob.modifiers.new("Subdivision", 'SUBSURF').levels = 1

    psys_mod = ob.modifiers.new("Hair", 'PARTICLE_SYSTEM')
    psys = psys_mod.particle_system
    psys.seed = 12345  # A new system gets a different seed on every run otherwise.
    psys.child_seed = 678
    settings = psys.settings
    settings.type = 'HAIR'
    settings.count = case["parents"]
    settings.hair_length = 0.4
    settings.hair_step = 6
    settings.display_step = 4
    settings.emit_from = 'FACE'
    settings.use_modifier_stack = False
    settings.child_type = case["child_type"]
    settings.child_percent = case["children"]
    settings.rendered_child_count = case["children"]
    settings.clump_factor = 0.3
    settings.roughness_1 = 0.02
    if case["use_vertex_groups"]:
        psys.vertex_group_density = "density"
        psys.vertex_group_length = "density"

    if case["subsurf_after"]:
        ob.modifiers.new("Subdivision", 'SUBSURF').levels = 1
    return scene, ob


def fingerprint(ob, label):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    ob_eval = ob.evaluated_get(depsgraph)
    digest = hashlib.sha256()
    mesh = ob_eval.data
    co = [0.0] * (len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", co)
    digest.update(struct.pack("%df" % len(co), *co))
    mesh_hash = digest.hexdigest()[:12]
    values = []
    keys = 0
    for psys in ob_eval.particle_systems:
        for particle in psys.particles:
            for key in particle.hair_keys:
                digest.update(struct.pack("3f", *key.co))
                values.extend(key.co)
                keys += 1
        # Evaluated strand shapes, parents and children, as drawn.
        steps = 2 ** psys.settings.display_step
        total = len(psys.particles) + len(psys.child_particles)
        for index in range(0, total, max(1, total // 400)):
            for step in range(steps + 1):
                point = psys.co_hair(ob_eval, particle_no=index, step=step)
                digest.update(struct.pack("3f", *point))
                values.extend(point)
    name = label.encode()
    dump.write(struct.pack("ii", len(name), len(co) + len(values)) + name)
    dump.write(struct.pack("%df" % len(co), *co))
    dump.write(struct.pack("%df" % len(values), *values))
    return "verts=%d keys=%d mesh_sha=%s all_sha=%s" % (
        len(mesh.vertices), keys, mesh_hash, digest.hexdigest()[:12])


cases = [
    dict(name="parents-only", parents=20000, children=0, child_type='NONE',
         subsurf_before=False, subsurf_after=False, use_vertex_groups=False),
    dict(name="children-interpolated", parents=2000, children=40, child_type='INTERPOLATED',
         subsurf_before=False, subsurf_after=False, use_vertex_groups=True),
    dict(name="children-simple", parents=2000, children=40, child_type='SIMPLE',
         subsurf_before=False, subsurf_after=False, use_vertex_groups=False),
    dict(name="subsurf-before-hair", parents=2000, children=40, child_type='INTERPOLATED',
         subsurf_before=True, subsurf_after=False, use_vertex_groups=True),
    dict(name="subsurf-after-hair", parents=2000, children=40, child_type='INTERPOLATED',
         subsurf_before=False, subsurf_after=True, use_vertex_groups=True),
]

# The initial hair distribution of a newly created system is not reproducible between runs, so
# every case is built once, saved to <scenes_dir>, and all later runs load that same file.
scenes_dir = sys.argv[sys.argv.index("--") + 2]
os.makedirs(scenes_dir, exist_ok=True)

for case in cases:
    scene_file = os.path.join(scenes_dir, case["name"] + ".blend")
    if not os.path.exists(scene_file):
        scene, ob = build(case)
        scene.frame_set(1)
        bpy.ops.wm.save_as_mainfile(filepath=scene_file, check_existing=False)
    bpy.ops.wm.open_mainfile(filepath=scene_file)
    scene = bpy.context.scene
    ob = next(o for o in scene.objects if o.type == "MESH")
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for frame in (1, 2, 3):
        scene.frame_set(frame)
    for frame in (5, 17, 31):
        scene.frame_set(frame)
        out.append("values %s f=%d %s" % (case["name"], frame, fingerprint(ob, "%s f=%d" % (case["name"], frame))))
    samples = []
    modifier_ms = []
    for frame in range(1, 41):
        t0 = time.perf_counter()
        scene.frame_set(frame)
        samples.append((time.perf_counter() - t0) * 1000.0)
        ob_eval = ob.evaluated_get(depsgraph)
        modifier_ms.append(sum(m.execution_time for m in ob_eval.modifiers
                               if m.type == 'PARTICLE_SYSTEM') * 1000.0)
    samples.sort()
    modifier_ms.sort()
    out.append("bench %s frame_ms=%.2f particle_modifier_ms=%.2f" % (
        case["name"], samples[len(samples) // 2], modifier_ms[len(modifier_ms) // 2]))

dump.close()
with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
