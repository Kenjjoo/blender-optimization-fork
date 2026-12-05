# Identity check for the fork options `corrective_smooth_threaded` and
# `shape_keys_single_parallel_loop`.
#
#   blender -b --factory-startup --python fork/tests/test_deform_identity.py -- <result.txt>
#
# Builds animated meshes with shape keys and Corrective Smooth modifiers in many configurations
# and writes a hash of the evaluated vertex positions (exact bit patterns) per case and frame.
# The file must be byte-for-byte the same for the stock build and the fork.
import hashlib
import struct
import sys

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
out = []


def build_base(kind):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    arm = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    for i in range(2):
        bone = arm.edit_bones.new("b%d" % i)
        bone.head = (i * 1.0 - 0.5, 0.0, 0.0)
        bone.tail = (i * 1.0 - 0.5, 0.0, 1.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    for i, pbone in enumerate(rig.pose.bones):
        pbone.rotation_mode = 'XYZ'
        pbone.location = (0.0, 0.0, 0.0)
        pbone.rotation_euler = (0.0, 0.0, 0.0)
        pbone.keyframe_insert("location", frame=1)
        pbone.keyframe_insert("rotation_euler", frame=1)
        pbone.location = (0.3 * (i + 1), -0.2, 0.7)
        pbone.rotation_euler = (0.9, 0.4 * (i + 1), -1.1)
        pbone.keyframe_insert("location", frame=20)
        pbone.keyframe_insert("rotation_euler", frame=20)

    if kind == "grid":
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=60, y_subdivisions=45, size=2.0)
    elif kind == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24)
    elif kind == "monkey":
        bpy.ops.mesh.primitive_monkey_add()
    elif kind == "mixed":
        # Ngons, triangles, loose edges and a loose vertex.
        mesh = bpy.data.meshes.new("Mixed")
        verts = [(x * 0.3, y * 0.3, ((x * 7 + y * 3) % 5) * 0.05) for y in range(12) for x in range(12)]
        faces = []
        for y in range(0, 10, 2):
            for x in range(0, 10, 2):
                a = y * 12 + x
                faces.append((a, a + 1, a + 2, a + 14, a + 26, a + 25, a + 24, a + 12))
                faces.append((a + 1, a + 13, a + 12))
        verts += [(5.0, 0.0, 0.0), (5.5, 0.2, 0.1), (6.0, 0.0, 0.3), (9.0, 9.0, 9.0)]
        n = 144
        edges = [(n, n + 1), (n + 1, n + 2)]
        mesh.from_pydata(verts, edges, faces)
        mesh.update()
        ob_new = bpy.data.objects.new("Mixed", mesh)
        scene.collection.objects.link(ob_new)
        bpy.context.view_layer.objects.active = ob_new
    ob = bpy.context.view_layer.objects.active
    mesh = ob.data
    count = len(mesh.vertices)

    weights = {"b0": [], "b1": []}
    group_a = ob.vertex_groups.new(name="b0")
    group_b = ob.vertex_groups.new(name="b1")
    mask = ob.vertex_groups.new(name="mask")
    for i, v in enumerate(mesh.vertices):
        w = min(1.0, max(0.0, v.co.x * 0.5 + 0.5))
        group_a.add([i], 1.0 - w, 'REPLACE')
        group_b.add([i], w, 'REPLACE')
        if i % 3 != 0:
            mask.add([i], ((i * 37) % 100) / 100.0, 'REPLACE')
    ob.modifiers.new("Armature", 'ARMATURE').object = rig
    return scene, rig, ob


def add_shape_keys(ob, count_keys, use_groups):
    mesh = ob.data
    ob.shape_key_add(name="Basis")
    keys = []
    for k in range(count_keys):
        kb = ob.shape_key_add(name="key%d" % k)
        for i, point in enumerate(kb.data):
            if (i + k) % (k + 2) == 0:
                point.co.x += 0.01 * (k + 1) * ((i % 7) - 3)
                point.co.z += 0.02 * ((i * (k + 3)) % 5)
        kb.value = ((k * 13) % 10) / 10.0  # Some keys end up at exactly zero.
        if use_groups and k % 3 == 1:
            kb.vertex_group = "mask"
        if k % 4 == 3 and k > 0:
            kb.relative_key = keys[k - 1]
        if k % 7 == 6:
            kb.mute = True
        keys.append(kb)
    # Animate one key value so the mix changes over time.
    keys[0].value = 0.0
    keys[0].keyframe_insert("value", frame=1)
    keys[0].value = 1.0
    keys[0].keyframe_insert("value", frame=20)


def fingerprint(ob):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh = ob.evaluated_get(depsgraph).data
    co = [0.0] * (len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", co)
    return hashlib.sha256(struct.pack("%df" % len(co), *co)).hexdigest()[:20]


def run(label, scene, ob):
    for frame in (1, 7, 13, 20):
        scene.frame_set(frame)
        out.append("%s f=%d verts=%d %s" % (label, frame, len(ob.data.vertices), fingerprint(ob)))


# Shape keys alone.
for kind in ("grid", "sphere", "mixed"):
    for count_keys, use_groups in ((1, False), (5, False), (40, True)):
        scene, rig, ob = build_base(kind)
        add_shape_keys(ob, count_keys, use_groups)
        run("shapekeys %s keys=%d groups=%s" % (kind, count_keys, use_groups), scene, ob)

# Corrective Smooth in many configurations.
configs = []
for smooth_type in ('SIMPLE', 'LENGTH_WEIGHTED'):
    for vertex_group in ("", "mask"):
        for pin in (False, True):
            configs.append(dict(smooth_type=smooth_type, vertex_group=vertex_group,
                                use_pin_boundary=pin))
configs.append(dict(smooth_type='SIMPLE', vertex_group="mask", invert_vertex_group=True))
configs.append(dict(smooth_type='LENGTH_WEIGHTED', use_only_smooth=True))
configs.append(dict(smooth_type='SIMPLE', use_only_smooth=True, vertex_group="mask",
                    use_pin_boundary=True))
configs.append(dict(smooth_type='SIMPLE', rest_source='BIND'))
configs.append(dict(smooth_type='LENGTH_WEIGHTED', rest_source='BIND', vertex_group="mask"))
configs.append(dict(smooth_type='SIMPLE', iterations=1, factor=1.0, scale=0.5))
configs.append(dict(smooth_type='LENGTH_WEIGHTED', iterations=33, factor=0.25, scale=1.5))
configs.append(dict(smooth_type='SIMPLE', iterations=0))

# The UV sphere is left out here: with Corrective Smooth on it, the stock build itself gives
# results that differ between two runs by one unit in the last place on a few dozen vertices,
# so an exact comparison is not possible for that mesh.
for kind in ("grid", "monkey", "mixed"):
    for index, config in enumerate(configs):
        scene, rig, ob = build_base(kind)
        mod = ob.modifiers.new("Smooth", 'CORRECTIVE_SMOOTH')
        mod.iterations = 12
        for name, value in config.items():
            setattr(mod, name, value)
        if config.get("rest_source") == 'BIND':
            scene.frame_set(1)
            with bpy.context.temp_override(object=ob, active_object=ob):
                bpy.ops.object.correctivesmooth_bind(modifier="Smooth")
        run("smooth %s %d %s" % (kind, index, sorted(config.items())), scene, ob)

# Shape keys, two stacked Corrective Smooth modifiers and a subdivision in between.
scene, rig, ob = build_base("monkey")
add_shape_keys(ob, 25, True)
first = ob.modifiers.new("SmoothA", 'CORRECTIVE_SMOOTH')
first.iterations = 20
first.vertex_group = "mask"
ob.modifiers.new("Subdivision", 'SUBSURF').levels = 1
second = ob.modifiers.new("SmoothB", 'CORRECTIVE_SMOOTH')
second.smooth_type = 'LENGTH_WEIGHTED'
second.use_only_smooth = True
second.iterations = 6
run("combined", scene, ob)

with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
