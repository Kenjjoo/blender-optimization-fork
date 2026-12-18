/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: Apache-2.0 */

#pragma once

/* Fork: on/off switches read by Cycles.
 *
 * Cycles does not link Blender's libraries, so it reads `BLENDER_FORK_DISABLE` itself, the same
 * way as `BLI_fork_options.hh` does: a comma separated list of option names, or `all`. Keep the
 * names in sync with that file. Callers keep the answer in a function-local static. */

#include <cstdlib>
#include <string_view>

#include "util/defines.h"

CCL_NAMESPACE_BEGIN

/* True unless `BLENDER_FORK_DISABLE` names this option or `all`. */
inline bool fork_option_enabled(const std::string_view option)
{
  const char *value = std::getenv("BLENDER_FORK_DISABLE");
  if (value == nullptr) {
    return true;
  }
  std::string_view remaining = value;
  while (true) {
    const size_t separator = remaining.find(',');
    std::string_view name = remaining.substr(0, separator);
    while (!name.empty() && (name.front() == ' ' || name.front() == '\t')) {
      name.remove_prefix(1);
    }
    while (!name.empty() && (name.back() == ' ' || name.back() == '\t')) {
      name.remove_suffix(1);
    }
    if (name == "all" || name == option) {
      return false;
    }
    if (separator == std::string_view::npos) {
      return true;
    }
    remaining.remove_prefix(separator + 1);
  }
}

/* Fork option `cycles_dlss_lazy_check`: the device search does not ask the driver whether DLSS
 * is supported; that is asked the first time DLSS is about to be used or shown. See
 * `DLSSDenoiser::is_device_supported`. */
inline bool fork_dlss_lazy_check_enabled()
{
  static const bool enabled = fork_option_enabled("cycles_dlss_lazy_check");
  return enabled;
}

/* Fork option `cycles_cuda_no_curve_kernel`: CUDA renders of scenes without curves use a kernel
 * compiled without the curve traversal, when the build ships one for the card. See
 * `kernel/bvh/bvh.h` and `CUDADevice::fork_load_kernel_no_curves`. */
inline bool fork_cuda_no_curve_kernel_enabled()
{
  static const bool enabled = fork_option_enabled("cycles_cuda_no_curve_kernel");
  return enabled;
}

CCL_NAMESPACE_END
