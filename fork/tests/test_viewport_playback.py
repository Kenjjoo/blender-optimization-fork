# Plays a synthetic deforming character in a real viewport, for use with the frame timing log.
#
#   set BLENDER_FORK_FRAME_LOG=<log.txt>
#   blender --factory-startup --python fork/tests/test_viewport_playback.py -- <seconds> <subdiv>
#   blender -b --python fork/tests/analyze_frame_log.py -- <log.txt>
#
# The window may be hidden (it still draws), but not minimized (Blender skips drawing then).
# <subdiv> is the level of a Subdivision Surface modifier placed last (0 = none).
#
# Scene: a 150k-vertex grid skinned to two bones, one of which moves. Solid shading.
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
DURATION = float(args[0])
SUBDIV = int(args[1]) if len(args) > 1 else 0
OVERLAYS = (args[2] != "0") if len(args) > 2 else True
MOVING = (args[3] != "0") if len(args) > 3 else True


def override():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return bpy.context.temp_override(window=window, area=area, region=region)


def start():
    scene = bpy.context.scene
    for ob in list(scene.objects):
        bpy.data.objects.remove(ob)
    arm = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(rig)
    with override():
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode='EDIT')
        for i in range(2):
            bone = arm.edit_bones.new("b%d" % i)
            bone.head = (i * 0.5, 0.0, 0.0)
            bone.tail = (i * 0.5, 0.0, 1.0)
        bpy.ops.object.mode_set(mode='OBJECT')
        size = 386 if SUBDIV == 0 else 96
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=size, y_subdivisions=size, size=4.0)
        mesh_ob = bpy.context.active_object
    for name in ("b0", "b1"):
        group = mesh_ob.vertex_groups.new(name=name)
        group.add(range(len(mesh_ob.data.vertices)), 0.5, 'REPLACE')
    mesh_ob.modifiers.new("Armature", 'ARMATURE').object = rig
    if SUBDIV > 0:
        mesh_ob.modifiers.new("Subdivision", 'SUBSURF').levels = SUBDIV

    pbone = rig.pose.bones["b0"]
    pbone.location = (0.0, 0.0, 0.0)
    pbone.keyframe_insert("location", index=2, frame=1)
    pbone.location = (0.0, 0.0, 2.0 if MOVING else 0.0)
    pbone.keyframe_insert("location", index=2, frame=48)

    scene.render.fps = 24
    scene.frame_start = 1
    scene.frame_end = 48
    scene.sync_mode = "NONE"  # Play every frame.
    for area in bpy.context.window_manager.windows[0].screen.areas:
        if area.type == "VIEW_3D":
            area.spaces[0].overlay.show_overlays = OVERLAYS
    with override():
        bpy.ops.screen.animation_play()
    return None


def finish():
    with override():
        bpy.ops.screen.animation_cancel(restore_frame=False)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(start, first_interval=2.0)
bpy.app.timers.register(finish, first_interval=2.0 + DURATION)
