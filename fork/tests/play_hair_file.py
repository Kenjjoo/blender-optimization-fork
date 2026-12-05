# Plays a character file that has no animation of its own in the viewport, by animating a few
# bones in memory, then quits without saving. For use with the frame timing log.
#
#   set BLENDER_FORK_FRAME_LOG=<log.txt>
#   blender --factory-startup --disable-autoexec <file.blend> \
#       --python fork/tests/play_hair_file.py -- <warmup_seconds> <play_seconds> <info.txt>
#   blender -b --python fork/tests/analyze_frame_log.py -- <log.txt>
#
# Every armature gets keyframes on up to twelve bones, so the pose changes on every frame the
# way it does in a real animation. Playback is set to "Play Every Frame", so the measured frame
# rate is what the machine can do, not what it skips. Nothing is saved.
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
WARMUP = float(args[0])
DURATION = float(args[1])
info_path = args[2]


def override():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return bpy.context.temp_override(window=window, area=area, region=region)


def start():
    scene = bpy.context.scene
    scene.sync_mode = 'NONE'
    scene.frame_start = 1
    scene.frame_end = 120
    animated = 0
    for ob in scene.objects:
        if ob.type != 'ARMATURE' or not ob.pose:
            continue
        bones = list(ob.pose.bones)
        step = max(1, len(bones) // 12)
        for index, bone in enumerate(bones[::step][:12]):
            bone.rotation_mode = 'XYZ'
            for frame, angle in ((1, 0.0), (60, 0.25 + 0.02 * index), (120, 0.0)):
                bone.rotation_euler = (angle, 0.0, angle * 0.5)
                bone.keyframe_insert("rotation_euler", frame=frame)
            animated += 1
    scene.frame_set(1)
    window = bpy.context.window_manager.windows[0]
    hair = sum(len(ob.particle_systems) for ob in scene.objects)
    lines = ["windows=%d sync_mode=%s fps=%d animated_bones=%d hair_systems=%d" % (
        len(bpy.context.window_manager.windows), scene.sync_mode, scene.render.fps, animated, hair)]
    for area in window.screen.areas:
        line = "area %s %dx%d" % (area.type, area.width, area.height)
        if area.type == 'VIEW_3D':
            space = area.spaces[0]
            line += " shading=%s overlays=%s" % (space.shading.type, space.overlay.show_overlays)
        lines.append(line)
    with open(info_path, "w") as f:
        f.write("\n".join(lines) + "\n")
    with override():
        bpy.ops.screen.animation_play()
    return None


def finish():
    with override():
        bpy.ops.screen.animation_cancel(restore_frame=True)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(start, first_interval=WARMUP)
bpy.app.timers.register(finish, first_interval=WARMUP + DURATION)
