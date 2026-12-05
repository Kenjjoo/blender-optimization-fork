/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup depsgraph
 *
 * Evaluation shortcuts of the optimization fork.
 */

#pragma once

namespace blender::deg {

struct Node;

/**
 * Fork option `skip_constant_animation`.
 *
 * True when `node` is the animation operation of an Action whose time tag can be skipped on a
 * frame change, because evaluating the Action again would write exactly the values that are
 * already there:
 *  - every F-Curve of the Action is constant over time,
 *  - every user of the Action is a plain "active action" without NLA,
 *  - no user was modified or re-copied since its animation was last evaluated.
 */
bool deg_fork_time_tag_can_be_skipped(const Node *node);

struct Depsgraph;

/**
 * Diagnostic: when the environment variable `BLENDER_FORK_CRITICAL_PATH` is set to a file path
 * and Blender runs with `--debug-depsgraph-time`, append the longest chain of dependent
 * operations of the evaluation that just finished to that file.
 */
void deg_fork_debug_critical_path(Depsgraph *graph);

}  // namespace blender::deg
