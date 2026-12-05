/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup bli
 */

#include <cstdio>
#include <cstdlib>

#include "BLI_fileops.hh"
#include "BLI_fork_frame_log.hh"
#include "BLI_time.hh"

namespace blender::fork {

namespace {

struct FrameLog {
  FILE *file = nullptr;

  FrameLog()
  {
    const char *path = std::getenv("BLENDER_FORK_FRAME_LOG");
    if (path != nullptr && path[0] != '\0') {
      file = BLI_fopen(path, "w");
    }
  }

  ~FrameLog()
  {
    if (file != nullptr) {
      fclose(file);
    }
  }
};

FrameLog &frame_log_get()
{
  static FrameLog log;
  return log;
}

}  // namespace

bool frame_log_enabled()
{
  return frame_log_get().file != nullptr;
}

void frame_log(const char *event, const int value)
{
  FrameLog &log = frame_log_get();
  if (log.file == nullptr) {
    return;
  }
  /* Buffered by the C library, so the cost per event stays far below the times measured. */
  fprintf(log.file, "%.6f %s %d\n", BLI_time_now_seconds(), event, value);
}

}  // namespace blender::fork
