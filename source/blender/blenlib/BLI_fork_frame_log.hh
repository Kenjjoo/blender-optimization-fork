/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

/** \file
 * \ingroup bli
 *
 * Diagnostic frame timing log of the optimization fork.
 *
 * Disabled unless the environment variable `BLENDER_FORK_FRAME_LOG` is set to a file path before
 * starting Blender. When enabled, time-stamped events of animation playback and window drawing
 * are appended to that file as `<seconds> <event> <value>` lines, to be analyzed with
 * `fork/tests/analyze_frame_log.py`. It does not change any behavior.
 */

namespace blender::fork {

/** True when the log is enabled. Cheap, the environment is only read once. */
bool frame_log_enabled();

/**
 * Append one event with the current time. `event` must be a string literal without spaces.
 * Does nothing when the log is disabled. Only call from the main thread.
 */
void frame_log(const char *event, int value = 0);

}  // namespace blender::fork
