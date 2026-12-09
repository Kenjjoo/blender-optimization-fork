# Collects the per-frame stage times from the log of a background render made with
# bench_render.py (see there for the command line).
#
#   python fork/tests/analyze_render_log.py <render_log.txt>
#
# Per frame it prints what the render engine reported:
#   export       "Total time spent synchronizing data"  (Blender scene -> render engine)
#   engine total "Total render time"                    (preparation + sampling + denoising)
#   sampling     "Render time (without synchronization)"
# Whatever is left of the frame after export and engine total is scene evaluation, the
# compositor and saving.
#
# Scene preparation report: with --cycles-print-stats, Cycles prints "Update statistics:" each
# time it uploads changed scene data to the device (Scene::device_update), as sections
# ("Scene:", "Geometry:", "Image:", ...) of "<name>  <seconds>s" lines. The later
# "Render statistics:" block holds memory sizes and, on the CPU only, kernel profiling; it is
# not a time report and is not collected.
#
# Device: the lines Cycles logs when it loads GPU kernels (OptiX modules, CUDA cubins) and the
# preferences line bench_render.py prints are listed, to check which device rendered.
#
# The exact wording of log lines can change between Blender versions; lines that are not found
# are simply missing from the table.
import re
import sys

path = sys.argv[1]
number = r"([0-9]+(?:\.[0-9]+)?(?:e-?[0-9]+)?)"
patterns = {
    "export": re.compile(r"Total time spent synchronizing data: " + number),
    "engine total": re.compile(r"Total render time: " + number),
    "sampling": re.compile(r"Render time \(without synchronization\): " + number),
}
frame_start = re.compile(r"BENCH_RENDER frame (\d+) starts")
frame_done = re.compile(r"BENCH_RENDER frame (\d+) done: whole " + number + r" s, until render done " +
                        number + r" s, save " + number)
section_line = re.compile(r"^([A-Za-z]+):\s*$")
time_line = re.compile(r"^\s+(\S.*?)\s+" + number + r"s\s*$")
total_line = re.compile(r"^\s+Total time: " + number + r"s\s*$")
device_line = re.compile(r"BENCH_RENDER preferences:|OptiX:|[Pp]re-compiled kernel|precompiled kernel|"
                         r"locally compiled kernel|Compiling .*kernel|CUDA|HIP|CPU render threads|Path tracing on")
# Log timestamps ("00:29.172  render | ...", also "1:02:03.123") give a second split, from the
# progress lines: export from the first "Synchronizing" to the end of synchronizing, preparation
# until "Sample 0/", sampling until "Finished", then compositor and saving until "Saved:".
stamp = re.compile(r"^\s*((?:\d+:)?\d+:\d+\.\d+)\s+(?:render|cycles)\s+\|")
saving_line = re.compile(r"\| Time: [0-9:.]+ \(Saving: ((?:\d+:)?\d+:\d+\.\d+)\)")


def seconds(text):
    value = 0.0
    for part in text.split(":"):
        value = value * 60 + float(part)
    return value

frames = []
device_lines = []
current = None
in_update = False
section = ""
with open(path, encoding="utf-8", errors="replace") as handle:
    for raw in handle:
        line = raw.rstrip("\n")
        if device_line.search(line) and len(device_lines) < 40:
            device_lines.append(line.strip())
        match = frame_start.search(line)
        if match:
            current = {"frame": int(match.group(1)), "stats": {}, "updates": 0}
            frames.append(current)
            in_update = False
            continue
        if current is None:
            continue
        match = stamp.match(line)
        if match:
            t = seconds(match.group(1))
            marks = current.setdefault("marks", {})
            if "| Synchronizing" in line:
                marks.setdefault("sync", t)
            if "Total time spent synchronizing data" in line:
                marks["synced"] = t
            if "| Sample 0/" in line:
                marks.setdefault("sample0", t)
            if "| Finished" in line or "Total render time:" in line:
                marks.setdefault("finished", t)
            if "| Saved:" in line:
                marks["saved"] = t
            match = saving_line.search(line)
            if match:
                current["blender save"] = seconds(match.group(1))
        if line.startswith("Update statistics:"):
            in_update = True
            section = ""
            current["updates"] += 1
            continue
        if in_update:
            if not line.strip():
                in_update = False
                continue
            match = section_line.match(line)
            if match:
                section = match.group(1)
                continue
            match = total_line.match(line)
            if match:
                key = (section, "Total time")
                current["stats"][key] = current["stats"].get(key, 0.0) + float(match.group(1))
                continue
            match = time_line.match(line)
            if match:
                key = (section, match.group(1))
                current["stats"][key] = current["stats"].get(key, 0.0) + float(match.group(2))
                continue
            in_update = False
        match = frame_done.search(line)
        if match:
            current["whole"] = float(match.group(2))
            current["until render done"] = float(match.group(3))
            current["save"] = float(match.group(4))
            continue
        for name, pattern in patterns.items():
            match = pattern.search(line)
            if match:
                current[name] = current.get(name, 0.0) + float(match.group(1))

if device_lines:
    print("device lines (first %d):" % len(device_lines))
    for line in device_lines:
        print("   " + line[:200])
    print()

if not frames:
    print("no frames found: was the render started with bench_render.py?")
    sys.exit(1)

# "whole" from bench_render.py ends after the image is written (its render_post and
# render_write handlers both run after saving, so its own "save" is always about 0). The save
# time is taken from Blender's own "Time: ... (Saving: ...)" line instead.
columns = ("whole", "export", "engine total", "sampling", "blender save")
print("Cycles' own figures (seconds)")
print("frame  " + "  ".join("%12s" % name for name in columns) + "    evaluation and other")
for frame in frames:
    cells = []
    for name in columns:
        cells.append("%12.2f" % frame[name] if name in frame else "%12s" % "-")
    rest = ""
    if all(name in frame for name in ("whole", "export", "engine total", "blender save")):
        rest = "%12.2f" % (frame["whole"] - frame["export"] - frame["engine total"] - frame["blender save"])
    print("%5d  %s    %s" % (frame["frame"], "  ".join(cells), rest))

print()
print("from log timestamps (seconds; evaluation = whole minus first sync to saved)")
names = ("evaluation", "export", "preparation", "sampling", "compositor+save")
print("frame  " + "  ".join("%15s" % name for name in names))
for frame in frames:
    m = frame.get("marks", {})
    values = {}
    if "sync" in m and "saved" in m and "whole" in frame:
        values["evaluation"] = frame["whole"] - (m["saved"] - m["sync"])
    if "sync" in m and "synced" in m:
        values["export"] = m["synced"] - m["sync"]
    if "synced" in m and "sample0" in m:
        values["preparation"] = m["sample0"] - m["synced"]
    if "sample0" in m and "finished" in m:
        values["sampling"] = m["finished"] - m["sample0"]
    if "finished" in m and "saved" in m:
        values["compositor+save"] = m["saved"] - m["finished"]
    print("%5d  %s" % (frame["frame"], "  ".join(
        "%15.2f" % values[n] if n in values else "%15s" % "-" for n in names)))

for frame in frames:
    if frame["stats"]:
        print()
        print("scene preparation report, frame %d (seconds, %d update report(s) summed):" % (
            frame["frame"], frame["updates"]))
        totals = sorted(((s, v) for (s, n), v in frame["stats"].items() if n == "Total time"),
                        key=lambda item: -item[1])
        print("   sections, total time:")
        for name, seconds in totals:
            if seconds > 0.0005:
                print("      %-37s %8.3f" % (name, seconds))
        entries = sorted(((s + " / " + n, v) for (s, n), v in frame["stats"].items() if n != "Total time"),
                         key=lambda item: -item[1])
        print("   largest entries:")
        for name, seconds in entries[:15]:
            print("      %-55s %8.3f" % (name, seconds))
