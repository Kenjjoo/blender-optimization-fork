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


def apply_variant(variant, hair):
    changed = []
    materials = {slot.material for ob in hair for slot in ob.material_slots if slot.material}
    if variant == "hidden":
        for ob in hair:
            ob.hide_set(True)
            changed.append(ob.name)
    elif variant == "opaque":
        for material in materials:
            for link in material_alpha_links(material):
                socket = link.to_socket
                material.node_tree.links.remove(link)
                socket.default_value = 1.0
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


if mode == "inspect":
    inspect()
elif mode == "play":
    play()
else:
    raise SystemExit("first argument must be 'inspect' or 'play'")
