# Benchmark and value dump for the particle hair in an existing .blend file. Never saves.
#
#   blender -b --factory-startup --disable-autoexec <file.blend> \
#       --python fork/tests/bench_hair_file.py -- <result.txt>
#
# Every hair emitter is tagged as changed and the scene re-evaluated, which is what a pose change
# causes. Reported: the time per re-evaluation, the particle modifier time per object, and a dump
# of evaluated values (<result>.bin) for compare_float_dumps.py.
import os
import struct
import sys
import time

import bpy

result_path = sys.argv[sys.argv.index("--") + 1]
dump = open(os.path.splitext(result_path)[0] + ".bin", "wb")
out = []
scene = bpy.context.scene
emitters = [ob for ob in scene.objects if ob.type == 'MESH' and ob.particle_systems]
depsgraph = bpy.context.evaluated_depsgraph_get()


# A pose change is what happens during animation. Tagging the emitter objects directly would
# also re-copy them inside Blender, which does not happen in normal playback.
rigs = [ob for ob in scene.objects if ob.type == "ARMATURE" and ob.pose and len(ob.pose.bones)]
nudge_state = [0]


def reevaluate():
    nudge_state[0] += 1
    if rigs:
        for rig in rigs:
            bone = rig.pose.bones[0]
            bone.location[0] = 0.001 * (nudge_state[0] % 5)
    else:
        for ob in emitters:
            ob.update_tag(refresh={"DATA"})
    t0 = time.perf_counter()
    bpy.context.view_layer.update()
    return (time.perf_counter() - t0) * 1000.0


def record(label):
    for ob in emitters:
        ob_eval = ob.evaluated_get(depsgraph)
        values = []
        mesh = ob_eval.data
        co = [0.0] * (len(mesh.vertices) * 3)
        mesh.vertices.foreach_get("co", co)
        values.extend(co)
        for psys in ob_eval.particle_systems:
            if psys.settings.type != 'HAIR':
                continue
            steps = 2 ** psys.settings.display_step
            total = len(psys.particles) + len(psys.child_particles)
            for index in range(0, total, max(1, total // 300)):
                for step in range(steps + 1):
                    values.extend(psys.co_hair(ob_eval, particle_no=index, step=step))
        name = ("%s %s" % (label, ob.name)).encode()
        dump.write(struct.pack("ii", len(name), len(values)) + name)
        dump.write(struct.pack("%df" % len(values), *values))


for i in range(3):
    reevaluate()
record("rest")

samples = []
modifier_ms = {}
for i in range(12):
    samples.append(reevaluate())
    for ob in emitters:
        ob_eval = ob.evaluated_get(depsgraph)
        t = sum(m.execution_time for m in ob_eval.modifiers if m.type == 'PARTICLE_SYSTEM') * 1000.0
        modifier_ms.setdefault(ob.name, []).append(t)
samples.sort()

# A second state: step a few frames, in case the file is animated.
scene.frame_set(scene.frame_start + 5)
record("frame+5")

systems = sum(len(ob.particle_systems) for ob in emitters)
out.append("file=%s" % os.path.basename(bpy.data.filepath))
out.append("emitters=%d hair_systems=%d" % (len(emitters), systems))
out.append("reevaluate_ms median=%.2f min=%.2f" % (samples[len(samples) // 2], samples[0]))
for name, values in sorted(modifier_ms.items(), key=lambda item: -sorted(item[1])[len(item[1]) // 2]):
    values.sort()
    ob = bpy.data.objects[name]
    out.append("  particle_modifiers_ms=%.2f systems=%d verts=%d %s" % (
        values[len(values) // 2], len(ob.particle_systems), len(ob.data.vertices), name))

dump.close()
with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
