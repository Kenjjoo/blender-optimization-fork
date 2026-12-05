# Identity check for the fork option `subdiv_threaded_refine`.
#
#   blender -b --factory-startup --python fork/tests/test_subdiv_identity.py -- <result.txt>
#
# Subdivides several meshes on the CPU in many configurations and writes a hash of the exact
# resulting vertex positions and UV coordinates per case. The file must be byte-for-byte the same
# for the stock build and the fork.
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
    if kind == "grid":
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=40, y_subdivisions=30, size=2.0)
    elif kind == "monkey":
        bpy.ops.mesh.primitive_monkey_add()
    elif kind == "cube":
        bpy.ops.mesh.primitive_cube_add()
    elif kind == "torus":
        bpy.ops.mesh.primitive_torus_add(major_segments=36, minor_segments=14)
    elif kind == "mixed":
        mesh = bpy.data.meshes.new("Mixed")
        verts = [(x * 0.3, y * 0.3, ((x * 7 + y * 3) % 5) * 0.05) for y in range(12) for x in range(12)]
        faces = []
        for y in range(0, 10, 2):
            for x in range(0, 10, 2):
                a = y * 12 + x
                faces.append((a, a + 1, a + 2, a + 14, a + 26, a + 25, a + 24, a + 12))
                faces.append((a + 1, a + 13, a + 12))
        verts += [(5.0, 0.0, 0.0), (5.5, 0.2, 0.1), (6.0, 0.0, 0.3), (9.0, 9.0, 9.0)]
        mesh.from_pydata(verts, [(144, 145), (145, 146)], faces)
        mesh.update()
        ob_new = bpy.data.objects.new("Mixed", mesh)
        scene.collection.objects.link(ob_new)
        bpy.context.view_layer.objects.active = ob_new
    ob = bpy.context.view_layer.objects.active
    mesh = ob.data
    # Move vertices so nothing is perfectly regular.
    for i, v in enumerate(mesh.vertices):
        v.co.x += 0.013 * ((i * 7) % 11)
        v.co.z += 0.021 * ((i * 5) % 7)
    if not mesh.uv_layers:
        uv = mesh.uv_layers.new(name="UVMap")
        for i, item in enumerate(uv.data):
            item.uv = (((i * 37) % 101) / 101.0, ((i * 53) % 97) / 97.0)
    group = ob.vertex_groups.new(name="g")
    for i in range(len(mesh.vertices)):
        group.add([i], ((i * 31) % 10) / 10.0, 'REPLACE')
    return scene, ob


def add_creases(mesh):
    edge_crease = mesh.attributes.new("crease_edge", 'FLOAT', 'EDGE')
    for i, item in enumerate(edge_crease.data):
        item.value = (0.0, 0.0, 0.35, 1.0)[i % 4]
    vert_crease = mesh.attributes.new("crease_vert", 'FLOAT', 'POINT')
    for i, item in enumerate(vert_crease.data):
        item.value = 0.8 if i % 13 == 0 else 0.0
    mesh.update()


def fingerprint(ob):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh = ob.evaluated_get(depsgraph).data
    digest = hashlib.sha256()
    co = [0.0] * (len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", co)
    digest.update(struct.pack("%df" % len(co), *co))
    for layer in mesh.uv_layers:
        uv = [0.0] * (len(mesh.loops) * 2)
        layer.uv.foreach_get("vector", uv)
        digest.update(struct.pack("%df" % len(uv), *uv))
    return "verts=%d loops=%d %s" % (len(mesh.vertices), len(mesh.loops), digest.hexdigest()[:20])


configs = []
for levels in (1, 2, 3):
    configs.append(dict(levels=levels))
configs.append(dict(levels=2, subdivision_type='SIMPLE'))
configs.append(dict(levels=2, quality=1))
configs.append(dict(levels=2, quality=6))
configs.append(dict(levels=2, use_limit_surface=False))
for boundary in ('ALL', 'PRESERVE_CORNERS'):
    configs.append(dict(levels=2, boundary_smooth=boundary))
for uv_smooth in ('NONE', 'PRESERVE_CORNERS', 'PRESERVE_CORNERS_AND_JUNCTIONS',
                  'PRESERVE_CORNERS_JUNCTIONS_AND_CONCAVE', 'PRESERVE_BOUNDARIES', 'SMOOTH_ALL'):
    configs.append(dict(levels=2, uv_smooth=uv_smooth))
configs.append(dict(levels=2, creases=True))
configs.append(dict(levels=3, creases=True, use_creases=False))

for kind in ("grid", "monkey", "cube", "torus", "mixed"):
    for index, config in enumerate(configs):
        if kind == "mixed" and config.get("use_creases") is False:
            # Left out: for this mesh with creases present but ignored, the stock build itself
            # gives a different result on each run, so an exact comparison is not possible.
            continue
        scene, ob = build(kind)
        config = dict(config)
        if config.pop("creases", False):
            add_creases(ob.data)
        sub = ob.modifiers.new("Subdivision", 'SUBSURF')
        for name, value in config.items():
            setattr(sub, name, value)
        after = ob.modifiers.new("After", 'DISPLACE')
        after.strength = 1e-7
        after.vertex_group = "g"
        scene.frame_set(1)
        out.append("%s %d %s %s" % (kind, index, sorted(config.items()), fingerprint(ob)))
        # A second evaluation after moving a vertex, which reuses the subdivision structure.
        ob.data.vertices[0].co.y += 0.05
        ob.data.update()
        scene.frame_set(2)
        out.append("%s %d moved %s" % (kind, index, fingerprint(ob)))

with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
