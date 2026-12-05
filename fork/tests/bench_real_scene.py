# Evaluation benchmark and result fingerprint for a real .blend file. Never saves anything.
#
#   blender -b --enable-autoexec <file.blend> --python fork/tests/bench_real_scene.py -- \
#       <result.txt> [frame_count]
#
# Steps through frames with scene.frame_set() (the same evaluation playback does, without
# drawing), reports the time per frame and a fingerprint of the evaluated result (object
# matrices, pose bone matrices, deformed mesh vertices) on some frames. Fingerprints of two
# builds can be compared to check that they produce the same result.
import hashlib
import struct
import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
result_path = args[0]
frame_count = int(args[1]) if len(args) > 1 else 48

scene = bpy.context.scene
out = []

# Scene statistics.
drivers = 0
python_drivers = 0
for collection in (bpy.data.objects, bpy.data.shape_keys, bpy.data.armatures, bpy.data.meshes,
                   bpy.data.materials, bpy.data.node_groups, bpy.data.scenes):
    for id_block in collection:
        adt = getattr(id_block, "animation_data", None)
        if adt is None:
            continue
        drivers += len(adt.drivers)
        python_drivers += sum(1 for fcu in adt.drivers
                              if fcu.driver.type == 'SCRIPTED' and not fcu.driver.is_simple_expression)
objects = [ob for ob in scene.objects]
meshes = [ob for ob in objects if ob.type == 'MESH']
modifier_types = {}
for ob in meshes:
    for mod in ob.modifiers:
        modifier_types[mod.type] = modifier_types.get(mod.type, 0) + 1
out.append("file=%s" % bpy.data.filepath)
out.append("blender=%s" % bpy.app.version_string)
out.append("fps=%d frames=%d..%d current=%d sync_mode=%s" % (
    scene.render.fps, scene.frame_start, scene.frame_end, scene.frame_current, scene.sync_mode))
out.append("objects=%d meshes=%d armatures=%d" % (
    len(objects), len(meshes), sum(1 for ob in objects if ob.type == 'ARMATURE')))
out.append("pose_bones=%d" % sum(len(ob.pose.bones) for ob in objects if ob.pose))
out.append("shape_keys=%d" % sum(len(k.key_blocks) for k in bpy.data.shape_keys))
out.append("drivers=%d python_drivers=%d" % (drivers, python_drivers))
out.append("particle_systems=%d" % sum(len(ob.particle_systems) for ob in objects))
out.append("modifiers=%s" % ", ".join(
    "%s:%d" % item for item in sorted(modifier_types.items())))
out.append("mesh_vertices_original=%d" % sum(len(ob.data.vertices) for ob in meshes))
out.append("frame_change_handlers pre=%d post=%d" % (
    len(bpy.app.handlers.frame_change_pre), len(bpy.app.handlers.frame_change_post)))


def fingerprint(depsgraph):
    digest = hashlib.sha256()
    verts_total = 0
    for ob in sorted(objects, key=lambda o: o.name):
        ob_eval = ob.evaluated_get(depsgraph)
        digest.update(struct.pack("16f", *[v for row in ob_eval.matrix_world for v in row]))
        if ob_eval.pose:
            for pbone in ob_eval.pose.bones:
                digest.update(struct.pack("16f", *[v for row in pbone.matrix for v in row]))
        if ob_eval.type == 'MESH' and ob_eval.data is not None:
            mesh = ob_eval.data
            co = [0.0] * (len(mesh.vertices) * 3)
            mesh.vertices.foreach_get("co", co)
            digest.update(struct.pack("%df" % len(co), *co))
            verts_total += len(mesh.vertices)
    return digest.hexdigest()[:16], verts_total


first = scene.frame_start
t0 = time.perf_counter()
scene.frame_set(first)
depsgraph = bpy.context.evaluated_depsgraph_get()
out.append("first_evaluation_s=%.2f" % (time.perf_counter() - t0))

samples = []
for i in range(1, frame_count + 1):
    frame = first + i
    t0 = time.perf_counter()
    scene.frame_set(frame)
    samples.append((time.perf_counter() - t0) * 1000.0)
    if i % 8 == 0:
        sha, verts_total = fingerprint(depsgraph)
        out.append("fingerprint f=%d evaluated_mesh_vertices=%d sha=%s" % (frame, verts_total, sha))

ordered = sorted(samples)
out.append("frames_timed=%d" % len(samples))
out.append("eval_ms_per_frame median=%.2f mean=%.2f p95=%.2f max=%.2f" % (
    ordered[len(ordered) // 2], sum(samples) / len(samples),
    ordered[int(len(ordered) * 0.95)], ordered[-1]))
out.append("eval_only_fps=%.2f" % (1000.0 / (sum(samples) / len(samples))))

with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
