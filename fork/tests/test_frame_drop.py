# Measures needless frame skipping in "Frame Dropping" playback (fork option
# `frame_drop_signed_lag`).
#
# Run with a UI (minimized is fine):
#   blender --factory-startup --python fork/tests/test_frame_drop.py -- <result.txt> <max_load_ms>
#
# A frame-change handler sleeps a random 0..max_load_ms per frame, to imitate a scene whose
# evaluation time varies but always fits in the frame budget (41.6 ms at 24 fps). Every frame is
# therefore computed in time, so an ideal player skips nothing.
import random
import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
result_path = args[0]
max_load_ms = float(args[1])
DURATION = float(args[2]) if len(args) > 2 else 60.0
FPS = 24

rng = random.Random(1234)
frames = []
times = []


def on_frame(scene, *_):
    frames.append(scene.frame_current)
    times.append(time.perf_counter())
    if max_load_ms > 0.0:
        time.sleep(rng.uniform(0.0, max_load_ms) / 1000.0)


def override():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return bpy.context.temp_override(window=window, area=area, region=region)


def start():
    scene = bpy.context.scene
    scene.render.fps = FPS
    scene.frame_start = 1
    scene.frame_end = 1000000
    scene.frame_current = 1
    scene.sync_mode = 'FRAME_DROP'
    bpy.app.handlers.frame_change_post.append(on_frame)
    with override():
        bpy.ops.screen.animation_play()
    return None


def finish():
    with override():
        bpy.ops.screen.animation_cancel(restore_frame=False)
    steps = [b - a for a, b in zip(frames, frames[1:])]
    elapsed = times[-1] - times[0]
    skipped = sum(s - 1 for s in steps if s > 1)
    advanced = frames[-1] - frames[0]
    with open(result_path, "w") as f:
        f.write("max_load_ms=%g\n" % max_load_ms)
        f.write("seconds=%.2f\n" % elapsed)
        f.write("frames_shown=%d\n" % len(steps))
        f.write("frames_skipped=%d\n" % skipped)
        f.write("skips_per_minute=%.1f\n" % (skipped / elapsed * 60.0))
        f.write("speed_vs_realtime=%.4f\n" % (advanced / (elapsed * FPS)))
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(start, first_interval=2.0)
bpy.app.timers.register(finish, first_interval=2.0 + DURATION)
