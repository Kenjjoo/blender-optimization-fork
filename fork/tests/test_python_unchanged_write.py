# Behaviour check for the fork option `python_unchanged_write_no_redraw`.
#
#   blender --factory-startup --python fork/tests/test_python_unchanged_write.py -- <result.txt>
#
# Needs a window (run it with run_on_hidden_desktop.ps1), because the option only acts while
# animation is playing.
#
# During playback a frame-change handler writes properties from Python, in three phases:
#   1. values the properties already have (what an add-on does that applies its settings on
#      every frame),
#   2. values that change every frame,
#   3. nothing.
# For each phase the script counts what a script can observe: calls of a Python update
# function, message bus notifications, and how often the Outliner, the Properties editor and
# the 3D viewport were drawn.
#
# Expected: with the option on, phase 1 no longer draws the Properties editor on every frame,
# while update calls and message bus notifications are the same as with the option off. Phase 2
# is the same with the option on and off. The Outliner is still drawn in phase 1 because one of
# the writes, `hide_render`, is a structure change in Blender; run with a write index as second
# argument to see the effect of one write alone.
# The last lines of the result are the values of the written properties at the end, which must
# be identical with the option on and off.
import sys

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
# Optional second argument: the index of the one phase 1 write to do, to see which property
# causes a redraw. Default: all of them.
ONLY = int(sys.argv[sys.argv.index("--") + 2]) if len(sys.argv) > sys.argv.index("--") + 2 else -1
FRAMES_PER_PHASE = 60 if ONLY < 0 else 20
counts = {}


def count(name):
    counts[name] = counts.get(name, 0) + 1


def on_python_update(self, context):
    count("python update function")


bpy.types.Scene.fork_test_value = bpy.props.FloatProperty(update=on_python_update)
bpy.types.Scene.fork_test_vector = bpy.props.FloatVectorProperty(size=3, update=on_python_update)
bpy.types.Scene.fork_test_choice = bpy.props.EnumProperty(
    items=[("A", "A", ""), ("B", "B", "")], update=on_python_update)

scene = bpy.context.scene
camera_data = bpy.data.cameras.new("ForkTestCamera")
camera = bpy.data.objects.new("ForkTestCamera", camera_data)
scene.collection.objects.link(camera)
scene.camera = camera
scene.frame_start = 1
scene.frame_end = 10000
scene.sync_mode = 'NONE'
scene["fork_custom"] = 1.5

owner = object()
bpy.msgbus.subscribe_rna(
    key=(bpy.types.View3DShading, "light"), owner=owner, args=(),
    notify=lambda: count("message bus"))
bpy.msgbus.subscribe_rna(
    key=scene.view_settings.path_resolve("exposure", False), owner=owner, args=(),
    notify=lambda: count("message bus"))

draw_handles = []
for space_type, label in ((bpy.types.SpaceOutliner, "draw Outliner"),
                          (bpy.types.SpaceProperties, "draw Properties editor"),
                          (bpy.types.SpaceView3D, "draw 3D viewport")):
    draw_handles.append(space_type.draw_handler_add(
        lambda label=label: count(label), (), 'WINDOW', 'POST_PIXEL'))

def write_location_item(scene):
    camera.location[1] = camera.location[1]


UNCHANGED_WRITES = (
    lambda scene: setattr(scene.view_settings, "exposure", scene.view_settings.exposure),
    lambda scene: setattr(scene.render, "resolution_x", scene.render.resolution_x),
    lambda scene: setattr(camera_data, "lens", camera_data.lens),
    lambda scene: setattr(camera_data.dof, "aperture_fstop", camera_data.dof.aperture_fstop),
    lambda scene: setattr(camera_data, "sensor_fit", camera_data.sensor_fit),
    lambda scene: setattr(camera, "location", camera.location),
    write_location_item,
    lambda scene: setattr(camera, "hide_render", camera.hide_render),
    lambda scene: setattr(scene, "fork_test_value", scene.fork_test_value),
    lambda scene: setattr(scene, "fork_test_vector", scene.fork_test_vector),
    lambda scene: setattr(scene, "fork_test_choice", scene.fork_test_choice),
)

state = {"phase": 0, "frames": 0}
phase_results = []


def frame_change(scene, depsgraph=None):
    phase = state["phase"]
    if phase == 1:
        # Values the properties already have.
        for index, write in enumerate(UNCHANGED_WRITES):
            if ONLY < 0 or ONLY == index:
                write(scene)
    elif phase == 2:
        # Values that change on every frame.
        frame = scene.frame_current
        scene.view_settings.exposure = 0.001 * frame
        camera_data.lens = 50.0 + 0.01 * frame
        camera.location = (0.0, 0.01 * frame, 0.0)
        scene.fork_test_value = 0.5 * frame
        scene.fork_test_vector = (frame, 0.0, 1.0)
        scene.fork_test_choice = "B" if frame % 2 else "A"
    state["frames"] += 1
    if state["frames"] >= FRAMES_PER_PHASE:
        phase_results.append((phase, dict(counts)))
        counts.clear()
        state["frames"] = 0
        state["phase"] += 1


bpy.app.handlers.frame_change_post.append(frame_change)


def override():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return bpy.context.temp_override(window=window, area=area, region=region)


def start():
    counts.clear()
    state["phase"] = 1
    with override():
        bpy.ops.screen.animation_play()
    return None


def poll():
    if state["phase"] <= 3:
        return 0.2
    with override():
        bpy.ops.screen.animation_cancel(restore_frame=False)
    names = {1: "1 unchanged values", 2: "2 changing values", 3: "3 no writes"}
    keys = ("python update function", "message bus",
            "draw Outliner", "draw Properties editor", "draw 3D viewport")
    out = ["frames per phase=%d" % FRAMES_PER_PHASE]
    window = bpy.context.window_manager.windows[0]
    out.append("editors=%s" % ",".join(sorted(a.type for a in window.screen.areas)))
    for phase, values in phase_results:
        out.append("phase %s" % names[phase])
        for key in keys:
            out.append("   %-26s %d" % (key, values.get(key, 0)))
    out.append("final exposure=%r lens=%r location=%r value=%r vector=%r choice=%r" % (
        scene.view_settings.exposure, camera_data.lens, tuple(camera.location),
        scene.fork_test_value, tuple(scene.fork_test_vector), scene.fork_test_choice))
    with open(result_path, "w") as f:
        f.write("\n".join(out) + "\n")
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(start, first_interval=3.0)
bpy.app.timers.register(poll, first_interval=4.0)
