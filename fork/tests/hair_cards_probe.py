# Finds out why a hair-card hairstyle slows the viewport: is it evaluation (modifiers, vertex
# count) or drawing (transparency, overdraw)? Never saves.
#
# 1. List what is in the file (background, no window):
#      blender -b <file.blend> --python fork/tests/hair_cards_probe.py -- inspect <result.txt> [name part]
#    Lists every mesh object with its vertex count, modifiers and materials (render method,
#    whether alpha is connected, texture sizes). With a name part, only objects whose name
#    contains it; with "collection:<name>", the meshes in the collections of that name.
#    Use it to find the hair objects and to see which settings could matter.
#
# 2. Play the scene with one thing changed (needs a window: run_on_hidden_desktop.ps1):
#      set BLENDER_FORK_FRAME_LOG=<log.txt>
#      blender <file.blend> --python fork/tests/hair_cards_probe.py -- play <info.txt> \
#          <warmup_s> <play_s> <variant> [name part of the hair objects]
#      blender -b --python fork/tests/analyze_frame_log.py -- <log.txt>
#    Variants, all applied in memory only:
#      baseline      nothing changed
#      hidden        the hair objects are hidden: what do they cost in total?
#      opaque        alpha is disconnected in their materials: what does transparency cost?
#      dithered      their materials use the Dithered render method
#      blended       their materials use the Blended render method
#      nomodifiers   their modifiers are switched off in the viewport: what does evaluation cost?
#    Add ":SOLID", ":MATERIAL" or ":RENDERED" to a variant to force the viewport shading,
#    for example "opaque:MATERIAL". Without it the file's own shading is used.
#
# 3. Render settings, camera view of the hair, outputs and the hair materials' node links
#    (background, no GPU):
#      blender -b <file.blend> --python fork/tests/hair_cards_probe.py -- settings <result.txt> [name part]
#
# 4. Render one Cycles still with one thing changed, timed (background; renders on the device
#    the preferences select, so it uses the GPU if that is set):
#      blender -b <file.blend> --log "render,cycles" --log-level info \
#          --python fork/tests/hair_cards_probe.py -- render <result.txt> <image_dir> <variant> \
#          <samples|file> <backend: file|OPTIX|CUDA> [name part] [hdri.exr] [keep_exr] \
#          --cycles-print-stats > render_log.txt 2>&1
#      python fork/tests/analyze_render_log.py render_log.txt
#    samples: a number gives that many samples with adaptive sampling and the time limit off,
#             so every variant does the same work; "file" keeps the file's own sampling,
#             "file:<max>" too but with at most <max> samples; "viewport:<w>x<h>" uses the
#             viewport's samples, adaptive threshold and denoiser at that size, as a stand-in
#             for the Rendered viewport (the windowed timing in a hidden desktop measures the
#             window's redraw rate, not Cycles).
#    Without a scene camera, one is placed in memory 3/4 from the front, framed on the hair.
#    hdri: an image that replaces the scene's world (in memory) to light the test.
#    keep_exr: also keep the full-size render as a 32-bit float EXR (<image_dir>/<name>_full.exr).
#
# 5. viewport (needs a window): time until the Cycles Rendered viewport logs that it is done.
#    On the invisible desktop of run_on_hidden_desktop.ps1 this measured the window's redraw
#    rate (one sample per redraw, about 0.85 s apart), not Cycles: use "render" with
#    "viewport:<w>x<h>" instead. A windowed Blender also saves the user's preferences when it
#    quits, if anything marked them changed.
#    backend: "file" keeps the preferences; OPTIX or CUDA selects that backend for this run
#             (background runs never save the preferences).
#    Variants: baseline, hidden (hair not rendered), opaque (as above, also Mix Shaders with a
#    Transparent BSDF set to the other shader), haironly (every other geometry object not
#    rendered; lights stay), noshadow (hair casts no shadows), halfbounces (transparent max
#    bounces halved). Outputs go to <image_dir> only, with a small PNG of the result.
#
# Reading the result: compare "evaluate" and "draw" of each variant with the baseline.
#   hidden removes much of evaluate -> the cost is modifiers or vertex count.
#   hidden removes much of draw, opaque removes about as much -> the cost is transparency.
#   hidden removes much of draw, opaque removes little -> the cost is the amount of geometry
#   drawn, not transparency.
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
mode = args[0]


def matching_collections(name):
    """Collections named `name`, ignoring case and a ".001"-style suffix."""
    def base(text):
        head, dot, tail = text.rpartition(".")
        return head if dot and tail.isdigit() else text
    return [c for c in bpy.data.collections if base(c.name).lower() == name.lower()]


def matching_objects(name_part):
    """Mesh objects in the scene. A name part selects by object name; "collection:<name>" selects
    the meshes in the collections of that name, their child collections included."""
    objects = [ob for ob in bpy.context.scene.objects if ob.type == 'MESH']
    if name_part.lower().startswith("collection:"):
        members = set()
        for collection in matching_collections(name_part.partition(":")[2]):
            members.update(collection.all_objects)
        objects = [ob for ob in objects if ob in members]
    elif name_part:
        objects = [ob for ob in objects if name_part.lower() in ob.name.lower()]
    return objects


def layer_collection_state(layer_collection, name):
    if layer_collection.name == name:
        return "exclude=%s hide_viewport=%s collection hide_render=%s" % (
            layer_collection.exclude, layer_collection.hide_viewport, layer_collection.collection.hide_render)
    for child in layer_collection.children:
        found = layer_collection_state(child, name)
        if found:
            return found
    return ""


def collection_parents(collection):
    return [c.name for c in bpy.data.collections if collection.name in c.children]


def material_alpha_links(material):
    """Links that feed the Alpha input of a shader node in this material."""
    if material is None or not material.node_tree:
        return []
    return [link for link in material.node_tree.links
            if link.to_socket.name == "Alpha" and link.to_node.type.startswith("BSDF")]


def describe_material(material):
    if material is None:
        return "(empty slot)"
    textures = []
    transparent_nodes = 0
    if material.node_tree:
        for node in material.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image:
                textures.append("%dx%d" % tuple(node.image.size))
            if node.type == 'BSDF_TRANSPARENT':
                transparent_nodes += 1
    return "%s [method=%s overlap=%s backface_culling=%s alpha_linked=%d transparent_nodes=%d textures=%s]" % (
        material.name,
        getattr(material, "surface_render_method", "?"),
        getattr(material, "use_transparency_overlap", "?"),
        material.use_backface_culling,
        len(material_alpha_links(material)),
        transparent_nodes,
        ",".join(textures) or "none")


def inspect():
    result_path = args[1]
    name_part = args[2] if len(args) > 2 else ""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    rows = []
    for ob in matching_objects(name_part):
        ob_eval = ob.evaluated_get(depsgraph)
        evaluated_verts = len(ob_eval.data.vertices) if ob_eval.data else 0
        rows.append((evaluated_verts, ob))
    rows.sort(key=lambda row: -row[0])
    out = ["file=%s objects listed=%d" % (bpy.path.basename(bpy.data.filepath), len(rows))]
    scene = bpy.context.scene
    out.append("engine=%s fps=%d frames=%d-%d" % (
        scene.render.engine, scene.render.fps, scene.frame_start, scene.frame_end))
    animated = [ob for ob in scene.objects if ob.animation_data and ob.animation_data.action]
    drivers = sum(len(ob.animation_data.drivers) for ob in scene.objects if ob.animation_data)
    out.append("actions in file=%d objects with an action=%d (%s) object drivers=%d" % (
        len(bpy.data.actions), len(animated), ", ".join(ob.name for ob in animated[:10]), drivers))
    if name_part.lower().startswith("collection:"):
        for collection in matching_collections(name_part.partition(":")[2]):
            out.append("collection %s (in %s): %d objects" % (
                collection.name, ", ".join(collection_parents(collection)) or "scene",
                len(collection.all_objects)))
    rows_verts = sum(row[0] for row in rows)
    out.append("evaluated verts of listed objects=%d" % rows_verts)
    for evaluated_verts, ob in rows:
        visible = ob.visible_get()
        out.append("")
        out.append("%s  verts=%d evaluated=%d faces=%d visible=%s" % (
            ob.name, len(ob.data.vertices), evaluated_verts, len(ob.data.polygons), visible))
        for modifier in ob.modifiers:
            extra = ""
            if modifier.type == 'SUBSURF':
                extra = " levels=%d" % modifier.levels
            out.append("   modifier %s (%s) viewport=%s%s" % (
                modifier.name, modifier.type, modifier.show_viewport, extra))
        if ob.data.shape_keys:
            out.append("   shape keys=%d" % len(ob.data.shape_keys.key_blocks))
        for slot in ob.material_slots:
            out.append("   material " + describe_material(slot.material))
    with open(result_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def transparent_mix_choices(material):
    """(mix node, input index of the non-transparent shader) for each Mix Shader in this
    material that has a Transparent BSDF on one of its two shader inputs."""
    choices = []
    if material is None or not material.node_tree:
        return choices
    for node in material.node_tree.nodes:
        if node.type != 'MIX_SHADER':
            continue
        sources = []
        for socket in node.inputs[1:3]:
            sources.append(socket.links[0].from_node.type if socket.links else None)
        if 'BSDF_TRANSPARENT' in sources:
            # Fac 0 gives input 1, fac 1 gives input 2: pick the side that is not transparent.
            choices.append((node, 1.0 if sources[0] == 'BSDF_TRANSPARENT' else 0.0))
    return choices


def make_opaque(material):
    """Alpha 1 in memory: Alpha inputs of BSDF nodes disconnected and set to 1, and Mix Shaders
    that blend with a Transparent BSDF set to the other shader."""
    changed = False
    for link in material_alpha_links(material):
        socket = link.to_socket
        material.node_tree.links.remove(link)
        socket.default_value = 1.0
        changed = True
    for node, fac in transparent_mix_choices(material):
        for link in list(node.inputs[0].links):
            material.node_tree.links.remove(link)
        node.inputs[0].default_value = fac
        changed = True
    return changed


def apply_variant(variant, hair):
    changed = []
    materials = {slot.material for ob in hair for slot in ob.material_slots if slot.material}
    if variant == "hidden":
        for ob in hair:
            ob.hide_set(True)
            changed.append(ob.name)
    elif variant == "opaque":
        for material in materials:
            if make_opaque(material):
                changed.append(material.name)
    elif variant in ("dithered", "blended"):
        for material in materials:
            material.surface_render_method = variant.upper()
            changed.append(material.name)
    elif variant == "nomodifiers":
        for ob in hair:
            for modifier in ob.modifiers:
                modifier.show_viewport = False
            changed.append(ob.name)
    return changed


def play():
    info_path = args[1]
    warmup, duration = float(args[2]), float(args[3])
    variant, _, shading = args[4].partition(":")
    name_part = args[5] if len(args) > 5 else ""

    def override():
        window = bpy.context.window_manager.windows[0]
        area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
        region = next(r for r in area.regions if r.type == 'WINDOW')
        return bpy.context.temp_override(window=window, area=area, region=region)

    def start():
        scene = bpy.context.scene
        scene.sync_mode = 'NONE'
        hair = matching_objects(name_part) if name_part else []
        changed = apply_variant(variant, hair) if variant != "baseline" else []
        window = bpy.context.window_manager.windows[0]
        lines = ["variant=%s hair objects=%d changed=%d" % (variant, len(hair), len(set(changed)))]
        for area in window.screen.areas:
            line = "area %s %dx%d" % (area.type, area.width, area.height)
            if area.type == 'VIEW_3D':
                space = area.spaces[0]
                if shading:
                    space.shading.type = shading
                line += " shading=%s overlays=%s" % (space.shading.type, space.overlay.show_overlays)
            lines.append(line)
        with open(info_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        with override():
            bpy.ops.screen.animation_play()
        return None

    def finish():
        with override():
            bpy.ops.screen.animation_cancel(restore_frame=True)
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(start, first_interval=warmup)
    bpy.app.timers.register(finish, first_interval=warmup + duration)


RENDER_GEOMETRY = {'MESH', 'CURVE', 'CURVES', 'SURFACE', 'META', 'FONT', 'POINTCLOUD', 'VOLUME'}


def cycles_settings_lines(scene):
    out = []
    r = scene.render
    out.append("resolution=%dx%d at %d%% film_transparent=%s motion_blur=%s persistent_data=%s" % (
        r.resolution_x, r.resolution_y, r.resolution_percentage, r.film_transparent,
        r.use_motion_blur, r.use_persistent_data))
    c = getattr(scene, "cycles", None)
    if c is None:
        return out
    out.append("render: device=%s samples=%d adaptive=%s threshold=%g min_samples=%d time_limit=%g "
               "denoise=%s denoiser=%s light_tree=%s" % (
                   c.device, c.samples, c.use_adaptive_sampling, c.adaptive_threshold,
                   c.adaptive_min_samples, c.time_limit, c.use_denoising, c.denoiser,
                   c.use_light_tree))
    out.append("bounces: max=%d diffuse=%d glossy=%d transmission=%d volume=%d transparent=%d "
               "caustics_reflective=%s caustics_refractive=%s" % (
                   c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces,
                   c.volume_bounces, c.transparent_max_bounces, c.caustics_reflective,
                   c.caustics_refractive))
    out.append("viewport: samples=%d adaptive=%s threshold=%g denoise=%s denoiser=%s" % (
        c.preview_samples, c.use_preview_adaptive_sampling, c.preview_adaptive_threshold,
        c.use_preview_denoising, c.preview_denoiser))
    return out


def device_preferences_text():
    """Which device the preferences select. Read only: no refresh, nothing is written."""
    try:
        cprefs = bpy.context.preferences.addons["cycles"].preferences
    except KeyError:
        return "cycles preferences not found"
    used = [d.name + " (" + d.type + ")" for d in cprefs.devices if d.use]
    return "compute_device_type=%s enabled devices=%s" % (cprefs.compute_device_type, ", ".join(used) or "none")


def compositor_tree(scene):
    return getattr(scene, "compositing_node_group", None) or getattr(scene, "node_tree", None)


def file_output_nodes(tree, seen=None):
    seen = set() if seen is None else seen
    if tree is None or tree.name in seen:
        return []
    seen.add(tree.name)
    nodes = []
    for node in tree.nodes:
        if node.bl_idname == 'CompositorNodeOutputFile':
            nodes.append(node)
        elif getattr(node, "node_tree", None) is not None:
            nodes += file_output_nodes(node.node_tree, seen)
    return nodes


def hair_in_camera(scene, hair):
    """How much of the camera frame the hair's bounding box covers (0..1 per axis, clipped)."""
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector
    if scene.camera is None or not hair:
        return "no camera" if scene.camera is None else "no hair objects"
    depsgraph = bpy.context.evaluated_depsgraph_get()
    xs, ys, zs = [], [], []
    for ob in hair:
        ob_eval = ob.evaluated_get(depsgraph)
        for corner in ob_eval.bound_box:
            co = world_to_camera_view(scene, scene.camera, ob_eval.matrix_world @ Vector(corner))
            xs.append(co.x)
            ys.append(co.y)
            zs.append(co.z)
    clip = lambda v: min(max(v, 0.0), 1.0)
    width = clip(max(xs)) - clip(min(xs))
    height = clip(max(ys)) - clip(min(ys))
    return ("camera %s lens=%.0fmm: hair box x %.2f..%.2f y %.2f..%.2f of the frame, covers %.0f%% x %.0f%%, "
            "%s in front of the camera" % (
                scene.camera.name, scene.camera.data.lens, min(xs), max(xs), min(ys), max(ys),
                width * 100, height * 100, "all" if min(zs) > 0 else "NOT all"))


def settings():
    """Render settings, camera, outputs and the hair materials' node links (background)."""
    result_path = args[1]
    name_part = args[2] if len(args) > 2 else ""
    scene = bpy.context.scene
    hair = matching_objects(name_part)
    out = ["file=%s engine=%s scene=%s" % (bpy.path.basename(bpy.data.filepath), scene.render.engine, scene.name)]
    out += cycles_settings_lines(scene)
    out.append("preferences: " + device_preferences_text())
    out.append(hair_in_camera(scene, hair))
    out.append("cameras in scene: " + ", ".join(ob.name for ob in scene.objects if ob.type == 'CAMERA'))
    lights = [ob for ob in scene.objects if ob.type == 'LIGHT' and not ob.hide_render]
    out.append("lights rendered=%d (%s) world=%s" % (
        len(lights), ", ".join("%s:%s" % (ob.name, ob.data.type) for ob in lights[:12]),
        scene.world.name if scene.world else "none"))
    geometry = [ob for ob in scene.objects if ob.type in RENDER_GEOMETRY and not ob.hide_render]
    out.append("rendered geometry objects=%d (hair %d)" % (len(geometry), len([ob for ob in hair if not ob.hide_render])))
    out.append("output path=%r compositor=%s file output nodes=%s" % (
        scene.render.filepath, compositor_tree(scene) is not None,
        ", ".join(n.name for n in file_output_nodes(compositor_tree(scene))) or "none"))
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                out.append("saved 3D view: screen %s shading=%s %dx%d" % (
                    screen.name, area.spaces[0].shading.type, area.width, area.height))
    out.append("")
    for ob in hair:
        out.append("hair object %s hide_render=%s shadow=%s camera=%s" % (
            ob.name, ob.hide_render, ob.visible_shadow, ob.visible_camera))
    materials = sorted({slot.material for ob in hair for slot in ob.material_slots if slot.material},
                       key=lambda m: m.name)
    for material in materials:
        others = [ob.name for ob in scene.objects if ob not in hair and
                  any(slot.material == material for slot in ob.material_slots)]
        out.append("")
        out.append("material %s users outside the hair: %s" % (material.name, ", ".join(others) or "none"))
        if material.node_tree:
            for link in material.node_tree.links:
                out.append("   %s(%s).%s -> %s(%s).%s" % (
                    link.from_node.name, link.from_node.type, link.from_socket.name,
                    link.to_node.name, link.to_node.type, link.to_socket.name))
            for node, fac in transparent_mix_choices(material):
                out.append("   transparent mix: %s, factor %s, opaque variant sets fac=%g" % (
                    node.name, "linked" if node.inputs[0].links else "%g" % node.inputs[0].default_value, fac))
            for node in material.node_tree.nodes:
                if node.type == 'BSDF_PRINCIPLED' and not node.inputs["Alpha"].links:
                    out.append("   %s alpha %g (not linked)" % (node.name, node.inputs["Alpha"].default_value))
                if node.type == 'TEX_IMAGE' and node.image:
                    out.append("   %s: %s %dx%d alpha_mode=%s colorspace=%s interpolation=%s" % (
                        node.name, bpy.path.basename(node.image.filepath), node.image.size[0],
                        node.image.size[1], node.image.alpha_mode, node.image.colorspace_settings.name,
                        node.interpolation))
        for name in others:
            ob = scene.objects[name]
            out.append("   user %s: %s verts=%d in %s hide_render=%s visible=%s" % (
                name, ob.type, len(ob.data.vertices) if ob.type == 'MESH' else 0,
                ", ".join(c.name for c in ob.users_collection), ob.hide_render, ob.visible_get()))
        for collection in {c for name in others for c in scene.objects[name].users_collection}:
            out.append("   collection %s in %s, excluded/hidden in view layer: %s" % (
                collection.name, ", ".join(collection_parents(collection)) or "scene",
                layer_collection_state(bpy.context.view_layer.layer_collection, collection.name)))
    with open(result_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def place_camera(scene, hair):
    """When the scene has no camera: one in memory, 3/4 from the front (the character faces -Y)
    and slightly above, framed so the hair's bounding sphere fills the picture height."""
    import math
    import numpy as np
    from mathutils import Matrix, Vector
    depsgraph = bpy.context.evaluated_depsgraph_get()
    # Rendered hair only, from its evaluated vertices; the outer 1% on each axis is left out so
    # that a few stray vertices do not move the frame.
    points = []
    extents = []
    for ob in hair:
        if ob.hide_render:
            continue
        ob_eval = ob.evaluated_get(depsgraph)
        mesh = ob_eval.data
        co = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
        mesh.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        matrix = np.array(ob_eval.matrix_world)
        world = co @ matrix[:3, :3].T + matrix[:3, 3]
        points.append(world)
        extents.append("%s %s..%s" % (ob.name, np.round(world.min(axis=0), 2).tolist(),
                                      np.round(world.max(axis=0), 2).tolist()))
    points = np.concatenate(points)
    low = Vector(np.percentile(points, 1, axis=0).tolist())
    high = Vector(np.percentile(points, 99, axis=0).tolist())
    center = (low + high) / 2
    radius = (high - low).length / 2 * 1.1
    data = bpy.data.cameras.new("probe camera")
    data.lens = 50.0
    data.clip_start = radius / 100
    data.clip_end = radius * 100
    camera = bpy.data.objects.new("probe camera", data)
    scene.collection.objects.link(camera)
    direction = (Matrix.Rotation(math.radians(35), 3, 'Z') @ Vector((0.0, -1.0, 0.0)))
    direction.z = math.tan(math.radians(10))
    direction.normalize()
    sensor_height = data.sensor_width * scene.render.resolution_y / scene.render.resolution_x
    half_fov = math.atan(sensor_height / 2 / data.lens)
    camera.location = center + direction * (radius / math.sin(half_fov))
    camera.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
    scene.camera = camera
    return "probe camera at (%.3f, %.3f, %.3f) aimed at (%.3f, %.3f, %.3f), hair radius %.3f\n%s" % (
        *camera.location, *center, radius, "\n".join("   hair extent " + e for e in extents))


def use_hdri(scene, path, strength=1.0):
    """A world in memory lit by an HDRI image; the scene's lights stay as they are."""
    was = scene.world.name if scene.world else "none"
    world = bpy.data.worlds.new("probe hdri")
    world.use_nodes = True
    nodes = world.node_tree.nodes
    background = next(node for node in nodes if node.type == 'BACKGROUND')
    background.inputs["Strength"].default_value = strength
    environment = nodes.new("ShaderNodeTexEnvironment")
    environment.image = bpy.data.images.load(path)
    world.node_tree.links.new(environment.outputs["Color"], background.inputs["Color"])
    scene.world = world
    return "world: HDRI %s strength %g (file's world %s not used)" % (bpy.path.basename(path), strength, was)


def render():
    """One still with one change in memory, timed. See the header of this file."""
    import os
    import time
    result_path, image_dir, variant, samples, backend = args[1:6]
    name_part = args[6] if len(args) > 6 else ""
    scene = bpy.context.scene
    c = scene.cycles
    hair = matching_objects(name_part)
    os.makedirs(image_dir, exist_ok=True)
    tag = os.path.splitext(os.path.basename(result_path))[0]

    # Outputs go to the image folder only (in memory; the file is never saved).
    output_path_was = scene.render.filepath
    scene.render.filepath = os.path.join(image_dir, tag + "_")
    redirected = []
    for node in file_output_nodes(compositor_tree(scene)):
        target = os.path.join(image_dir, "file_output_" + bpy.path.clean_name(node.name))
        if hasattr(node, "directory"):
            node.directory = target
        else:
            node.base_path = target
        redirected.append(node.name)

    if backend != "file":
        cprefs = bpy.context.preferences.addons["cycles"].preferences
        cprefs.compute_device_type = backend
        cprefs.get_devices_for_type(backend)
        for device in cprefs.devices:
            device.use = (device.type == backend)
    if samples.startswith("viewport"):
        # Stand-in for the Rendered viewport: its sampling and denoising, its size.
        size = samples.partition(":")[2]
        if size:
            scene.render.resolution_x, scene.render.resolution_y = (int(v) for v in size.split("x"))
            scene.render.resolution_percentage = 100
        c.samples = c.preview_samples
        c.use_adaptive_sampling = c.use_preview_adaptive_sampling
        c.adaptive_threshold = c.preview_adaptive_threshold
        c.adaptive_min_samples = 0
        c.use_denoising = c.use_preview_denoising
        c.denoiser = c.preview_denoiser
        c.time_limit = 0.0
    elif samples.startswith("file"):
        cap = samples.partition(":")[2]
        if cap:
            c.samples = min(c.samples, int(cap))
    else:
        c.samples = int(samples)
        c.use_adaptive_sampling = False
        c.time_limit = 0.0

    camera_text = "scene camera " + scene.camera.name if scene.camera else place_camera(scene, hair)
    hdri = args[7] if len(args) > 7 and not args[7].startswith("--") and args[7] != "keep_exr" else ""
    if hdri:
        camera_text += "\n" + use_hdri(scene, hdri)

    changed = []
    if variant == "hidden":
        for ob in hair:
            ob.hide_render = True
            changed.append(ob.name)
    elif variant == "opaque":
        for material in {slot.material for ob in hair for slot in ob.material_slots if slot.material}:
            if make_opaque(material):
                changed.append(material.name)
    elif variant == "haironly":
        for ob in scene.objects:
            if ob not in hair and not ob.hide_render and (
                    ob.type in RENDER_GEOMETRY or ob.instance_type == 'COLLECTION'):
                ob.hide_render = True
                changed.append(ob.name)
    elif variant == "noshadow":
        for ob in hair:
            ob.visible_shadow = False
            changed.append(ob.name)
    elif variant == "halfbounces":
        c.transparent_max_bounces //= 2
        changed.append("transparent_max_bounces=%d" % c.transparent_max_bounces)
    elif variant != "baseline":
        raise SystemExit("unknown variant " + variant)

    out = ["file=%s variant=%s samples=%s backend=%s hair objects=%d changed=%d" % (
        bpy.path.basename(bpy.data.filepath), variant, samples, backend, len(hair), len(changed))]
    out += cycles_settings_lines(scene)
    out.append("preferences: " + device_preferences_text())
    out.append("output path was %r; file output nodes redirected: %s" % (
        output_path_was, ", ".join(redirected) or "none"))
    out.append("BLENDER_FORK_DISABLE=%r" % os.environ.get("BLENDER_FORK_DISABLE", ""))
    out.append(camera_text)
    out.append("changed: " + ", ".join(changed[:40]))
    print("BENCH_RENDER preferences: " + device_preferences_text(), flush=True)

    print("BENCH_RENDER frame %d starts" % scene.frame_current, flush=True)
    start = time.perf_counter()
    bpy.ops.render.render(write_still=False)
    whole = time.perf_counter() - start
    print("BENCH_RENDER frame %d done: whole %.2f s, until render done %.2f s, save %.2f s" % (
        scene.frame_current, whole, whole, 0.0), flush=True)
    out.append("render call %.2f s" % whole)

    # "keep_exr" anywhere after the backend: also keep the full-size render as a 32-bit float
    # EXR (scene-linear, no view transform) in the image folder, for value-by-value comparison
    # with test_gpu_render.py compare.
    if "keep_exr" in args[6:]:
        settings = scene.render.image_settings
        settings.file_format = 'OPEN_EXR'
        settings.color_depth = '32'
        settings.exr_codec = 'ZIP'
        exr = os.path.join(image_dir, tag + "_full.exr")
        bpy.data.images["Render Result"].save_render(exr)
        out.append("full-size EXR " + exr)

    # A small picture to show that the variant did what it says.
    full = os.path.join(image_dir, tag + "_full.png")
    scene.render.image_settings.file_format = 'PNG'
    bpy.data.images["Render Result"].save_render(full)
    image = bpy.data.images.load(full)
    width, height = image.size
    if width > 960:
        image.scale(960, max(1, round(height * 960 / width)))
    image.filepath_raw = os.path.join(image_dir, tag + ".png")
    image.file_format = 'PNG'
    image.save()
    os.remove(full)
    with open(result_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def viewport():
    """Time until the Cycles Rendered viewport reaches its sample count. Needs a window and
    Blender started with --log "render,cycles" --log-level info --log-file <log_file>: Cycles
    logs "Rendering in main loop is done in <s> seconds." when a viewport session has finished
    all its samples (and denoising); this script watches the log for that line."""
    import re
    import time
    result_path, log_path = args[1], args[2]
    wait = float(args[3])
    variant = args[4]
    name_part = args[5] if len(args) > 5 else ""
    hdri = args[6] if len(args) > 6 else ""
    done_line = re.compile(r"Rendering in main loop is done in ([0-9.e+-]+) seconds")
    state = {"lines": []}

    def start():
        scene = bpy.context.scene
        hair = matching_objects(name_part)
        changed = apply_variant(variant, hair) if variant != "baseline" else []
        camera_text = "scene camera " + scene.camera.name if scene.camera else place_camera(scene, hair)
        if hdri:
            camera_text += "\n" + use_hdri(scene, hdri)
        window = bpy.context.window_manager.windows[0]
        areas = [a for a in window.screen.areas if a.type == 'VIEW_3D']
        area = max(areas, key=lambda a: a.width * a.height)
        space = area.spaces[0]
        space.region_3d.view_perspective = 'CAMERA'
        state["out"] = ["variant=%s hair objects=%d changed=%d" % (variant, len(hair), len(set(changed))),
                        "window %dx%d, 3D view %dx%d, overlays=%s" % (
                            window.width, window.height, area.width, area.height,
                            space.overlay.show_overlays),
                        camera_text]
        state["out"] += cycles_settings_lines(scene)
        state["out"].append("preferences: " + device_preferences_text())
        with open(log_path, "rb") as f:
            f.seek(0, 2)
            state["position"] = f.tell()
        state["start"] = time.perf_counter()
        space.shading.type = 'RENDERED'
        return None

    def poll():
        if "start" not in state:
            return 0.1
        with open(log_path, "rb") as f:
            f.seek(state["position"])
            text = f.read().decode("utf-8", "replace")
            state["position"] = f.tell()
        elapsed = time.perf_counter() - state["start"]
        for line in text.splitlines():
            match = done_line.search(line)
            if match:
                state["out"].append("viewport done: %.2f s after Rendered was set; Cycles render time %s s" % (
                    elapsed, match.group(1)))
                finish()
                return None
        if elapsed > wait:
            state["out"].append("viewport NOT done after %.0f s" % elapsed)
            finish()
            return None
        return 0.1

    def finish():
        with open(result_path, "w", encoding="utf-8") as f:
            f.write("\n".join(state["out"]) + "\n")
        bpy.app.timers.register(lambda: bpy.ops.wm.quit_blender(), first_interval=0.1)

    bpy.app.timers.register(start, first_interval=2.0)
    bpy.app.timers.register(poll, first_interval=2.5)


if mode == "viewport":
    viewport()
elif mode == "inspect":
    inspect()
elif mode == "settings":
    settings()
elif mode == "play":
    play()
elif mode == "render":
    render()
else:
    raise SystemExit("first argument must be 'inspect', 'settings', 'play' or 'render'")
