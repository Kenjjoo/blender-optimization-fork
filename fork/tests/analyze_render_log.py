# Collects the per-frame stage times from the log of a background render made with
# bench_render.py (see there for the command line).
#
#   python fork/tests/analyze_render_log.py <render_log.txt>
#
# Per frame it prints what the render engine reported:
#   export       "Total time spent synchronizing data"  (Blender scene -> render engine)
#   engine total "Total render time"                    (preparation + sampling + denoising)
#   sampling     "Render time (without synchronization)"
# and the lines of the scene preparation report that --cycles-print-stats prints.
# Whatever is left of the frame after export and engine total is scene evaluation, the
# compositor and saving. The exact wording of log lines can change between Blender versions;
# lines that are not found are simply missing from the table.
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
stats_line = re.compile(r"^\s*([A-Za-z][A-Za-z /_()-]{2,40}?):?\s+" + number + r"\s*(?:s|sec|seconds)?\s*$")

frames = []
current = None
in_stats = False
with open(path, encoding="utf-8", errors="replace") as handle:
    for line in handle:
        match = frame_start.search(line)
        if match:
            current = {"frame": int(match.group(1)), "stats": []}
            frames.append(current)
            in_stats = False
            continue
        if current is None:
            continue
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
        if "Render statistics:" in line:
            in_stats = True
            continue
        if in_stats:
            match = stats_line.match(line)
            if match:
                current["stats"].append((match.group(1).strip(), float(match.group(2))))

if not frames:
    print("no frames found: was the render started with bench_render.py?")
    sys.exit(1)

columns = ("whole", "export", "engine total", "sampling", "save")
print("frame  " + "  ".join("%12s" % name for name in columns) + "    evaluation and other")
for frame in frames:
    cells = []
    for name in columns:
        cells.append("%12.2f" % frame[name] if name in frame else "%12s" % "-")
    rest = ""
    if all(name in frame for name in ("whole", "export", "engine total", "save")):
        rest = "%12.2f" % (frame["whole"] - frame["export"] - frame["engine total"] - frame["save"])
    print("%5d  %s    %s" % (frame["frame"], "  ".join(cells), rest))

for frame in frames:
    if frame["stats"]:
        print()
        print("scene preparation report, frame %d (seconds):" % frame["frame"])
        for name, seconds in sorted(frame["stats"], key=lambda item: -item[1])[:15]:
            print("   %-40s %8.3f" % (name, seconds))
