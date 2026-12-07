/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

/** \file
 * \ingroup wm
 *
 * Declarations used only by the optimization fork, kept out of `WM_api.hh`.
 */

namespace blender {

/**
 * Fork (option `python_unchanged_write_no_redraw`): while set, notifications added from this
 * thread are dropped, except the ones the window manager itself acts on (file, screen and
 * workspace changes, frame changes). Used around the update function of a property whose value
 * a Python write left unchanged.
 *
 * \return the previous state, to restore afterwards.
 */
bool WM_fork_redraw_notifiers_suppress_set(bool suppress);

}  // namespace blender
