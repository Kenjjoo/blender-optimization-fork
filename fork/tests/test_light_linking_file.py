# Check for Blender issue #166866 on an existing file: memory use after a collection is assigned
# as the Light Linking receiver collection of a light. Never saves.
#
#   blender --factory-startup --disable-autoexec <file.blend> \
#       --python fork/tests/test_light_linking_file.py -- <result.txt> <collection name> \
#       <SOLID|MATERIAL|RENDERED> [assign|baseline] [limit_gb]
#
# A point light is added in memory. With "assign" (default) the named collection becomes its
# receiver collection after a few seconds; with "baseline" nothing is assigned, to see what the
# viewport mode alone costs. The memory of the process is written every two seconds. Blender
# quits when the memory passes the limit (default 24 GB), so the test cannot fill the machine.
import ctypes
import ctypes.wintypes
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
result_path = args[0]
collection_name = args[1]
shading = args[2]
assign = (args[3] if len(args) > 3 else "assign") == "assign"
limit_mb = float(args[4]) * 1024.0 if len(args) > 4 else 24.0 * 1024.0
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


def write():
    with open(result_path, "w") as f:
        f.write("\n".join(out) + "\n")


def images_loaded():
    return sum(1 for image in bpy.data.images if image.has_data)


def record(label):
    out.append("%-34s memory=%8.0f MB   images loaded=%d of %d" % (
        label, memory_mb(), images_loaded(), len(bpy.data.images)))
    write()


scene = bpy.context.scene
collection = bpy.data.collections[collection_name]
light = bpy.data.objects.new("ForkTestLight", bpy.data.lights.new("ForkTestLight", 'POINT'))
scene.collection.objects.link(light)
light.location = (0.0, -2.0, 2.0)

state = {"time": 0.0, "assigned": False}


def tick():
    state["time"] += 2.0
    t = state["time"]
    if t == 2.0:
        for area in bpy.context.window_manager.windows[0].screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces[0].shading.type = shading
        view_layer = bpy.context.view_layer
        in_layer = set(ob.name for ob in view_layer.objects)
        members = list(collection.all_objects)
        visible = sum(1 for ob in members if ob.name in in_layer and ob.visible_get())
        out.append("file=%s" % bpy.path.basename(bpy.data.filepath))
        out.append("shading=%s engine=%s mode=%s" % (
            shading, scene.render.engine, "assign" if assign else "baseline"))
        out.append("collection=%s objects=%d visible in viewport=%d" % (
            collection.name, len(members), visible))
        write()
        return 2.0
    if memory_mb() > limit_mb:
        record("STOPPED at the memory limit, +%d s" % t)
        bpy.ops.wm.quit_blender()
        return None
    if t == 12.0:
        record("before, +%d s" % t)
        if assign:
            light.light_linking.receiver_collection = collection
            state["assigned"] = True
        return 2.0
    if t > 12.0:
        record("%s, +%d s" % ("receiver assigned" if assign else "baseline", t - 12.0))
    if t >= 52.0:
        bpy.ops.wm.quit_blender()
        return None
    return 2.0


bpy.app.timers.register(tick, first_interval=2.0)
