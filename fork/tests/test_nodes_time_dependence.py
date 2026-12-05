# Behaviour check and benchmark for the fork option `nodes_animation_not_time_dependent`.
#
#   blender -b --factory-startup --python fork/tests/test_nodes_time_dependence.py -- <result.txt>
#
# A mesh with a Geometry Nodes modifier whose node group has a driver on a node input. The driver
# does not depend on time. Stock Blender re-evaluates the modifier on every frame anyway.
#
# The "values" lines must be identical for stock, option off and option on. The "bench" line
# shows the per-frame cost.
import hashlib
import struct
import sys
import time

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
out = []


def build(animated_socket):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    ctrl = bpy.data.objects.new("Ctrl", None)
    scene.collection.objects.link(ctrl)
    ctrl["amount"] = 0.5

    bpy.ops.mesh.primitive_grid_add(x_subdivisions=64, y_subdivisions=64, size=2.0)
    ob = bpy.context.active_object

    tree = bpy.data.node_groups.new("Group", 'GeometryNodeTree')
    tree.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    tree.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    n_in = tree.nodes.new("NodeGroupInput")
    n_out = tree.nodes.new("NodeGroupOutput")
    n_sub = tree.nodes.new("GeometryNodeSubdivideMesh")
    n_sub.inputs["Level"].default_value = 3
    n_pos = tree.nodes.new("GeometryNodeSetPosition")
    n_vec = tree.nodes.new("ShaderNodeCombineXYZ")
    tree.links.new(n_in.outputs[0], n_sub.inputs["Mesh"])
    tree.links.new(n_sub.outputs["Mesh"], n_pos.inputs["Geometry"])
    tree.links.new(n_vec.outputs[0], n_pos.inputs["Offset"])
    tree.links.new(n_pos.outputs["Geometry"], n_out.inputs[0])

    # Driver on a node input, reading a custom property. Not time dependent.
    drv = n_vec.inputs["Z"].driver_add("default_value").driver
    drv.type = 'SCRIPTED'
    var = drv.variables.new()
    var.name = "var"
    var.type = 'SINGLE_PROP'
    var.targets[0].id = ctrl
    var.targets[0].data_path = '["amount"]'
    drv.expression = "var * 2"

    if animated_socket:
        # Additionally key-frame another node input: the modifier must follow it every frame.
        n_vec.inputs["X"].default_value = 0.0
        n_vec.inputs["X"].keyframe_insert("default_value", frame=1)
        n_vec.inputs["X"].default_value = 5.0
        n_vec.inputs["X"].keyframe_insert("default_value", frame=100)

    mod = ob.modifiers.new("Nodes", 'NODES')
    mod.node_group = tree
    return scene, ctrl, ob


def geometry_hash(ob):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh = ob.evaluated_get(depsgraph).data
    digest = hashlib.sha256()
    co = [0.0] * (len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", co)
    digest.update(struct.pack("%df" % len(co), *co))
    return "verts=%d sha=%s" % (len(mesh.vertices), digest.hexdigest()[:16])


for animated_socket in (False, True):
    scene, ctrl, ob = build(animated_socket)
    label = "driver+keys" if animated_socket else "driver-only"
    for frame in (1, 2, 3):
        scene.frame_set(frame)
        out.append("values %s f=%d %s" % (label, frame, geometry_hash(ob)))
    ctrl["amount"] = 1.25  # Change the driver input without a frame change.
    ctrl.update_tag()
    bpy.context.view_layer.update()
    out.append("values %s after-prop-change %s" % (label, geometry_hash(ob)))
    for frame in (4, 50):
        scene.frame_set(frame)
        out.append("values %s f=%d %s" % (label, frame, geometry_hash(ob)))
    ctrl["amount"] = 2.0  # Change it again, picked up by the next frame change.
    ctrl.update_tag()
    for frame in (51, 52):
        scene.frame_set(frame)
        out.append("values %s f=%d %s" % (label, frame, geometry_hash(ob)))

    bpy.context.evaluated_depsgraph_get()
    samples = []
    for frame in range(60, 160):
        t0 = time.perf_counter()
        scene.frame_set(frame)
        samples.append(time.perf_counter() - t0)
    samples.sort()
    out.append("bench %s median_ms_per_frame=%.3f" % (label, samples[len(samples) // 2] * 1000.0))

with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
