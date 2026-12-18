# Check for the fork change "cycles_dlss_lazy_check": the Cycles device search no longer asks
# the NVIDIA driver whether DLSS is supported (about a second); that is asked the first time the
# interface or a render needs it.
#
#   blender -b --factory-startup --python fork/tests/test_dlss_lazy_check.py
#
# Runs the measurement in this Blender (change on) and in a second Blender started with
# BLENDER_FORK_DISABLE=cycles_dlss_lazy_check (change off, as stock), then compares:
#   - the time of the first device search (the change should save about a second);
#   - item 9 of each device from `_cycles.available_devices` (DLSS support), before and after
#     DLSS was asked for: with the change on it is False until asked, then the same as stock;
#   - `_cycles.device_supports_dlss` and the Cycles add-on's `has_dlss_gpu_devices`: must give
#     the same answer as stock.
#
# Needs a build with DLSS (`_cycles.with_dlss`) and an NVIDIA card, otherwise it only reports
# that. Uses no GPU rendering: it asks the driver about the card, nothing more.
# Preferences are changed in memory only (background mode never saves them).
import json
import os
import subprocess
import sys
import time

import bpy
import _cycles


def measure():
    result = {"with_dlss": _cycles.with_dlss}
    start = time.perf_counter()
    devices = _cycles.available_devices("CUDA")
    result["search_s"] = time.perf_counter() - start
    gpus = [d for d in devices if d[1] != 'CPU']
    result["gpus"] = [d[0] for d in gpus]
    result["item9_before"] = [d[9] for d in gpus]
    asked = []
    for d in gpus:
        start = time.perf_counter()
        asked.append((_cycles.device_supports_dlss(d[2]), time.perf_counter() - start))
    result["asked"] = asked
    result["item9_after"] = [d[9] for d in _cycles.available_devices("CUDA") if d[1] != 'CPU']

    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = 'CUDA'
    prefs.refresh_devices()
    for entry in prefs.devices:
        entry.use = entry.type == 'CUDA'
    result["has_dlss_gpu_devices"] = prefs.has_dlss_gpu_devices()
    return result


if "--child" in sys.argv:
    print("DLSS_RESULT " + json.dumps(measure()))
    sys.exit(0)

on = measure()
env = dict(os.environ, BLENDER_FORK_DISABLE="cycles_dlss_lazy_check")
child = subprocess.run(
    [bpy.app.binary_path, "-b", "--factory-startup", "--python", __file__, "--", "--child"],
    env=env, capture_output=True, text=True, encoding="utf8", errors="replace")
off = None
for line in child.stdout.splitlines():
    if line.startswith("DLSS_RESULT "):
        off = json.loads(line[len("DLSS_RESULT "):])
if off is None:
    print(child.stdout[-3000:], child.stderr[-3000:])
    print("FAIL: the run with the change off gave no result")
    sys.exit(1)

print("                          change on   change off (stock)")
print("first device search       %6.3f s    %6.3f s" % (on["search_s"], off["search_s"]))
print("item 9 before asking      %-11s %s" % (on["item9_before"], off["item9_before"]))
print("device_supports_dlss      %-11s %s" % ([a[0] for a in on["asked"]], [a[0] for a in off["asked"]]))
print("  time to ask             %-11s %s" % ([round(a[1], 3) for a in on["asked"]],
                                              [round(a[1], 3) for a in off["asked"]]))
print("item 9 after asking       %-11s %s" % (on["item9_after"], off["item9_after"]))
print("has_dlss_gpu_devices      %-11s %s" % (on["has_dlss_gpu_devices"], off["has_dlss_gpu_devices"]))

if not on["with_dlss"]:
    print("SKIP: this build has no DLSS, the change does nothing")
    sys.exit(0)
if not on["gpus"]:
    print("SKIP: no NVIDIA card found")
    sys.exit(0)

errors = []
stock = off["item9_before"]
if [a[0] for a in on["asked"]] != stock:
    errors.append("device_supports_dlss differs from stock item 9")
if [a[0] for a in off["asked"]] != stock:
    errors.append("device_supports_dlss with the change off differs from item 9")
if on["item9_after"] != stock:
    errors.append("item 9 after asking differs from stock")
if any(on["item9_before"]):
    errors.append("item 9 was already known before asking: the search still asked the driver")
if on["has_dlss_gpu_devices"] != off["has_dlss_gpu_devices"]:
    errors.append("has_dlss_gpu_devices differs from stock")
print("FAIL: " + "; ".join(errors) if errors else "OK: same answers as stock")
sys.exit(1 if errors else 0)
