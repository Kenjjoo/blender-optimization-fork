# Where does the time of a rendered animation frame go? Renders a few frames of an existing
# file in the background and reports the time per frame, split into stages. Never saves the
# .blend file; the rendered images go to a folder you name, not to the file's own output path.
#
#   blender -b <file.blend> --log "render,cycles" --log-level info \
#       --python fork/tests/bench_render.py -- <result.txt> <image_dir> <first_frame> <count> \
#       <persistent: on|off|file> [samples] --cycles-print-stats > render_log.txt 2>&1
#
# --cycles-print-stats must come after "--": Cycles reads it from there (engine.py), and Blender
# itself takes it for a file name when it comes before.
#   python fork/tests/analyze_render_log.py render_log.txt
#
# first_frame: a frame number, or "middle" for the middle of the file's frame range.
# persistent: "on" or "off" sets Render > Performance > Persistent Data for this run only;
#             "file" keeps what the file has.
# samples:    optional number of render samples for this run only, to keep the test short.
#             Stages outside sampling do not depend on it.
#
# Compositor File Output nodes are sent to <image_dir>/file_output_<node> for the run (in
# memory). The device the user's preferences select is printed but never changed.
#
# What this script measures itself (per frame, from Blender's render handlers):
#   whole frame        from "frame starts" to "image written"
#   until render done  everything before the image is saved: scene evaluation, export to the
#                      render engine, the engine's own preparation, sampling, denoising
#   save               writing the image file
# The split of "until render done" into evaluation, export, preparation and sampling comes
# from the render engine's own log lines; analyze_render_log.py collects those.
#
# Compare runs: persistent off against on, and the fork against the fork started with
# BLENDER_FORK_DISABLE=all (stock behaviour).
import os
import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
result_path = args[0]
image_dir = args[1]
count = int(args[3])
persistent = args[4] if len(args) > 4 else "file"
samples = int(args[5]) if len(args) > 5 else 0

scene = bpy.context.scene
print("BENCH_RENDER file frame range %d-%d, file samples %s" % (
    scene.frame_start, scene.frame_end, getattr(scene, "cycles", None) and scene.cycles.samples), flush=True)
# "middle": the run starts in the middle of the file's frame range.
if args[2] == "middle":
    first_frame = (scene.frame_start + scene.frame_end - count + 1) // 2
else:
    first_frame = int(args[2])
os.makedirs(image_dir, exist_ok=True)
print("BENCH_RENDER file output path was %r" % scene.render.filepath, flush=True)
scene.render.filepath = os.path.join(image_dir, "frame_")
scene.frame_start = first_frame
scene.frame_end = first_frame + count - 1
if persistent in ("on", "off"):
    scene.render.use_persistent_data = (persistent == "on")
if samples and scene.render.engine == 'CYCLES':
    scene.cycles.samples = samples

# Textures that moved since the file was saved: BENCH_RENDER_REMAP="<old folder>|<new folder>;..."
# For a missing image whose path starts with an old folder, the new folders given for it are
# tried in order and the first existing file is used. In memory only; the file is never saved.
remap = [entry.split("|", 1) for entry in os.environ.get("BENCH_RENDER_REMAP", "").split(";") if "|" in entry]
if remap:
    found = still_missing = 0
    for image in bpy.data.images:
        if image.source not in {'FILE', 'SEQUENCE', 'TILED'} or image.packed_file:
            continue
        path = os.path.normpath(bpy.path.abspath(image.filepath, library=image.library))
        if os.path.exists(path):
            continue
        for old, new in remap:
            old = os.path.normpath(old)
            if path.lower().startswith(old.lower() + os.sep):
                candidate = os.path.normpath(new) + path[len(old):]
                if os.path.exists(candidate):
                    try:
                        image.filepath = candidate
                    except (AttributeError, RuntimeError):
                        continue  # linked image: its path cannot be changed here
                    found += 1
                    break
        else:
            still_missing += 1
    print("BENCH_RENDER textures redirected: %d, still missing: %d" % (found, still_missing), flush=True)

# File Output nodes in the compositor write to their own folders. Send them to the image folder
# too (in memory only, the file is never saved), so that nothing is written next to the scene.
redirected = []


def redirect_file_outputs(tree, seen):
    if tree is None or tree.name in seen:
        return
    seen.add(tree.name)
    for node in tree.nodes:
        if node.bl_idname == 'CompositorNodeOutputFile':
            target = os.path.join(image_dir, "file_output_" + bpy.path.clean_name(node.name))
            if hasattr(node, "directory"):
                old = node.directory
                node.directory = target
            else:
                old = node.base_path
                node.base_path = target
            redirected.append("%s (was %r)" % (node.name, old))
        elif getattr(node, "node_tree", None) is not None:
            redirect_file_outputs(node.node_tree, seen)


redirect_file_outputs(getattr(scene, "compositing_node_group", None) or getattr(scene, "node_tree", None), set())
print("BENCH_RENDER file output nodes redirected: %s" % (", ".join(redirected) or "none"), flush=True)


def render_device_text():
    """Which device the preferences select. Read only: no refresh, nothing is written."""
    try:
        cprefs = bpy.context.preferences.addons["cycles"].preferences
    except KeyError:
        return "cycles preferences not found"
    used = [d.name + " (" + d.type + ")" for d in cprefs.devices if d.use]
    return "compute_device_type=%s enabled devices=%s" % (cprefs.compute_device_type, ", ".join(used) or "none")


device_text = render_device_text()
print("BENCH_RENDER preferences: " + device_text, flush=True)

frames = []
current = {}


def on_pre(scene, *_):
    current.clear()
    current["frame"] = scene.frame_current
    current["start"] = time.perf_counter()
    print("BENCH_RENDER frame %d starts" % scene.frame_current, flush=True)


def on_post(scene, *_):
    current["rendered"] = time.perf_counter()


def on_write(scene, *_):
    current["written"] = time.perf_counter()
    if "start" in current and "rendered" in current:
        frames.append(dict(current))
        print("BENCH_RENDER frame %d done: whole %.2f s, until render done %.2f s, save %.2f s" % (
            current["frame"], current["written"] - current["start"],
            current["rendered"] - current["start"],
            current["written"] - current["rendered"]), flush=True)


bpy.app.handlers.render_pre.append(on_pre)
bpy.app.handlers.render_post.append(on_post)
bpy.app.handlers.render_write.append(on_write)

begin = time.perf_counter()
bpy.ops.render.render(animation=True)
total = time.perf_counter() - begin

out = []
out.append("file=%s engine=%s device=%s" % (
    bpy.path.basename(bpy.data.filepath), scene.render.engine,
    getattr(scene, "cycles", None) and scene.cycles.device))
out.append("resolution=%dx%d at %d%% samples=%s denoise=%s" % (
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage,
    getattr(scene, "cycles", None) and scene.cycles.samples,
    getattr(scene, "cycles", None) and scene.cycles.use_denoising))
out.append("persistent data=%s motion blur=%s compositor nodes=%s file format=%s" % (
    scene.render.use_persistent_data, scene.render.use_motion_blur,
    getattr(scene, "use_nodes", None), scene.render.image_settings.file_format))
out.append("preferences: " + device_text)
out.append("file output nodes redirected: " + (", ".join(redirected) or "none"))
out.append("BLENDER_FORK_DISABLE=%r" % os.environ.get("BLENDER_FORK_DISABLE", ""))
out.append("frames rendered=%d total=%.2f s" % (len(frames), total))
out.append("")
out.append("frame   whole   until render done   save")
for frame in frames:
    out.append("%5d  %6.2f  %18.2f  %5.2f" % (
        frame["frame"], frame["written"] - frame["start"],
        frame["rendered"] - frame["start"], frame["written"] - frame["rendered"]))
if len(frames) > 1:
    later = frames[1:]
    out.append("")
    out.append("first frame: %.2f s; later frames: %.2f s on average" % (
        frames[0]["written"] - frames[0]["start"],
        sum(f["written"] - f["start"] for f in later) / len(later)))
with open(result_path, "w", encoding="utf-8") as f:
    f.write("\n".join(out) + "\n")
print("\n".join(out))
