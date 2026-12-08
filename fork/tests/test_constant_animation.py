# Behaviour check for the fork option `skip_constant_animation`.
#
#   blender -b --factory-startup --python fork/tests/test_constant_animation.py -- <result.txt>
#
# Runs a list of scenarios and writes every observed value to <result.txt>. The file must be
# byte-for-byte the same for the stock build, the fork with the option disabled and the fork with
# the option enabled. Compare the three files; there is no built-in pass/fail.
import sys

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
out = []


def fmt(values):
    return " ".join(float(v).hex() for v in values)


def new_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def make_rig(scene, bones=4):
    arm = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    for i in range(bones):
        bone = arm.edit_bones.new("b%d" % i)
        bone.head = (i, 0.0, 0.0)
        bone.tail = (i, 0.0, 1.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    return rig


def key_bone(rig, name, v_start, v_end, f_start=1, f_end=100, interpolation=None):
    pbone = rig.pose.bones[name]
    pbone.location = (v_start, 0.0, 0.0)
    pbone.keyframe_insert("location", index=0, frame=f_start)
    pbone.location = (v_end, 0.0, 0.0)
    pbone.keyframe_insert("location", index=0, frame=f_end)
    if interpolation is not None:
        for fcu in fcurves_of(rig):
            for kp in fcu.keyframe_points:
                kp.interpolation = interpolation
            fcu.update()


def fcurves_of(ob):
    action = ob.animation_data.action
    slot = ob.animation_data.action_slot
    result = []
    for layer in action.layers:
        for strip in layer.strips:
            bag = strip.channelbag(slot)
            if bag is not None:
                result.extend(bag.fcurves)
    return result


def rec_rig(label, rig):
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    rig_eval = rig.evaluated_get(depsgraph)
    for pbone, pbone_eval in zip(rig.pose.bones, rig_eval.pose.bones):
        out.append("%s f=%d %s orig=%s eval=%s mat=%s" % (
            label, scene.frame_current, pbone.name, fmt(pbone.location), fmt(pbone_eval.location),
            fmt(pbone_eval.matrix.translation)))


def rec_ob(label, ob):
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    ob_eval = ob.evaluated_get(depsgraph)
    out.append("%s f=%d %s orig=%s eval=%s world=%s" % (
        label, scene.frame_current, ob.name, fmt(ob.location), fmt(ob_eval.location),
        fmt(ob_eval.matrix_world.translation)))


def play(label, rec, target, frames):
    scene = bpy.context.scene
    for frame in frames:
        scene.frame_set(frame)
        rec(label, target)


# S1: constant action, then a manual change without a key. Stock snaps back on frame change.
scene = new_scene()
rig = make_rig(scene)
key_bone(rig, "b0", 0.0, 0.0)
play("S1a", rec_rig, rig, (1, 2, 3))
rig.pose.bones["b0"].location[0] = 5.0
bpy.context.view_layer.update()
rec_rig("S1b-edited", rig)
play("S1c", rec_rig, rig, (4, 5, 6))
rig.pose.bones["b0"].location[0] = 7.0  # No explicit view layer update this time.
play("S1d", rec_rig, rig, (7, 8))

# S2: edit a key so the action is no longer constant, then make it constant again.
fcu = fcurves_of(rig)[0]
fcu.keyframe_points[1].co[1] = 2.0
fcu.keyframe_points[1].handle_left[1] = 2.0
fcu.keyframe_points[1].handle_right[1] = 2.0
fcu.update()
play("S2a-moving", rec_rig, rig, (9, 50, 90, 100, 120))
fcu.keyframe_points[1].co[1] = 0.0
fcu.keyframe_points[1].handle_left[1] = 0.0
fcu.keyframe_points[1].handle_right[1] = 0.0
fcu.update()
play("S2b-constant-again", rec_rig, rig, (10, 60, 110))

# S3: insert a new key with a different value on a constant curve.
scene.frame_set(40)
rig.pose.bones["b0"].location[0] = 3.0
rig.pose.bones["b0"].keyframe_insert("location", index=0, frame=40)
play("S3-new-key", rec_rig, rig, (20, 40, 70))

# S4: constant action plus a time-dependent driver on another bone of the same rig.
scene = new_scene()
rig = make_rig(scene)
key_bone(rig, "b0", 1.5, 1.5)
drv = rig.pose.bones["b1"].driver_add("location", 0).driver
drv.type = 'SCRIPTED'
drv.expression = "frame * 0.1"
drv2 = rig.pose.bones["b2"].driver_add("location", 0).driver
drv2.type = 'SCRIPTED'
var = drv2.variables.new()
var.name = "var"
var.type = 'TRANSFORMS'
var.targets[0].id = rig
var.targets[0].bone_target = "b0"
var.targets[0].transform_type = 'LOC_X'
var.targets[0].transform_space = 'LOCAL_SPACE'
drv2.expression = "var * 2"
play("S4-drivers", rec_rig, rig, (1, 2, 3, 10))

# S5: equal keys with elastic interpolation: not constant in between.
scene = new_scene()
rig = make_rig(scene)
key_bone(rig, "b0", 1.0, 1.0, interpolation='ELASTIC')
for kp in fcurves_of(rig)[0].keyframe_points:
    kp.amplitude = 2.0
    kp.period = 5.0
fcurves_of(rig)[0].update()
play("S5-elastic", rec_rig, rig, (1, 10, 25, 50, 99))

# S6: equal keys but non-flat Bezier handles.
scene = new_scene()
rig = make_rig(scene)
key_bone(rig, "b0", 1.0, 1.0, interpolation='BEZIER')
fcu = fcurves_of(rig)[0]
fcu.keyframe_points[0].handle_right_type = 'FREE'
fcu.keyframe_points[0].handle_right[1] = 4.0
play("S6-handles", rec_rig, rig, (1, 10, 25, 50, 99))

# S7: constant action with a cyclic/noise modifier on the curve.
scene = new_scene()
rig = make_rig(scene)
key_bone(rig, "b0", 1.0, 1.0)
mod = fcurves_of(rig)[0].modifiers.new('NOISE')
mod.strength = 3.0
play("S7-fmodifier", rec_rig, rig, (1, 10, 25, 50))

# S8: constant action used in an NLA strip that only covers some frames.
scene = new_scene()
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.active_object
cube.location = (3.0, 0.0, 0.0)
cube.keyframe_insert("location", index=0, frame=1)
cube.keyframe_insert("location", index=0, frame=100)
action = cube.animation_data.action
slot = cube.animation_data.action_slot
cube.animation_data.action = None
track = cube.animation_data.nla_tracks.new()
strip = track.strips.new("Strip", 10, action)
strip.action_slot = slot
strip.action_frame_start = 1
strip.action_frame_end = 10
strip.frame_end = 20
strip.extrapolation = 'NOTHING'
strip.use_animated_influence = True
strip.influence = 0.0
strip.keyframe_insert("influence", frame=10)
strip.influence = 1.0
strip.keyframe_insert("influence", frame=20)
cube.location = (0.0, 0.0, 0.0)
play("S8-nla", rec_ob, cube, (5, 10, 12, 15, 20, 25, 30))

# S9: a frame-change handler that overwrites the animated property every frame.
scene = new_scene()
rig = make_rig(scene)
key_bone(rig, "b0", 0.5, 0.5)


def handler(scene, *_):
    bpy.data.objects["Rig"].pose.bones["b0"].location[0] = 9.0


bpy.app.handlers.frame_change_pre.append(handler)
play("S9-handler-pre", rec_rig, rig, (1, 2, 3))
bpy.app.handlers.frame_change_pre.clear()
play("S9-after-handler", rec_rig, rig, (4, 5))

# S10: two objects sharing one constant action; then the object-level property is changed.
scene = new_scene()
bpy.ops.mesh.primitive_cube_add()
a = bpy.context.active_object
a.location = (2.0, 0.0, 0.0)
a.keyframe_insert("location", index=0, frame=1)
a.keyframe_insert("location", index=0, frame=50)
play("S10a", rec_ob, a, (1, 2))
a.location[0] = 8.0
play("S10b", rec_ob, a, (3, 4))
a.location[1] = 6.0  # Not animated: must stay.
play("S10c", rec_ob, a, (5, 6))

# S11 to S15 (from the code review, work log entry 23): a change that tags only the Action,
# followed directly by a frame change with no evaluation in between.

def two_actions():
    """An object with a constant action assigned, and a second, changing action kept aside."""
    scene = new_scene()
    bpy.ops.mesh.primitive_cube_add()
    ob = bpy.context.active_object
    ob.location = (2.0, 0.0, 0.0)
    ob.keyframe_insert("location", index=0, frame=1)
    ob.keyframe_insert("location", index=0, frame=50)
    constant = ob.animation_data.action
    slot = ob.animation_data.action_slot
    changing = constant.copy()
    for layer in changing.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fcu in bag.fcurves:
                    fcu.keyframe_points[0].co.y = 0.0
                    fcu.keyframe_points[-1].co.y = 49.0
                    for kp in fcu.keyframe_points:
                        kp.interpolation = 'LINEAR'
                    fcu.update()
    ob.animation_data.action = constant
    ob.animation_data.action_slot = slot
    return ob, constant, changing


# S11: assign a changing action in place of the constant one, then change the frame at once.
ob, constant, changing = two_actions()
play("S11a", rec_ob, ob, (1, 2, 3))
ob.animation_data.action = changing
if ob.animation_data.action_slot is None and changing.slots:
    ob.animation_data.action_slot = changing.slots[0]
play("S11b", rec_ob, ob, (10, 11, 12))
ob.animation_data.action = constant
if ob.animation_data.action_slot is None and constant.slots:
    ob.animation_data.action_slot = constant.slots[0]
play("S11c", rec_ob, ob, (20, 21))

# S12: mute and unmute the only curve of a changing action, and of a constant one.
ob, constant, changing = two_actions()
ob.animation_data.action = changing
if ob.animation_data.action_slot is None and changing.slots:
    ob.animation_data.action_slot = changing.slots[0]
play("S12a", rec_ob, ob, (5, 6))
for fcu in fcurves_of(ob):
    fcu.mute = True
play("S12b-muted", rec_ob, ob, (7, 8))
for fcu in fcurves_of(ob):
    fcu.mute = False
play("S12c-unmuted", rec_ob, ob, (9, 10))

# S13: make a constant curve change by moving a key, change the frame at once, repeatedly.
ob, constant, changing = two_actions()
play("S13a", rec_ob, ob, (1, 2))
for value in (5.0, 2.0, 7.0):
    for fcu in fcurves_of(ob):
        fcu.keyframe_points[-1].co.y = value
        fcu.update()
    play("S13b-%g" % value, rec_ob, ob, (bpy.context.scene.frame_current + 1,
                                        bpy.context.scene.frame_current + 2))

# S14: add and remove a curve modifier on a constant curve.
ob, constant, changing = two_actions()
play("S14a", rec_ob, ob, (1, 2))
for fcu in fcurves_of(ob):
    modifier = fcu.modifiers.new('NOISE')
    modifier.strength = 3.0
play("S14b-noise", rec_ob, ob, (3, 4, 5))
for fcu in fcurves_of(ob):
    fcu.modifiers.remove(fcu.modifiers[0])
play("S14c-removed", rec_ob, ob, (6, 7))

# S15: the same action on two objects; one of them is switched to the changing action.
ob, constant, changing = two_actions()
bpy.ops.mesh.primitive_cube_add()
other = bpy.context.active_object
other.animation_data_create()
other.animation_data.action = constant
other.animation_data.action_slot = ob.animation_data.action_slot
play("S15a", rec_ob, ob, (1, 2))
rec_ob("S15a-other", other)
other.animation_data.action = changing
if other.animation_data.action_slot is None and changing.slots:
    other.animation_data.action_slot = changing.slots[0]
for frame in (10, 11, 12):
    bpy.context.scene.frame_set(frame)
    rec_ob("S15b", ob)
    rec_ob("S15b-other", other)

with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
