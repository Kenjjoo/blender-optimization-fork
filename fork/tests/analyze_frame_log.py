# Summarizes a frame timing log written by the fork.
#
# 1. Start the fork build with the environment variable BLENDER_FORK_FRAME_LOG set to a file
#    path, for example (PowerShell):
#        $env:BLENDER_FORK_FRAME_LOG = "E:\Claude\Blender-git\frame_log.txt"
#        & "E:\Claude\Blender-git\build_windows_x64_vc18_Release\bin\Release\blender.exe"
# 2. Open the scene, play the animation for 20 to 30 seconds, stop, quit Blender.
# 3. Run this script with any Python (or Blender's):
#        python fork/tests/analyze_frame_log.py E:\Claude\Blender-git\frame_log.txt
#
# What the numbers mean, per playback frame:
#   evaluate   time to compute the frame (animation, drivers, rig, modifiers, handlers)
#   draw       time to draw all editors of the window (includes GPU buffer rebuilds)
#   acquire    time waiting for the window's next image before drawing
#   present    time spent handing the finished image to the display
#   interval   time between two frames reaching the display; ideal is 1000/fps for every frame
import statistics
import sys


def percentile(values, fraction):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * fraction))]


def describe(name, values_ms):
    if not values_ms:
        print("%-10s no data" % name)
        return
    print("%-10s median %7.2f ms   95%% %7.2f ms   max %7.2f ms   (%d samples)" % (
        name, statistics.median(values_ms), percentile(values_ms, 0.95), max(values_ms),
        len(values_ms)))


def main(path):
    events = []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 3:
                events.append((float(parts[0]), parts[1], int(parts[2])))

    evaluate, draw, acquire, present, presented_times, frames = [], [], [], [], [], []
    step_begin = None
    pending_frame = False  # A playback step happened and its image is not presented yet.
    draw_begin = draw_acquired = draw_drawn = None
    for t, event, value in events:
        if event == "step_begin":
            step_begin = t
            frames.append(value)
        elif event == "step_evaluated" and step_begin is not None:
            evaluate.append((t - step_begin) * 1000.0)
            pending_frame = True
        elif event == "draw_begin":
            draw_begin = t
        elif event == "draw_acquired":
            draw_acquired = t
        elif event == "draw_drawn":
            draw_drawn = t
        elif event == "draw_presented":
            if pending_frame and None not in (draw_begin, draw_acquired, draw_drawn):
                acquire.append((draw_acquired - draw_begin) * 1000.0)
                draw.append((draw_drawn - draw_acquired) * 1000.0)
                present.append((t - draw_drawn) * 1000.0)
                presented_times.append(t)
                pending_frame = False

    if len(frames) < 2:
        print("No playback steps in the log. Was the animation played?")
        return
    intervals = [(b - a) * 1000.0 for a, b in zip(presented_times, presented_times[1:])]
    skipped = sum(b - a - 1 for a, b in zip(frames, frames[1:]) if b - a > 1)

    print("Playback steps: %d   frames skipped: %d" % (len(frames), skipped))
    describe("evaluate", evaluate)
    describe("acquire", acquire)
    describe("draw", draw)
    describe("present", present)
    describe("interval", intervals)
    if len(intervals) > 2:
        median = statistics.median(intervals)
        print("Effective frame rate: %.2f fps" % (1000.0 / statistics.mean(intervals)))
        print("Interval jitter: standard deviation %.2f ms, %d of %d frames more than 25%% off "
              "the median" % (statistics.pstdev(intervals),
                              sum(1 for v in intervals if abs(v - median) > 0.25 * median),
                              len(intervals)))


if __name__ == "__main__":
    main(sys.argv[-1])
