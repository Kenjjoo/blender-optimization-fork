# Check for the fork change "cycles_shadow_skip_unused_nodes": shadow rays skip the shader nodes
# that cannot change how much light a surface lets through. The image must not change.
#
# Builds a scene of layered, partly transparent cards over a floor, so that shadow rays cross
# several transparent surfaces, with one material per case the change has to get right. Render
# it with the change on and off and compare the two images value by value:
#
#   blender -b --factory-startup --python fork/tests/test_shadow_skip.py -- render on.exr CPU 64
#   set BLENDER_FORK_DISABLE=cycles_shadow_skip_unused_nodes
#   blender -b --factory-startup --python fork/tests/test_shadow_skip.py -- render off.exr CPU 64
#   blender -b --factory-startup --python fork/tests/test_gpu_render.py -- compare on.exr off.exr
#
# Expected: 0 differing values on the CPU. Device: CPU, CUDA or OPTIX (a GPU render differs
# from itself in the last digits between runs, so only the CPU comparison is exact).
#
# The materials, one stack of cards each:
#   principled_alpha   Principled with colour, roughness and normal map textures and a texture
#                      on Alpha: the textures other than alpha are skipped on shadow rays
#   add_translucent    Principled + Translucent added, mixed 50% with Transparent (the structure
#                      of the hair card materials the change was written for)
#   mix_factor         Principled mixed with a coloured Transparent by a texture factor
#   shared_texture     one texture on both Base Color and Alpha: must not be skipped
#   transmission       Principled with transmission: left as in stock
#   diffuse_bevel      Diffuse with a Bevel node on Normal, mixed with Transparent: the Bevel
#                      node traces rays and must not be skipped
#   thin_wall          Principled, thin wall, transmission and alpha: left as in stock
#   opaque             plain Principled, no transparency: blocks the light
import math
import os
import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
mode = args[0]


def make_image(name, pixel):
    """A 128 x 128 image computed from a formula, the same on every run."""
    size = 128
    image = bpy.data.images.new(name, size, size, alpha=False)
    values = []
    for y in range(size):
        for x in range(size):
            values.extend(pixel(x / size, y / size))
    image.pixels.foreach_set(values)
    # Save and load it again: a render in the background does not see pixels that were only
    # set in memory, the cards would all render with black textures.
    path = os.path.join(bpy.app.tempdir, "shadow_skip_" + name + ".png")
    image.filepath_raw = path
    image.file_format = 'PNG'
    image.save()
    bpy.data.images.remove(image)
    image = bpy.data.images.load(path)
    image.colorspace_settings.name = 'Non-Color'
    return image


def stripes(u, v):
    # Strands along v with soft edges, thinner towards the tip: values from 0 to 1.
    strand = 0.5 + 0.5 * math.sin(u * math.pi * 14.0)
    value = max(0.0, min(1.0, (strand - 0.25 - 0.5 * v) * 3.0))
    return (value, value, value, 1.0)


def colours(u, v):
    return (0.2 + 0.7 * u, 0.3 + 0.5 * v, 0.9 - 0.6 * u * v, 1.0)


def normals(u, v):
    return (0.5 + 0.3 * math.sin(u * 40.0), 0.5 + 0.3 * math.cos(v * 40.0), 1.0, 1.0)


def new_material(name, build):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(build(nodes, links), output.inputs["Surface"])
    return material


def build_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    images = {
        "alpha": make_image("alpha", stripes),
        "colour": make_image("colour", colours),
        "normal": make_image("normal", normals),
    }

    def texture(nodes, key):
        node = nodes.new("ShaderNodeTexImage")
        node.image = images[key]
        return node

    def normal_map(nodes, links):
        node = nodes.new("ShaderNodeNormalMap")
        links.new(texture(nodes, "normal").outputs["Color"], node.inputs["Color"])
        return node

    def principled_alpha(nodes, links):
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        colour = texture(nodes, "colour")
        links.new(colour.outputs["Color"], bsdf.inputs["Base Color"])
        separate = nodes.new("ShaderNodeSeparateColor")
        links.new(colour.outputs["Color"], separate.inputs["Color"])
        links.new(separate.outputs[1], bsdf.inputs["Roughness"])
        links.new(normal_map(nodes, links).outputs["Normal"], bsdf.inputs["Normal"])
        links.new(texture(nodes, "alpha").outputs["Color"], bsdf.inputs["Alpha"])
        return bsdf.outputs[0]

    def add_translucent(nodes, links):
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        colour = texture(nodes, "colour")
        links.new(colour.outputs["Color"], bsdf.inputs["Base Color"])
        links.new(texture(nodes, "alpha").outputs["Color"], bsdf.inputs["Alpha"])
        translucent = nodes.new("ShaderNodeBsdfTranslucent")
        links.new(colour.outputs["Color"], translucent.inputs["Color"])
        links.new(normal_map(nodes, links).outputs["Normal"], translucent.inputs["Normal"])
        add = nodes.new("ShaderNodeAddShader")
        links.new(bsdf.outputs[0], add.inputs[0])
        links.new(translucent.outputs[0], add.inputs[1])
        mix = nodes.new("ShaderNodeMixShader")
        mix.inputs["Fac"].default_value = 0.5
        links.new(add.outputs[0], mix.inputs[1])
        links.new(nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[2])
        return mix.outputs[0]

    def mix_factor(nodes, links):
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        colour = texture(nodes, "colour")
        links.new(colour.outputs["Color"], bsdf.inputs["Base Color"])
        links.new(normal_map(nodes, links).outputs["Normal"], bsdf.inputs["Normal"])
        transparent = nodes.new("ShaderNodeBsdfTransparent")
        links.new(colour.outputs["Color"], transparent.inputs["Color"])
        mix = nodes.new("ShaderNodeMixShader")
        links.new(texture(nodes, "alpha").outputs["Color"], mix.inputs["Fac"])
        links.new(transparent.outputs[0], mix.inputs[1])
        links.new(bsdf.outputs[0], mix.inputs[2])
        return mix.outputs[0]

    def shared_texture(nodes, links):
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        shared = texture(nodes, "alpha")
        links.new(shared.outputs["Color"], bsdf.inputs["Base Color"])
        links.new(shared.outputs["Color"], bsdf.inputs["Alpha"])
        return bsdf.outputs[0]

    def transmission(nodes, links):
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Transmission Weight"].default_value = 0.6
        bsdf.inputs["Roughness"].default_value = 0.0
        bsdf.inputs["IOR"].default_value = 1.0
        links.new(texture(nodes, "colour").outputs["Color"], bsdf.inputs["Base Color"])
        links.new(texture(nodes, "alpha").outputs["Color"], bsdf.inputs["Alpha"])
        return bsdf.outputs[0]

    def diffuse_bevel(nodes, links):
        diffuse = nodes.new("ShaderNodeBsdfDiffuse")
        links.new(texture(nodes, "colour").outputs["Color"], diffuse.inputs["Color"])
        bevel = nodes.new("ShaderNodeBevel")
        bevel.inputs["Radius"].default_value = 0.05
        links.new(bevel.outputs["Normal"], diffuse.inputs["Normal"])
        mix = nodes.new("ShaderNodeMixShader")
        links.new(texture(nodes, "alpha").outputs["Color"], mix.inputs["Fac"])
        links.new(nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
        links.new(diffuse.outputs[0], mix.inputs[2])
        return mix.outputs[0]

    def thin_wall(nodes, links):
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Transmission Weight"].default_value = 1.0
        bsdf.inputs["Roughness"].default_value = 0.0
        if "Thin Wall" in bsdf.inputs:
            bsdf.inputs["Thin Wall"].default_value = True
        links.new(texture(nodes, "alpha").outputs["Color"], bsdf.inputs["Alpha"])
        return bsdf.outputs[0]

    def opaque(nodes, links):
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        links.new(texture(nodes, "colour").outputs["Color"], bsdf.inputs["Base Color"])
        return bsdf.outputs[0]

    builders = [principled_alpha, add_translucent, mix_factor, shared_texture,
                transmission, diffuse_bevel, thin_wall, opaque]

    bpy.ops.mesh.primitive_plane_add(size=30.0)
    floor = bpy.context.active_object
    floor.data.materials.append(new_material("floor", opaque))

    # One stack of six cards per material, in two rows of four. The cards of a stack are
    # tilted a little differently, so a shadow ray crosses several of them.
    layers = 6
    for index, build in enumerate(builders):
        material = new_material(build.__name__, build)
        centre_x = (index % 4 - 1.5) * 2.4
        centre_y = (index // 4 - 0.5) * 3.0
        for layer in range(layers):
            bpy.ops.mesh.primitive_plane_add(
                size=1.6,
                location=(centre_x + 0.05 * layer, centre_y, 0.5 + 0.22 * layer),
                rotation=(0.12 * layer - 0.3, 0.08 * layer, 0.35 * layer))
            bpy.context.active_object.data.materials.append(material)

    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", 'SUN'))
    sun.data.energy = 5.0
    sun.data.angle = 0.02
    sun.rotation_euler = (0.5, 0.15, 0.4)
    scene.collection.objects.link(sun)
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    camera.data.lens = 24.0
    camera.location = (0.0, -6.5, 7.0)
    camera.rotation_euler = (0.72, 0.0, 0.0)
    scene.collection.objects.link(camera)
    scene.camera = camera
    world = bpy.data.worlds.new("World")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.5, 0.55, 0.6, 1.0)
    scene.world = world
    return scene


def render():
    out_path = args[1]
    device = args[2]
    samples = int(args[3]) if len(args) > 3 else 64

    scene = build_scene()
    scene.render.engine = 'CYCLES'
    cycles = scene.cycles
    cycles.samples = samples
    cycles.use_adaptive_sampling = False
    cycles.use_denoising = False
    cycles.seed = 7
    cycles.max_bounces = 6
    cycles.transparent_max_bounces = 16
    scene.render.resolution_x = 480
    scene.render.resolution_y = 320
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'OPEN_EXR'
    scene.render.image_settings.color_depth = '32'
    scene.render.image_settings.exr_codec = 'ZIP'
    scene.render.filepath = out_path

    enabled = []
    if device == 'CPU':
        cycles.device = 'CPU'
    else:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        prefs.compute_device_type = device
        prefs.get_devices()
        for entry in prefs.devices:
            entry.use = (entry.type == device)
            if entry.use:
                enabled.append(entry.name)
        cycles.device = 'GPU'
        if not enabled:
            print("SHADOW_SKIP_RENDER device=%s: NO DEVICE OF THIS TYPE, not rendered" % device)
            return

    begin = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    print("SHADOW_SKIP_RENDER device=%s enabled=%s samples=%d time=%.2f s BLENDER_FORK_DISABLE=%r hash=%s" % (
        device, enabled, samples, time.perf_counter() - begin,
        os.environ.get("BLENDER_FORK_DISABLE", ""), bpy.app.build_hash.decode(errors="replace")))


if mode == "render":
    render()
else:
    raise SystemExit("first argument must be 'render'; compare images with test_gpu_render.py")
