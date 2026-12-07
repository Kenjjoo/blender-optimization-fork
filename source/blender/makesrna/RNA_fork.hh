/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

/** \file
 * \ingroup RNA
 *
 * Declarations used only by the optimization fork, kept out of `RNA_access.hh`.
 */

namespace blender {

struct bContext;
struct PointerRNA;
struct PropertyRNA;

/**
 * Fork (option `python_unchanged_write_no_redraw`): the same as #RNA_property_update, except
 * that the notifications whose only purpose is to redraw editors are not sent. Everything else
 * runs as usual: the property's update function, the message bus and the dependency graph tags.
 *
 * For a write that left the value of the property as it was, so there is nothing new to draw.
 */
void RNA_property_update_fork_no_redraw(bContext *C, PointerRNA *ptr, PropertyRNA *prop);

}  // namespace blender
