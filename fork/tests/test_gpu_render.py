# Does this build render with Cycles on the GPU, and does it give the same image as official
# Blender? Builds a small scene, renders it on the requested device and saves the image as
# 32-bit EXR. Run it on the fork and on the official build, then compare the two images.
#
#   blender -b --factory-startup --log cycles --log-level info \
#       --python fork/tests/test_gpu_render.py -- render <out.exr> <OPTIX|CUDA|HIP|CPU> [samples]
#   blender -b --factory-startup --python fork/tests/test_gpu_render.py -- compare <a.exr> <b.exr>
#
# "render" prints one line starting with GPU_RENDER: the device asked for, the devices Cycles
# enabled, and the render time. The log (--log cycles) shows which kernels were really used:
# a line "Using ... CPU kernels" or "unable to use CUDA" means it fell back to the CPU.
# "compare" prints the number of differing values and the largest difference.
#
# The scene has a diffuse floor, a glossy sphere, a glass monkey, a subsurface cube, an
# emissive strip and a volume cube, so the usual kernel features run.
import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
mode = args[0]


def material(name, build):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    build(nodes, links, out)
    return mat


def principled(**values):
    def build(nodes, links, out):
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        for key, value in values.items():
            bsdf.inputs[key].default_value = value
        links.new(bsdf.outputs[0], out.inputs["Surface"])
    return build


def render():
    out_path = args[1]
    device = args[2]
    samples = int(args[3]) if len(args) > 3 else 64

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    bpy.ops.mesh.primitive_plane_add(size=12.0)
    bpy.context.active_object.data.materials.append(
        material("Floor", principled(**{"Base Color": (0.6, 0.6, 0.62, 1.0), "Roughness": 0.6})))

    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.8, location=(-1.6, 0.0, 0.8))
    sphere = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    sphere.data.materials.append(
        material("Glossy", principled(**{"Base Color": (0.8, 0.3, 0.1, 1.0), "Metallic": 1.0, "Roughness": 0.25})))
    # No particle hair here: the hair of a newly created system is distributed differently
    # on every run, also in official Blender, which would make every comparison fail.

    bpy.ops.mesh.primitive_monkey_add(size=1.3, location=(0.4, -0.2, 0.85))
    bpy.ops.object.shade_smooth()
    bpy.context.active_object.data.materials.append(
        material("Glass", principled(**{"Transmission Weight": 1.0, "Roughness": 0.05, "IOR": 1.45})))

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(2.2, 0.3, 0.5))
    bpy.context.active_object.data.materials.append(
        material("Skin", principled(**{"Base Color": (0.8, 0.5, 0.4, 1.0), "Subsurface Weight": 1.0,
                                       "Subsurface Scale": 0.2})))

    def emission(nodes, links, out):
        node = nodes.new("ShaderNodeEmission")
        node.inputs["Color"].default_value = (0.3, 0.6, 1.0, 1.0)
        node.inputs["Strength"].default_value = 6.0
        links.new(node.outputs[0], out.inputs["Surface"])

    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0.0, 2.2, 1.2), rotation=(1.3, 0.0, 0.0))
    strip = bpy.context.active_object
    strip.scale = (3.0, 0.3, 1.0)
    strip.data.materials.append(material("Light", emission))

    def volume(nodes, links, out):
        coord = nodes.new("ShaderNodeTexCoord")
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 6.0
        multiply = nodes.new("ShaderNodeMath")
        multiply.operation = 'MULTIPLY'
        multiply.inputs[1].default_value = 4.0
        scatter = nodes.new("ShaderNodeVolumeScatter")
        links.new(coord.outputs["Object"], noise.inputs["Vector"])
        links.new(noise.outputs["Fac"], multiply.inputs[0])
        links.new(multiply.outputs[0], scatter.inputs["Density"])
        links.new(scatter.outputs[0], out.inputs["Volume"])

    bpy.ops.mesh.primitive_cube_add(size=1.2, location=(-0.2, -1.8, 0.7))
    bpy.context.active_object.data.materials.append(material("Fog", volume))

    light = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", 'SUN'))
    light.data.energy = 3.0
    light.rotation_euler = (0.7, 0.2, 0.5)
    scene.collection.objects.link(light)
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    camera.location = (0.5, -7.0, 3.2)
    camera.rotation_euler = (1.2, 0.0, 0.05)
    scene.collection.objects.link(camera)
    scene.camera = camera
    world = bpy.data.worlds.new("World")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.06, 0.08, 1.0)
    scene.world = world

    scene.render.engine = 'CYCLES'
    cycles = scene.cycles
    cycles.samples = samples
    cycles.use_adaptive_sampling = False
    cycles.use_denoising = False
    cycles.seed = 11
    cycles.volume_bounces = 2
    scene.render.resolution_x = 480
    scene.render.resolution_y = 320
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'OPEN_EXR'
    scene.render.image_settings.color_depth = '32'
    scene.render.image_settings.exr_codec = 'ZIP'
    scene.render.filepath = out_path

    prefs = bpy.context.preferences.addons['cycles'].preferences
    enabled = []
    if device == 'CPU':
        cycles.device = 'CPU'
    else:
        prefs.compute_device_type = device
        prefs.get_devices()
        for entry in prefs.devices:
            entry.use = (entry.type == device)
            if entry.use:
                enabled.append(entry.name)
        cycles.device = 'GPU'
        if not enabled:
            print("GPU_RENDER device=%s: NO DEVICE OF THIS TYPE, not rendered" % device)
            return

    begin = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    print("GPU_RENDER device=%s enabled=%s samples=%d time=%.2f s version=%s hash=%s" % (
        device, enabled, samples, time.perf_counter() - begin, bpy.app.version_string,
        bpy.app.build_hash.decode(errors="replace")))


def compare():
    a = bpy.data.images.load(args[1])
    b = bpy.data.images.load(args[2])
    if tuple(a.size) != tuple(b.size) or a.channels != b.channels:
        print("GPU_COMPARE different sizes: %s %s" % (tuple(a.size), tuple(b.size)))
        return
    pa = [0.0] * (a.size[0] * a.size[1] * a.channels)
    pb = list(pa)
    a.pixels.foreach_get(pa)
    b.pixels.foreach_get(pb)
    differing = 0
    largest = 0.0
    total = 0.0
    total_difference = 0.0
    for va, vb in zip(pa, pb):
        total += va
        if va != vb:
            differing += 1
            largest = max(largest, abs(va - vb))
            total_difference += abs(va - vb)
    print("GPU_COMPARE values=%d differing=%d largest_difference=%g mean_value=%g "
          "mean_difference=%g" % (
              len(pa), differing, largest, total / max(1, len(pa)),
              total_difference / max(1, len(pa))))


if mode == "render":
    render()
elif mode == "compare":
    compare()
else:
    raise SystemExit("first argument must be 'render' or 'compare'")
