# Attributes the per-frame evaluation cost of a real .blend file to its parts. Never saves.
#
#   blender -b --enable-autoexec <file.blend> --python fork/tests/bench_real_scene_breakdown.py \
#       -- <result.txt> [frame_count]
#
# Measures the time per frame, then repeats the measurement with one kind of thing switched off
# in memory (a modifier type hidden in the viewport, all drivers muted, ...). The difference to
# the baseline is roughly what that kind of thing costs. Changes are in memory only.
import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
result_path = args[0]
frame_count = int(args[1]) if len(args) > 1 else 24

scene = bpy.context.scene
out = []


def measure():
    first = scene.frame_start
    scene.frame_set(first)
    bpy.context.evaluated_depsgraph_get()
    for i in range(1, 5):
        scene.frame_set(first + i)
    samples = []
    for i in range(5, 5 + frame_count):
        t0 = time.perf_counter()
        scene.frame_set(first + i)
        samples.append((time.perf_counter() - t0) * 1000.0)
    samples.sort()
    return samples[len(samples) // 2]


baseline = measure()
baseline_again = measure()
out.append("baseline median_ms=%.2f (repeat %.2f)" % (baseline, baseline_again))
baseline = min(baseline, baseline_again)

meshes = [ob for ob in scene.objects if ob.type == 'MESH']
types = sorted({mod.type for ob in meshes for mod in ob.modifiers})
for mod_type in types:
    changed = []
    for ob in meshes:
        for mod in ob.modifiers:
            if mod.type == mod_type and mod.show_viewport:
                mod.show_viewport = False
                changed.append(mod)
    if not changed:
        continue
    cost = measure()
    out.append("without %-18s (%3d modifiers) median_ms=%.2f  saves=%.2f" % (
        mod_type, len(changed), cost, baseline - cost))
    for mod in changed:
        mod.show_viewport = True

# All modifiers off: what is left is animation, drivers, rigs and shape keys.
changed = []
for ob in meshes:
    for mod in ob.modifiers:
        if mod.show_viewport:
            mod.show_viewport = False
            changed.append(mod)
no_modifiers = measure()
out.append("without ALL modifiers (%d) median_ms=%.2f  saves=%.2f" % (
    len(changed), no_modifiers, baseline - no_modifiers))

# Additionally mute all drivers.
muted = []
for collection in (bpy.data.objects, bpy.data.shape_keys, bpy.data.armatures, bpy.data.meshes,
                   bpy.data.materials, bpy.data.node_groups):
    for id_block in collection:
        adt = getattr(id_block, "animation_data", None)
        if adt is None:
            continue
        for fcu in adt.drivers:
            if not fcu.mute:
                fcu.mute = True
                muted.append(fcu)
no_drivers = measure()
out.append("without ALL modifiers and with %d drivers muted median_ms=%.2f  drivers_save=%.2f" % (
    len(muted), no_drivers, no_modifiers - no_drivers))

# Additionally mute shape keys.
keys_muted = []
for key in bpy.data.shape_keys:
    for kb in key.key_blocks:
        if not kb.mute:
            kb.mute = True
            keys_muted.append(kb)
no_keys = measure()
out.append("... and with %d shape keys muted median_ms=%.2f  shape_keys_save=%.2f" % (
    len(keys_muted), no_keys, no_drivers - no_keys))
out.append("remaining (animation, rigs, constraints, object updates) median_ms=%.2f" % no_keys)

with open(result_path, "w") as f:
    f.write("\n".join(out) + "\n")
