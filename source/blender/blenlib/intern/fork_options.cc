/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup bli
 */

#include <cstdint>
#include <cstdlib>
#include <string_view>

#include "BLI_fork_options.hh"

namespace blender::fork {

/** Keep in sync with #Option. */
static const char *option_names[] = {
    "autosave_skip_playback",
    "driver_unshare_only_shared",
    "skip_constant_animation",
    "nodes_animation_not_time_dependent",
    "corrective_smooth_threaded",
    "shape_keys_single_parallel_loop",
    "eval_mesh_share_idprops",
    "orco_subsurf_cache",
    "subdiv_threaded_refine",
    "particle_share_tessfaces",
    "subdiv_reuse_structure",
    "particle_keep_tessfaces",
    "python_unchanged_write_no_redraw",
    "cycles_shadow_skip_unused_nodes",
    "cycles_dlss_lazy_check",
    "cycles_cuda_no_curve_kernel",
};

const char *option_name(const Option option)
{
  return option_names[int(option)];
}

static std::string_view trim(std::string_view text)
{
  while (!text.empty() && (text.front() == ' ' || text.front() == '\t')) {
    text.remove_prefix(1);
  }
  while (!text.empty() && (text.back() == ' ' || text.back() == '\t')) {
    text.remove_suffix(1);
  }
  return text;
}

/** Bit-mask of disabled options, parsed once from the environment. */
static uint64_t disabled_mask_from_environment()
{
  const char *value = std::getenv("BLENDER_FORK_DISABLE");
  if (value == nullptr) {
    return 0;
  }
  uint64_t mask = 0;
  std::string_view remaining = value;
  while (true) {
    const size_t separator = remaining.find(',');
    const std::string_view name = trim(remaining.substr(0, separator));
    if (name == "all") {
      mask = ~uint64_t(0);
    }
    else {
      for (int i = 0; i < int(std::size(option_names)); i++) {
        if (name == option_names[i]) {
          mask |= uint64_t(1) << i;
        }
      }
    }
    if (separator == std::string_view::npos) {
      break;
    }
    remaining.remove_prefix(separator + 1);
  }
  return mask;
}

bool option_enabled(const Option option)
{
  /* Initialization of function-local statics is thread-safe. */
  static const uint64_t disabled_mask = disabled_mask_from_environment();
  return (disabled_mask & (uint64_t(1) << int(option))) == 0;
}

}  // namespace blender::fork
