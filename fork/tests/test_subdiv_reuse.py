# Behaviour check for the fork option `subdiv_reuse_structure`.
#
#   blender -b --factory-startup --python fork/tests/test_subdiv_reuse.py -- <result.txt>
#
# With the option on, a Subdivision Surface modifier that runs on the CPU keeps its previous
# result and, when the mesh it is given differs only in vertex positions, reuses everything but
# the positions. This script animates meshes over several frames (so the reuse takes effect) and
# changes, one thing at a time, every kind of data the reused part depends on. After each
# evaluation it writes a hash of the complete evaluated mesh: positions, edges, faces, UV maps,
# vertex groups, colours, materials, creases and custom attributes. The file must be
# byte-for-byte the same for the stock build and the fork.
#
# A modifier is placed after the Subdivision Surface, because Blender only subdivides on the CPU
# when Subdivision is not the last modifier.
import hashlib
import struct
import sys

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
out = []


def build(kind):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    if kind == "monkey":
        bpy.ops.mesh.primitive_monkey_add()
    elif kind == "grid":
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=24, y_subdivisions=18, size=2.0)
    elif kind == "mixed":
        mesh = bpy.data.meshes.new("Mixed")
        verts = [(x * 0.3, y * 0.3, ((x * 7 + y * 3) % 5) * 0.05) for y in range(12) for x in range(12)]
        faces = []
        for y in range(0, 10, 2):
            for x in range(0, 10, 2):
                a = y * 12 + x
                faces.append((a, a + 1, a + 2, a + 14, a + 26, a + 25, a + 24, a + 12))
                faces.append((a + 1, a + 13, a + 12))
        # Two loose edges that do not touch, and one loose vertex. (Loose edges that share a
        # vertex are left out: the stock build computes that vertex from two threads at once and
        # its result is not reproducible.)
        verts += [(5.0, 0.0, 0.0), (5.5, 0.2, 0.1), (6.0, 0.0, 0.3), (6.5, 0.3, 0.2), (9.0, 9.0, 9.0)]
        mesh.from_pydata(verts, [(144, 145), (146, 147)], faces)
        mesh.update()
        ob_new = bpy.data.objects.new("Mixed", mesh)
        scene.collection.objects.link(ob_new)
        bpy.context.view_layer.objects.active = ob_new
    ob = bpy.context.view_layer.objects.active
    mesh = ob.data
    for i, v in enumerate(mesh.vertices):
        v.co.x += 0.013 * ((i * 7) % 11)
        v.co.z += 0.021 * ((i * 5) % 7)
    if not mesh.uv_layers:
        mesh.uv_layers.new(name="UVMap")
    for i, item in enumerate(mesh.uv_layers[0].data):
        item.uv = (((i * 37) % 101) / 101.0, ((i * 53) % 97) / 97.0)
    for name in ("a", "b", "c"):
        ob.vertex_groups.new(name=name)
    for i in range(len(mesh.vertices)):
        ob.vertex_groups["a"].add([i], ((i * 31) % 10) / 10.0, 'REPLACE')
        if i % 3:
            ob.vertex_groups["b"].add([i], ((i * 17) % 7) / 7.0, 'REPLACE')
    colour = mesh.color_attributes.new("Col", 'BYTE_COLOR', 'CORNER')
    for i, item in enumerate(colour.data):
        item.color = (((i * 13) % 9) / 9.0, ((i * 7) % 5) / 5.0, 0.5, 1.0)
    custom = mesh.attributes.new("custom_point", 'FLOAT', 'POINT')
    for i, item in enumerate(custom.data):
        item.value = (i * 11) % 23
    face_attr = mesh.attributes.new("custom_face", 'INT', 'FACE')
    for i, item in enumerate(face_attr.data):
        item.value = i % 4
    for index in range(3):
        mesh.materials.append(bpy.data.materials.new("M%d" % index))
    for i, face in enumerate(mesh.polygons):
        face.material_index = i % 2
    # Shape keys move the vertices from frame to frame, the way animation does.
    ob.shape_key_add(name="Basis")
    key = ob.shape_key_add(name="Move")
    for i, point in enumerate(key.data):
        point.co.y += 0.1 * ((i * 3) % 4)
        point.co.z += 0.05 * ((i * 5) % 3)
    key.value = 0.0
    key.keyframe_insert("value", frame=1)
    key.value = 1.0
    key.keyframe_insert("value", frame=100)
    sub = ob.modifiers.new("Subdivision", 'SUBSURF')
    sub.levels = 2
    after = ob.modifiers.new("After", 'DISPLACE')
    after.strength = 0.01
    after.vertex_group = "a"
    return scene, ob


def floats(digest, collection, attribute, size):
    values = [0.0] * (len(collection) * size)
    collection.foreach_get(attribute, values)
    digest.update(struct.pack("%df" % len(values), *values))


def ints(digest, collection, attribute, size=1):
    values = [0] * (len(collection) * size)
    collection.foreach_get(attribute, values)
    digest.update(struct.pack("%di" % len(values), *values))


def fingerprint(ob):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    ob_eval = ob.evaluated_get(depsgraph)
    mesh = ob_eval.data
    digest = hashlib.sha256()
    floats(digest, mesh.vertices, "co", 3)
    ints(digest, mesh.edges, "vertices", 2)
    ints(digest, mesh.loops, "vertex_index")
    ints(digest, mesh.loops, "edge_index")
    ints(digest, mesh.polygons, "loop_start")
    ints(digest, mesh.polygons, "material_index")
    for layer in mesh.uv_layers:
        digest.update(layer.name.encode())
        floats(digest, layer.uv, "vector", 2)
    for attribute in mesh.attributes:
        digest.update(("%s %s %s" % (attribute.name, attribute.domain, attribute.data_type)).encode())
        if attribute.data_type == 'FLOAT':
            floats(digest, attribute.data, "value", 1)
        elif attribute.data_type in {'INT', 'BOOLEAN'}:
            ints(digest, attribute.data, "value")
        elif attribute.data_type in {'BYTE_COLOR', 'FLOAT_COLOR'}:
            floats(digest, attribute.data, "color", 4)
        elif attribute.data_type == 'FLOAT_VECTOR':
            floats(digest, attribute.data, "vector", 3)
        elif attribute.data_type == 'FLOAT2':
            floats(digest, attribute.data, "vector", 2)
    weights = []
    for v in mesh.vertices:
        weights.append(float(len(v.groups)))
        for element in v.groups:
            weights.append(float(element.group))
            weights.append(element.weight)
    digest.update(struct.pack("%df" % len(weights), *weights))
    digest.update((",".join(group.name for group in ob_eval.vertex_groups)).encode())
    digest.update((",".join(m.name if m else "-" for m in mesh.materials)).encode())
    return "verts=%d edges=%d loops=%d faces=%d %s" % (
        len(mesh.vertices), len(mesh.edges), len(mesh.loops), len(mesh.polygons),
        digest.hexdigest()[:24])


frame = [1]


def play(scene, ob, label, count=4):
    for i in range(count):
        frame[0] += 2
        scene.frame_set(frame[0])
        out.append("%s f=%d %s" % (label, frame[0], fingerprint(ob)))


for kind in ("monkey", "grid", "mixed"):
    scene, ob = build(kind)
    mesh = ob.data
    sub = ob.modifiers["Subdivision"]
    frame[0] = 1
    tag = kind + " "
    play(scene, ob, tag + "01 animated", 6)

    for i, item in enumerate(mesh.uv_layers[0].data):
        if i % 5 == 0:
            item.uv = (0.25, 0.75)
    mesh.update()
    play(scene, ob, tag + "02 uv edited")

    second_uv = mesh.uv_layers.new(name="Second")
    for i, item in enumerate(second_uv.data):
        item.uv = ((i % 7) / 7.0, (i % 3) / 3.0)
    play(scene, ob, tag + "03 uv map added")
    mesh.uv_layers.remove(mesh.uv_layers["Second"])
    play(scene, ob, tag + "04 uv map removed")

    for i in range(0, len(mesh.vertices), 4):
        ob.vertex_groups["a"].add([i], 0.33, 'REPLACE')
    play(scene, ob, tag + "05 weights edited")
    ob.vertex_groups["c"].add(list(range(0, len(mesh.vertices), 2)), 0.8, 'REPLACE')
    play(scene, ob, tag + "06 weights added to empty group")
    ob.vertex_groups.remove(ob.vertex_groups["b"])
    play(scene, ob, tag + "07 group removed")
    ob.vertex_groups["c"].name = "renamed"
    play(scene, ob, tag + "08 group renamed")

    for i, item in enumerate(mesh.color_attributes["Col"].data):
        if i % 3 == 0:
            item.color = (1.0, 0.0, 0.0, 1.0)
    mesh.update()
    play(scene, ob, tag + "09 colours edited")

    for i, item in enumerate(mesh.attributes["custom_point"].data):
        item.value = (i * 5) % 13
    mesh.update()
    play(scene, ob, tag + "10 point attribute edited")
    for i, item in enumerate(mesh.attributes["custom_face"].data):
        item.value = (i + 1) % 3
    mesh.update()
    play(scene, ob, tag + "11 face attribute edited")
    mesh.attributes.new("extra_edge", 'FLOAT', 'EDGE')
    play(scene, ob, tag + "12 edge attribute added")

    for i, face in enumerate(mesh.polygons):
        face.material_index = (i + 1) % 3
    mesh.update()
    play(scene, ob, tag + "13 material indices edited")
    mesh.materials[1] = bpy.data.materials.new("Replaced")
    play(scene, ob, tag + "14 material replaced")
    for i, face in enumerate(mesh.polygons):
        face.use_smooth = (i % 2 == 0)
    mesh.update()
    play(scene, ob, tag + "15 smooth flags edited")

    # A second Subdivision in front of the first. Only for the all-quad mesh: for meshes with
    # triangles or n-gons the stock build itself gives a different result for two Subdivision
    # modifiers on each run, so there is nothing exact to compare against.
    if kind == "grid":
        second = ob.modifiers.new("Subdivision2", 'SUBSURF')
        second.levels = 1
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.modifier_move_to_index(modifier="Subdivision2", index=0)
        play(scene, ob, tag + "15b two subdivisions")
        ob.modifiers.remove(second)
        play(scene, ob, tag + "15c one subdivision again")

    crease = mesh.attributes.new("crease_edge", 'FLOAT', 'EDGE')
    for i, item in enumerate(crease.data):
        item.value = 1.0 if i % 6 == 0 else 0.0
    mesh.update()
    play(scene, ob, tag + "16 creases added")
    for i, item in enumerate(mesh.attributes["crease_edge"].data):
        item.value = 0.4 if i % 4 == 0 else 0.0
    mesh.update()
    play(scene, ob, tag + "17 creases edited")

    sub.levels = 1
    play(scene, ob, tag + "18 level 1")
    sub.levels = 2
    play(scene, ob, tag + "19 level 2")
    sub.uv_smooth = 'NONE'
    play(scene, ob, tag + "20 uv smooth none")
    sub.uv_smooth = 'PRESERVE_BOUNDARIES'
    sub.boundary_smooth = 'PRESERVE_CORNERS'
    play(scene, ob, tag + "21 boundary keep corners")
    sub.subdivision_type = 'SIMPLE'
    play(scene, ob, tag + "22 simple")
    sub.subdivision_type = 'CATMULL_CLARK'
    sub.show_only_control_edges = not sub.show_only_control_edges
    play(scene, ob, tag + "23 optimal display toggled")
    sub.use_limit_surface = False
    play(scene, ob, tag + "24 limit surface off")
    sub.use_limit_surface = True

    # A modifier before the Subdivision that changes vertex weights on every evaluation.
    mix = ob.modifiers.new("WeightMix", 'VERTEX_WEIGHT_MIX')
    mix.vertex_group_a = "a"
    mix.vertex_group_b = "renamed"
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.modifier_move_to_index(modifier="WeightMix", index=0)
    play(scene, ob, tag + "25 weight mix before")
    mix.mix_mode = 'ADD'
    play(scene, ob, tag + "26 weight mix mode changed")

    # A modifier before the Subdivision that changes the faces.
    tri = ob.modifiers.new("Triangulate", 'TRIANGULATE')
    bpy.ops.object.modifier_move_to_index(modifier="Triangulate", index=0)
    play(scene, ob, tag + "27 triangulate before")
    ob.modifiers.remove(tri)
    play(scene, ob, tag + "28 triangulate removed")

    # Base mesh edited (positions only), then topology changed.
    for v in mesh.vertices[:20]:
        v.co.x *= 1.1
    mesh.update()
    play(scene, ob, tag + "30 base positions edited")
    sub.show_viewport = False
    play(scene, ob, tag + "31 subdivision hidden", 2)
    sub.show_viewport = True
    play(scene, ob, tag + "32 subdivision shown")
    play(scene, ob, tag + "33 steady", 8)

with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
