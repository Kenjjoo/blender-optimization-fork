# Checks the `autosave_skip_playback` fork option.
#
# Run with a UI (timers do not run in background mode):
#   blender --factory-startup --python fork/tests/test_autosave_playback.py -- <result.txt>
#
# Expected with the option enabled:   DURING_PLAYBACK=False  AFTER_STOP=True
# Expected with BLENDER_FORK_DISABLE=autosave_skip_playback (stock behaviour):
#                                     DURING_PLAYBACK=True
import os
import sys

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
autosave_path = os.path.join(
    os.path.dirname(os.path.normpath(bpy.app.tempdir)), "%d_autosave.blend" % os.getpid())

# Seconds after start: begin playback, check while playing, stop, check after stopping.
T_CHECK_PLAYING = 80.0
T_CHECK_STOPPED = 86.0
state = {"during": None}


def override():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return bpy.context.temp_override(window=window, area=area, region=region)


def start():
    prefs = bpy.context.preferences.filepaths
    prefs.use_auto_save_temporary_files = True
    prefs.auto_save_time = 1  # Minutes, the smallest allowed value.
    with override():
        # Make the file "unsaved" with a regular undo step, otherwise auto-save is skipped.
        bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))
        # Operators called from Python do not push undo steps on their own.
        bpy.ops.ed.undo_push(message="Fork test")
        bpy.ops.screen.animation_play()
    state["dirty"] = bpy.data.is_dirty
    return None


def check_playing():
    state["during"] = os.path.exists(autosave_path)
    with override():
        bpy.ops.screen.animation_cancel(restore_frame=False)
    return None


def check_stopped():
    after = os.path.exists(autosave_path)
    with open(result_path, "w") as f:
        f.write("DISABLE=%s\n" % os.environ.get("BLENDER_FORK_DISABLE", ""))
        f.write("FILE_MODIFIED=%s\n" % state.get("dirty"))
        f.write("DURING_PLAYBACK=%s\n" % state["during"])
        f.write("AFTER_STOP=%s\n" % after)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(start, first_interval=1.0)
bpy.app.timers.register(check_playing, first_interval=T_CHECK_PLAYING)
bpy.app.timers.register(check_stopped, first_interval=T_CHECK_STOPPED)
