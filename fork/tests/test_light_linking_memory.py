# Reproduction and check for Blender issue #166866: memory use rising after a collection of
# hidden, heavy objects is assigned as a Light Linking receiver collection.
#
#   blender -b --factory-startup --python fork/tests/test_light_linking_memory.py -- <result.txt>
#
# Builds a rig with many subdivided outfit meshes in a collection that is excluded from the view
# layer, then makes that collection the Light Linking receiver collection of a light. Reports the
# memory of the process and whether the hidden meshes were evaluated (subdivided) at each step,
# and over a number of frame changes afterwards.
import ctypes
import ctypes.wintypes
import sys
import time

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
args = sys.argv[sys.argv.index("--") + 2:]
MESHES = int(args[0]) if args else 60
out = []


class Counters(ctypes.Structure):
    _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def memory_mb():
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    get_process = ctypes.windll.kernel32.GetCurrentProcess
    get_process.restype = ctypes.wintypes.HANDLE
    info = ctypes.windll.psapi.GetProcessMemoryInfo
    info.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(Counters), ctypes.wintypes.DWORD]
    info(get_process(), ctypes.byref(counters), counters.cb)
    return counters.PagefileUsage / (1024.0 * 1024.0)


if bpy.app.background:
    bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
view_layer = bpy.context.view_layer

arm = bpy.data.armatures.new("Rig")
rig = bpy.data.objects.new("Rig", arm)
scene.collection.objects.link(rig)
view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='EDIT')
for i in range(3):
    bone = arm.edit_bones.new("b%d" % i)
    bone.head = (0.0, 0.0, i)
    bone.tail = (0.0, 0.0, i + 1.0)
bpy.ops.object.mode_set(mode='OBJECT')
for i, pbone in enumerate(rig.pose.bones):
    pbone.rotation_mode = 'XYZ'
    pbone.rotation_euler = (0.0, 0.0, 0.0)
    pbone.keyframe_insert("rotation_euler", frame=1)
    pbone.rotation_euler = (0.3, 0.1 * i, 0.2)
    pbone.keyframe_insert("rotation_euler", frame=60)

outfits = bpy.data.collections.new("Outfits")
scene.collection.children.link(outfits)

# One base mesh of about 16,000 vertices, copied for every outfit piece.
bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=128)
template = bpy.context.active_object
template_mesh = template.data
bpy.data.objects.remove(template)
base_vertices = len(template_mesh.vertices)

hidden = []
for index in range(MESHES):
    mesh = template_mesh.copy()
    ob = bpy.data.objects.new("Outfit%02d" % index, mesh)
    outfits.objects.link(ob)
    ob.location = (index % 10, index // 10, 0.0)
    for bone in ("b0", "b1", "b2"):
        group = ob.vertex_groups.new(name=bone)
        group.add(list(range(0, base_vertices, 3)), 0.5, 'REPLACE')
    ob.modifiers.new("Armature", 'ARMATURE').object = rig
    ob.modifiers.new("Subdivision", 'SUBSURF').levels = 2
    ob.parent = rig
    hidden.append(ob)

light_data = bpy.data.lights.new("Key", 'POINT')
light = bpy.data.objects.new("Key", light_data)
scene.collection.objects.link(light)
bpy.ops.mesh.primitive_cube_add()

view_layer.layer_collection.children["Outfits"].exclude = True
depsgraph = bpy.context.evaluated_depsgraph_get()


def state(label):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    in_graph = 0
    evaluated = 0
    for ob in hidden:
        ob_eval = ob.evaluated_get(depsgraph)
        if not ob_eval.is_evaluated:
            continue
        in_graph += 1
        if ob_eval.data is not None and len(ob_eval.data.vertices) > base_vertices:
            evaluated += 1
    out.append("%-44s memory=%8.0f MB   hidden meshes in graph=%d   subdivided=%d" % (
        label, memory_mb(), in_graph, evaluated))


out.append("meshes=%d base_vertices=%d total_base_vertices=%d" % (
    MESHES, base_vertices, MESHES * base_vertices))


def write():
    with open(result_path, "w") as f:
        f.write("\n".join(out) + "\n")


def run_background():
    state("built, outfits excluded")
    scene.frame_set(2)
    state("after one frame change")

    light.light_linking.receiver_collection = outfits
    t0 = time.perf_counter()
    state("receiver collection assigned")
    out.append("   update took %.2f s" % (time.perf_counter() - t0))

    t0 = time.perf_counter()
    for frame in range(3, 23):
        scene.frame_set(frame)
    out.append("   20 frame changes took %.2f s" % (time.perf_counter() - t0))
    state("after 20 frame changes")
    for frame in range(23, 43):
        scene.frame_set(frame)
    state("after 40 frame changes")

    light.light_linking.receiver_collection = None
    state("receiver collection removed")
    scene.frame_set(50)
    state("after one more frame change")
    write()


# With a window: the same steps spread over time, so the viewport draws in between.
#   blender --factory-startup --python ... -- <result.txt> <meshes> <SOLID|MATERIAL|RENDERED> [engine]
def run_window():
    shading = args[1] if len(args) > 1 else 'SOLID'
    if len(args) > 2:
        scene.render.engine = args[2]
    steps = []

    def set_shading():
        for area in bpy.context.window_manager.windows[0].screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces[0].shading.type = shading
        out.append("viewport shading=%s engine=%s" % (shading, scene.render.engine))

    def assign():
        light.light_linking.receiver_collection = outfits

    def remove():
        light.light_linking.receiver_collection = None

    def step_frame():
        scene.frame_set(scene.frame_current + 1)

    steps.append((2.0, set_shading, None))
    steps.append((4.0, None, "built, outfits excluded"))
    steps.append((0.1, assign, None))
    for i in range(8):
        steps.append((2.0, None, "receiver assigned, +%d s" % (2 * (i + 1))))
    for i in range(10):
        steps.append((0.3, step_frame, None))
    steps.append((2.0, None, "after 10 frame changes"))
    steps.append((0.1, remove, None))
    steps.append((4.0, None, "receiver removed, +4 s"))

    def tick():
        if not steps:
            write()
            bpy.ops.wm.quit_blender()
            return None
        delay, action, label = steps.pop(0)
        if action:
            action()
        if label:
            state(label)
            write()
        return steps[0][0] if steps else 0.5

    bpy.app.timers.register(tick, first_interval=3.0)


if bpy.app.background:
    run_background()
else:
    run_window()
