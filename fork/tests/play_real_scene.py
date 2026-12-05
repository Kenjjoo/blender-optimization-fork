# Plays the animation of an opened .blend file in its own viewport for a while, then quits
# without saving. For use with the frame timing log.
#
#   set BLENDER_FORK_FRAME_LOG=<log.txt>
#   blender --enable-autoexec <file.blend> --python fork/tests/play_real_scene.py -- \
#       <warmup_seconds> <play_seconds> <info.txt>
#   blender -b --python fork/tests/analyze_frame_log.py -- <log.txt>
#
# The window may be hidden (it still draws), but not minimized. Nothing is saved.
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
WARMUP = float(args[0])
DURATION = float(args[1])
info_path = args[2]
NO_HANDLERS = len(args) > 3 and args[3] == "nohandlers"
# "without=<text>" removes only the frame handlers whose module name contains <text>.
WITHOUT = args[3][len("without="):] if len(args) > 3 and args[3].startswith("without=") else ""
# "disable=<module>" disables one add-on for this run only. Preferences are not saved.
DISABLE = args[3][len("disable="):] if len(args) > 3 and args[3].startswith("disable=") else ""
if DISABLE:
    import addon_utils
    bpy.context.preferences.use_preferences_save = False
    try:
        addon_utils.disable(DISABLE, default_set=False)
        disable_result = "disabled"
    except Exception as ex:
        disable_result = "disable failed: %r" % (ex,)
else:
    disable_result = "nothing disabled"


def override():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return bpy.context.temp_override(window=window, area=area, region=region)


def start():
    scene = bpy.context.scene
    if WITHOUT:
        for handlers in (bpy.app.handlers.frame_change_pre, bpy.app.handlers.frame_change_post):
            for handler in list(handlers):
                if WITHOUT in getattr(handler, "__module__", ""):
                    handlers.remove(handler)
    if NO_HANDLERS:
        # In memory only: shows how much the add-on frame-change handlers cost.
        bpy.app.handlers.frame_change_pre.clear()
        bpy.app.handlers.frame_change_post.clear()
    window = bpy.context.window_manager.windows[0]
    lines_extra = [disable_result]
    lines = ["windows=%d sync_mode=%s fps=%d" % (
        len(bpy.context.window_manager.windows), scene.sync_mode, scene.render.fps)]
    for area in window.screen.areas:
        line = "area %s %dx%d" % (area.type, area.width, area.height)
        if area.type == 'VIEW_3D':
            space = area.spaces[0]
            line += " shading=%s overlays=%s" % (space.shading.type, space.overlay.show_overlays)
        lines.append(line)
    with open(info_path, "w") as f:
        f.write("\n".join(lines_extra + lines) + "\n")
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
