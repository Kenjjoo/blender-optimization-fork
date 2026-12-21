# FLOW Engine / Blender performance report
# ----------------------------------------
# Measures how fast the open .blend file plays back and writes a text report.
# It changes nothing in the file and saves nothing.
#
# HOW TO USE
#   1. Open your .blend file.
#   2. Open the Scripting workspace, press "New" in the Text Editor, paste this whole script
#      (or use Text > Open and pick this file), and press Run Script (the play button).
#   3. Do not touch Blender for about 25 seconds. The animation plays by itself.
#   4. The report is saved in your home folder (C:\Users\<you>\) as
#      blender_perf_report_<version>.txt and also shown in the Text Editor.
#
# Run it once in each program you want to compare, on the SAME file, with the SAME window
# size and the same viewport shading. Send back all the reports.
#
# For the fork there are two useful runs:
#   - normal start
#   - with all fork changes switched off. In a Command Prompt opened in the fork's folder:
#         set BLENDER_FORK_DISABLE=all
#         "FLOW Engine.exe"      (up to version 0.1.1: blender.exe)
#     That run behaves like official Blender 5.3.1, so it shows whether a slowdown comes from
#     the fork's changes or from Blender 5.3 itself.
#
# The report contains: program version, graphics card and driver, the list of enabled
# add-ons, counts of what is in the scene (no object names), and timings, including how much
# time each add-on's own code takes on every frame.

import os
import platform
import sys
import time

import bpy

PLAY_SECONDS = 15.0      # how long the animation is played
WARMUP_SECONDS = 3.0     # ignored at the start of playback
EVALUATE_FRAMES = 30     # frames stepped without drawing, to time scene evaluation alone

lines = []


def add(text=""):
    lines.append(str(text))


def section(title):
    add()
    add("== " + title)


def safe(label, function):
    """Run one part of the report; a failure is written down instead of stopping the script."""
    try:
        function()
    except Exception as ex:  # noqa: BLE001 - the report must always be written
        add("%s: could not be read (%s: %s)" % (label, type(ex).__name__, ex))


def median(values):
    values = sorted(values)
    if not values:
        return 0.0
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else 0.5 * (values[middle - 1] + values[middle])


def percentile(values, fraction):
    values = sorted(values)
    if not values:
        return 0.0
    return values[min(len(values) - 1, int(len(values) * fraction))]


# ---------------------------------------------------------------------------- program

def report_program():
    section("Program")
    add("version: %s (%s)" % (bpy.app.version_string, getattr(bpy.app, "version_cycle", "?")))
    add("build: hash %s, branch %s, date %s" % (
        bpy.app.build_hash.decode(errors="replace"),
        bpy.app.build_branch.decode(errors="replace"),
        bpy.app.build_date.decode(errors="replace")))
    add("executable: %s" % os.path.basename(os.path.dirname(bpy.app.binary_path)))
    add("is FLOW Engine: %s" % ("FLOW" in getattr(bpy.types.TOPBAR_MT_blender, "bl_label", "")))
    add("BLENDER_FORK_DISABLE: %r" % os.environ.get("BLENDER_FORK_DISABLE", ""))
    add("factory startup: %s, background: %s" % (bpy.app.factory_startup, bpy.app.background))


def report_system():
    section("Computer")
    add("system: %s %s" % (platform.system(), platform.version()))
    add("processor: %s" % platform.processor())
    add("logical cores: %s" % os.cpu_count())
    try:
        import gpu
        add("graphics backend: %s" % gpu.platform.backend_type_get())
        add("graphics card: %s" % gpu.platform.renderer_get())
        add("graphics vendor: %s" % gpu.platform.vendor_get())
        add("graphics driver: %s" % gpu.platform.version_get())
    except Exception as ex:  # noqa: BLE001
        add("graphics: could not be read (%s)" % ex)


def report_preferences():
    section("Preferences that affect speed")
    prefs = bpy.context.preferences
    system = prefs.system
    for name in ("gpu_backend", "use_gpu_subdivision", "viewport_aa", "anisotropic_filter",
                 "gl_texture_limit", "use_overlay_smooth_wire", "use_region_overlap",
                 "memory_cache_limit", "undo_steps"):
        for owner in (system, prefs.edit, prefs.view):
            if hasattr(owner, name):
                add("%s: %s" % (name, getattr(owner, name)))
                break
    add("global undo: %s" % prefs.edit.use_global_undo)
    add("auto save: %s every %s min" % (prefs.filepaths.use_auto_save_temporary_files,
                                        prefs.filepaths.auto_save_time))
    add("auto run scripts: %s" % prefs.filepaths.use_scripts_auto_execute)


def report_addons():
    section("Enabled add-ons (%d)" % len(bpy.context.preferences.addons))
    add(", ".join(sorted(bpy.context.preferences.addons.keys())))
    add()
    repeated = []
    for name in ("frame_change_pre", "frame_change_post", "depsgraph_update_pre",
                 "depsgraph_update_post", "render_pre", "render_post"):
        handlers = getattr(bpy.app.handlers, name, [])
        modules = sorted({handler_owner(handler) for handler in handlers})
        add("handlers %s: %d %s" % (name, len(handlers), modules if modules else ""))
        seen = {}
        for handler in handlers:
            key = (handler_owner(handler), getattr(handler, "__name__", "?"))
            seen[key] = seen.get(key, 0) + 1
        repeated += ["%s.%s is registered %d times in %s" % (owner, function, count, name)
                     for (owner, function), count in seen.items() if count > 1]
    if repeated:
        add()
        add("the same function registered more than once (it then runs that many times per frame):")
        for text in repeated:
            add("   " + text)
    add("running timers cannot be listed from Python")


def handler_owner(handler):
    """The add-on a handler belongs to: the first part of its module name."""
    module = getattr(handler, "__module__", None) or "?"
    parts = module.split(".")
    if parts[0] == "bl_ext" and len(parts) >= 3:
        return ".".join(parts[:3])
    return parts[0]


# Time spent inside add-on handlers, per phase ("evaluation", "playback") and per add-on.
HANDLER_LISTS = ("frame_change_pre", "frame_change_post", "depsgraph_update_pre", "depsgraph_update_post")
handler_time = {}
handler_calls = {}
handler_phase = ["off"]
wrapped_handlers = []


def wrap_handlers():
    """Put a stopwatch around every frame and update handler. Undone by unwrap_handlers()."""
    for list_name in HANDLER_LISTS:
        handlers = getattr(bpy.app.handlers, list_name, None)
        if handlers is None:
            continue
        for index, original in enumerate(list(handlers)):
            owner = handler_owner(original)

            def timed(*args, _original=original, _key=(owner, list_name)):
                begin = time.perf_counter()
                try:
                    return _original(*args)
                finally:
                    key = (handler_phase[0],) + _key
                    handler_time[key] = handler_time.get(key, 0.0) + (time.perf_counter() - begin)
                    handler_calls[key] = handler_calls.get(key, 0) + 1

            handlers[index] = timed
            wrapped_handlers.append((list_name, timed, original))


def unwrap_handlers():
    for list_name, timed, original in wrapped_handlers:
        handlers = getattr(bpy.app.handlers, list_name)
        for index, current in enumerate(list(handlers)):
            if current is timed:
                handlers[index] = original
    wrapped_handlers.clear()


def report_handler_times(phase, frames):
    rows = {}
    for (row_phase, owner, list_name), seconds in handler_time.items():
        if row_phase == phase:
            entry = rows.setdefault(owner, [0.0, 0])
            entry[0] += seconds
            entry[1] += handler_calls[(row_phase, owner, list_name)]
    if not rows or frames <= 0:
        add("add-on code on every frame: none ran")
        return
    total = sum(entry[0] for entry in rows.values())
    add("add-on code on every frame: %.2f ms per frame in total" % (total * 1000.0 / frames))
    for owner, (seconds, calls) in sorted(rows.items(), key=lambda item: -item[1][0]):
        add("   %-40s %7.2f ms per frame, %.1f calls per frame" % (
            owner, seconds * 1000.0 / frames, calls / frames))


# ------------------------------------------------------------------------------ scene

def report_scene():
    scene = bpy.context.scene
    section("Scene")
    add("render engine: %s" % scene.render.engine)
    add("frame range: %d to %d, %s fps" % (
        scene.frame_start, scene.frame_end, scene.render.fps / scene.render.fps_base))
    add("playback sync: %s" % scene.sync_mode)
    add("simplify: %s (subdivision %s, child particles %s)" % (
        scene.render.use_simplify, scene.render.simplify_subdivision,
        scene.render.simplify_child_particles))

    depsgraph = bpy.context.evaluated_depsgraph_get()
    type_count = {}
    modifier_count = {}
    visible = 0
    base_vertices = 0
    evaluated_vertices = 0
    shape_keys = 0
    drivers = 0
    particle_hair = 0
    particle_other = 0
    geometry_nodes = 0
    armature_bones = 0
    constraints = 0
    transparent_materials = set()
    heavy = []
    for ob in scene.objects:
        type_count[ob.type] = type_count.get(ob.type, 0) + 1
        is_visible = ob.visible_get()
        visible += is_visible
        if ob.animation_data:
            drivers += len(ob.animation_data.drivers)
        constraints += len(ob.constraints)
        if ob.type == 'ARMATURE' and ob.pose:
            armature_bones += len(ob.pose.bones)
            constraints += sum(len(bone.constraints) for bone in ob.pose.bones)
        data = ob.data
        if data is not None and getattr(data, "animation_data", None):
            drivers += len(data.animation_data.drivers)
        for system in ob.particle_systems:
            if system.settings.type == 'HAIR':
                particle_hair += 1
            else:
                particle_other += 1
        modifier_types = []
        for modifier in ob.modifiers:
            if not modifier.show_viewport:
                continue
            label = modifier.type
            if modifier.type == 'SUBSURF':
                label += "(level %d)" % modifier.levels
            if modifier.type == 'NODES':
                geometry_nodes += 1
            modifier_types.append(label)
            modifier_count[modifier.type] = modifier_count.get(modifier.type, 0) + 1
        if ob.type == 'MESH':
            base_vertices += len(data.vertices)
            if data.shape_keys:
                shape_keys += len(data.shape_keys.key_blocks)
                if data.shape_keys.animation_data:
                    drivers += len(data.shape_keys.animation_data.drivers)
            evaluated = 0
            if is_visible:
                ob_eval = ob.evaluated_get(depsgraph)
                if ob_eval.data is not None and hasattr(ob_eval.data, "vertices"):
                    evaluated = len(ob_eval.data.vertices)
            evaluated_vertices += evaluated
            heavy.append((evaluated, len(data.vertices), modifier_types,
                          len(data.shape_keys.key_blocks) if data.shape_keys else 0,
                          len(ob.particle_systems)))
            for slot in ob.material_slots:
                material = slot.material
                if material is not None and getattr(material, "surface_render_method", "") == 'BLENDED':
                    transparent_materials.add(material.name)

    add("objects: %d (visible in viewport: %d)" % (len(scene.objects), visible))
    add("by type: %s" % ", ".join("%s %d" % item for item in sorted(type_count.items())))
    add("mesh vertices: %d in the file, %d after modifiers (visible objects)" % (
        base_vertices, evaluated_vertices))
    add("armature bones: %d, constraints: %d" % (armature_bones, constraints))
    add("drivers: %d, shape keys: %d" % (drivers, shape_keys))
    add("particle hair systems: %d, other particle systems: %d" % (particle_hair, particle_other))
    add("Geometry Nodes modifiers: %d" % geometry_nodes)
    add("materials using the Blended render method: %d" % len(transparent_materials))
    add("modifiers shown in the viewport: %s" % ", ".join(
        "%s %d" % item for item in sorted(modifier_count.items(), key=lambda item: -item[1])))
    add()
    add("ten heaviest meshes (vertices after modifiers / in file, shape keys, particle systems, modifiers):")
    heavy.sort(key=lambda row: -row[0])
    for evaluated, base, modifier_types, keys, systems in heavy[:10]:
        add("   %9d / %9d   keys %5d   particles %d   %s" % (
            evaluated, base, keys, systems, " > ".join(modifier_types) or "(no modifiers)"))


def report_windows():
    section("Windows and editors")
    for index, window in enumerate(bpy.context.window_manager.windows):
        add("window %d: %d x %d" % (index, window.width, window.height))
        for area in window.screen.areas:
            text = "   %s %d x %d" % (area.type, area.width, area.height)
            if area.type == 'VIEW_3D':
                space = area.spaces[0]
                text += "  shading=%s overlays=%s" % (space.shading.type, space.overlay.show_overlays)
            add(text)


# ---------------------------------------------------------------------------- timings

def measure_evaluation():
    """Step frames without drawing: the time Blender needs to compute the scene."""
    scene = bpy.context.scene
    section("Scene evaluation alone (no drawing)")
    start_frame = scene.frame_current
    first = scene.frame_start
    span = max(1, scene.frame_end - scene.frame_start)
    scene.frame_set(first)
    times = []
    handler_phase[0] = "evaluation"
    for index in range(EVALUATE_FRAMES):
        frame = first + 1 + (index % span)
        begin = time.perf_counter()
        scene.frame_set(frame)
        times.append((time.perf_counter() - begin) * 1000.0)
    handler_phase[0] = "off"
    scene.frame_set(start_frame)
    steady = times[3:] if len(times) > 6 else times
    add("frames stepped: %d" % len(times))
    add("first frame: %.1f ms" % times[0])
    add("typical frame: median %.1f ms, slowest tenth above %.1f ms" % (
        median(steady), percentile(steady, 0.9)))
    add("that alone allows at most %.1f fps" % (1000.0 / max(0.001, median(steady))))
    add("(these times include the add-on code listed next)")
    report_handler_times("evaluation", len(times))


state = {"stamps": [], "sync": None, "start_frame": None, "began": None}


def on_frame(scene, *_):
    state["stamps"].append(time.perf_counter())


def context_override():
    window = bpy.context.window_manager.windows[0]
    area = next((a for a in window.screen.areas if a.type == 'VIEW_3D'), window.screen.areas[0])
    region = next((r for r in area.regions if r.type == 'WINDOW'), area.regions[0])
    return bpy.context.temp_override(window=window, area=area, region=region)


def start_playback():
    scene = bpy.context.scene
    state["sync"] = scene.sync_mode
    state["start_frame"] = scene.frame_current
    scene.sync_mode = 'NONE'  # "Play Every Frame": measures what the machine can do
    bpy.app.handlers.frame_change_post.append(on_frame)
    state["began"] = time.perf_counter()
    handler_phase[0] = "playback"
    with context_override():
        if not bpy.context.screen.is_animation_playing:
            bpy.ops.screen.animation_play()
    return None


def finish_playback():
    scene = bpy.context.scene
    try:
        with context_override():
            if bpy.context.screen.is_animation_playing:
                bpy.ops.screen.animation_cancel(restore_frame=False)
    finally:
        handler_phase[0] = "off"
        if on_frame in bpy.app.handlers.frame_change_post:
            bpy.app.handlers.frame_change_post.remove(on_frame)
        unwrap_handlers()
        scene.sync_mode = state["sync"]
        scene.frame_set(state["start_frame"])

    section("Viewport playback (evaluation and drawing together)")
    stamps = [stamp for stamp in state["stamps"] if stamp - state["began"] >= WARMUP_SECONDS]
    intervals = [(b - a) * 1000.0 for a, b in zip(stamps, stamps[1:])]
    target = scene.render.fps / scene.render.fps_base
    if len(intervals) < 5:
        add("too few frames were played to measure (%d)" % len(intervals))
    else:
        typical = median(intervals)
        add("frames measured: %d over %.1f s" % (len(intervals), (stamps[-1] - stamps[0])))
        add("time per frame: median %.1f ms, slowest tenth above %.1f ms, slowest %.1f ms" % (
            typical, percentile(intervals, 0.9), max(intervals)))
        add("frame rate: %.1f fps (the scene asks for %.1f)" % (
            len(intervals) / max(0.001, stamps[-1] - stamps[0]), target))
        add("note: playback never runs faster than the scene's frame rate, so a result equal")
        add("to the target means 'fast enough', not the machine's limit.")
    report_handler_times("playback", len(state["stamps"]))
    write_report()
    return None


def write_report():
    version = "%s_%s" % (bpy.app.version_string.replace(" ", "_"),
                         "FLOW" if "FLOW" in getattr(bpy.types.TOPBAR_MT_blender, "bl_label", "") else "official")
    if os.environ.get("BLENDER_FORK_DISABLE"):
        version += "_fork_off"
    name = "blender_perf_report_%s.txt" % version
    text = "\n".join(lines) + "\n"
    path = os.path.join(os.path.expanduser("~"), name)
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        saved = "saved to " + path
    except OSError as ex:
        saved = "could not be saved (%s)" % ex
    try:
        block = bpy.data.texts.get(name) or bpy.data.texts.new(name)
        block.clear()
        block.write(text)
        for area in bpy.context.window_manager.windows[0].screen.areas:
            if area.type == 'TEXT_EDITOR':
                area.spaces[0].text = block
                break
    except Exception:  # noqa: BLE001
        pass
    print(text)
    print("Performance report " + saved)
    if os.environ.get("BLENDER_PERF_REPORT_QUIT"):
        # Started by compare_fork_on_off.bat: close when done. Leaving this way does not
        # write a "Recover Last Session" file, so the user's own one is kept.
        sys.stdout.flush()
        os._exit(0)


add("Blender performance report")
add("file: %s" % (os.path.basename(bpy.data.filepath) or "(not saved)"))
add("date: %s" % time.strftime("%Y-%m-%d %H:%M"))
safe("program", report_program)
safe("computer", report_system)
safe("preferences", report_preferences)
safe("add-ons", report_addons)
safe("scene", report_scene)
safe("windows", report_windows)
safe("handler stopwatch", wrap_handlers)
safe("evaluation timing", measure_evaluation)

if bpy.app.background or not bpy.context.window_manager.windows:
    unwrap_handlers()
    section("Viewport playback")
    add("not measured: Blender is running without a window")
    write_report()
else:
    bpy.app.timers.register(start_playback, first_interval=0.5)
    bpy.app.timers.register(finish_playback, first_interval=0.5 + PLAY_SECONDS)
    print("Measuring playback for %d seconds. Please do not touch Blender." % PLAY_SECONDS)
