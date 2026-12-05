# Behaviour check for the fork option `eval_mesh_share_idprops`.
#
#   blender -b --factory-startup --python fork/tests/test_eval_mesh_idprops.py -- <result.txt>
#
# The option makes the temporary evaluated copy of a mesh point at the custom properties of its
# source instead of duplicating them. This script exercises the ways those properties can be
# read, copied and released, and writes what it observes to <result.txt>. The file must be the
# same for the stock build, the fork with the option disabled and the fork with it enabled, and
# Blender must exit without a crash or a new "Not freed memory blocks" message.
import sys

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
out = []


class ForkTestItem(bpy.types.PropertyGroup):
    label: bpy.props.StringProperty()
    amount: bpy.props.FloatProperty()


bpy.utils.register_class(ForkTestItem)
bpy.types.Mesh.fork_test_items = bpy.props.CollectionProperty(type=ForkTestItem)
bpy.types.Mesh.fork_test_value = bpy.props.IntProperty(default=3)


def describe(mesh):
    if mesh is None:
        return "None"
    custom = sorted((k, repr(v if not hasattr(v, "to_dict") else v.to_dict())) for k, v in mesh.items())
    items = [(i.label, round(i.amount, 4)) for i in mesh.fork_test_items]
    return "custom=%s items=%d first=%s value=%d" % (
        custom, len(items), items[:2], mesh.fork_test_value)


def rec(label, ob):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    ob_eval = ob.evaluated_get(depsgraph)
    out.append("%s f=%d orig[%s] eval[%s] same_datablock=%s" % (
        label, bpy.context.scene.frame_current, describe(ob.data), describe(ob_eval.data),
        ob_eval.data == ob.data))


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    arm = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    bone = arm.edit_bones.new("b0")
    bone.head = (0.0, 0.0, 0.0)
    bone.tail = (0.0, 0.0, 1.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    rig.pose.bones["b0"].location = (0.0, 0.0, 0.0)
    rig.pose.bones["b0"].keyframe_insert("location", index=0, frame=1)
    rig.pose.bones["b0"].location = (1.0, 0.0, 0.0)
    rig.pose.bones["b0"].keyframe_insert("location", index=0, frame=20)

    bpy.ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=8)
    ob = bpy.context.active_object
    mesh = ob.data
    mesh["text"] = "hello"
    mesh["number"] = 1.5
    mesh["group"] = {"a": 1, "b": [1.0, 2.0, 3.0]}
    for i in range(50):
        item = mesh.fork_test_items.add()
        item.label = "item%d" % i
        item.amount = i * 0.5
    ob.vertex_groups.new(name="b0").add(range(len(mesh.vertices)), 1.0, 'REPLACE')
    ob.modifiers.new("Armature", 'ARMATURE').object = rig
    return scene, rig, ob


# 1. Read the properties of the evaluated mesh while the animation plays.
scene, rig, ob = build()
for frame in (1, 2, 3, 10):
    scene.frame_set(frame)
    rec("S1-play", ob)

# 2. Change properties of the original mesh, with and without an explicit update.
ob.data["number"] = 2.5
ob.data.fork_test_items[0].label = "changed"
ob.data.fork_test_value = 9
ob.data.update_tag()
bpy.context.view_layer.update()
rec("S2-changed", ob)
ob.data["new_key"] = "added"
del ob.data["text"]
ob.data.update_tag()
scene.frame_set(11)
rec("S2-added-removed", ob)

# 3. Copies made from the evaluated object.
depsgraph = bpy.context.evaluated_depsgraph_get()
ob_eval = ob.evaluated_get(depsgraph)
temp = ob_eval.to_mesh()
out.append("S3-to_mesh [%s] verts=%d" % (describe(temp), len(temp.vertices)))
ob_eval.to_mesh_clear()
new_mesh = bpy.data.meshes.new_from_object(ob_eval)
out.append("S3-new_from_object [%s]" % describe(new_mesh))
copy_mesh = ob_eval.data.copy()
out.append("S3-eval-data-copy [%s]" % describe(copy_mesh))
scene.frame_set(12)  # The evaluated mesh the copies came from is released here.
out.append("S3-after-next-frame new[%s] copy[%s]" % (describe(new_mesh), describe(copy_mesh)))
bpy.data.meshes.remove(new_mesh)
bpy.data.meshes.remove(copy_mesh)

# 4. Stack changes: a constructive modifier, hiding the deform modifier, removing all modifiers.
sub = ob.modifiers.new("Subdivision", 'SUBSURF')
scene.frame_set(13)
rec("S4-subsurf", ob)
ob.modifiers["Armature"].show_viewport = False
scene.frame_set(14)
rec("S4-armature-hidden", ob)
ob.modifiers["Armature"].show_viewport = True
ob.modifiers.remove(sub)
scene.frame_set(15)
rec("S4-armature-only", ob)

# 5. Edit mode round trip, and a property change made in edit mode.
bpy.context.view_layer.objects.active = ob
bpy.ops.object.mode_set(mode='EDIT')
ob.data["number"] = 7.0
bpy.ops.object.mode_set(mode='OBJECT')
scene.frame_set(16)
rec("S5-after-edit-mode", ob)

# 6. A second object using the same mesh, then deleting the first object.
ob2 = bpy.data.objects.new("Second", ob.data)
scene.collection.objects.link(ob2)
ob2.modifiers.new("Armature", 'ARMATURE').object = rig
scene.frame_set(17)
rec("S6-shared-first", ob)
rec("S6-shared-second", ob2)
bpy.data.objects.remove(ob)
scene.frame_set(18)
rec("S6-after-delete", ob2)

# 7. Apply the modifier, which turns the evaluated result into the object's own mesh.
bpy.context.view_layer.objects.active = ob2
ob2.select_set(True)
bpy.ops.object.modifier_apply(modifier="Armature")
scene.frame_set(19)
rec("S7-applied", ob2)

# 8. Replace the mesh of the object, remove the old mesh, keep stepping frames.
old_mesh = ob2.data
other = bpy.data.meshes.new("Other")
other.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
other["only_here"] = 4
ob2.data = other
ob2.vertex_groups.new(name="b0").add(range(3), 1.0, 'REPLACE')
ob2.modifiers.new("Armature", 'ARMATURE').object = rig
bpy.data.meshes.remove(old_mesh)
for frame in (20, 21, 22):
    scene.frame_set(frame)
    rec("S8-replaced", ob2)

# 9. Many frames, then drop everything.
for frame in range(23, 123):
    scene.frame_set(frame)
rec("S9-many-frames", ob2)
bpy.ops.wm.read_factory_settings(use_empty=True)
out.append("S9-reset-ok")

with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
