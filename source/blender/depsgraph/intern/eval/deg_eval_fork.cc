/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup depsgraph
 */

#include "intern/eval/deg_eval_fork.hh"

#include <cstring>

#include "BLI_fork_options.hh"

#include "DNA_action_types.h"
#include "DNA_anim_types.h"
#include "DNA_curve_types.h"

#include "BKE_anim_data.hh"

#include "ANIM_action.hh"
#include "ANIM_action_iterators.hh"

#include "intern/depsgraph_relation.hh"
#include "intern/eval/deg_eval_copy_on_write.h"
#include "intern/node/deg_node.hh"
#include "intern/node/deg_node_component.hh"
#include "intern/node/deg_node_id.hh"
#include "intern/node/deg_node_operation.hh"

namespace blender::deg {

/** Compare bit patterns, so that `0.0f` and `-0.0f`, or two NaNs, do not count as equal. */
static bool same_bits(const float a, const float b)
{
  return std::memcmp(&a, &b, sizeof(float)) == 0;
}

/**
 * True when the F-Curve evaluates to the same value at every time.
 *
 * Deliberately strict: anything that is not obviously constant counts as varying, which only means
 * the stock code path is taken.
 */
static bool fcurve_is_constant(const FCurve &fcu)
{
  if (!fcu.modifiers.is_empty()) {
    return false;
  }
  if (fcu.driver != nullptr) {
    return false;
  }
  if (fcu.bezt != nullptr) {
    if (fcu.totvert == 0) {
      return true;
    }
    const float value = fcu.bezt[0].vec[1][1];
    for (int i = 0; i < fcu.totvert; i++) {
      const BezTriple &bezt = fcu.bezt[i];
      /* Other interpolation modes (elastic, bounce, ...) can vary between two equal keys. */
      if (!ELEM(bezt.ipo, BEZT_IPO_CONST, BEZT_IPO_LIN, BEZT_IPO_BEZ)) {
        return false;
      }
      /* Handles must be flat too: they shape Bezier segments and linear extrapolation. */
      if (!same_bits(bezt.vec[0][1], value) || !same_bits(bezt.vec[1][1], value) ||
          !same_bits(bezt.vec[2][1], value))
      {
        return false;
      }
    }
    return true;
  }
  if (fcu.fpt != nullptr) {
    if (fcu.totvert == 0) {
      return true;
    }
    const float value = fcu.fpt[0].vec[1];
    for (int i = 1; i < fcu.totvert; i++) {
      if (!same_bits(fcu.fpt[i].vec[1], value)) {
        return false;
      }
    }
    return true;
  }
  /* No data: evaluates to a constant. */
  return true;
}

static bool action_is_constant(bAction &dna_action)
{
  animrig::Action &action = dna_action.wrap();
  /* Only key-frame strips exist so far. Be safe if another type gets added. */
  for (animrig::Layer *layer : action.layers()) {
    for (animrig::Strip *strip : layer->strips()) {
      if (strip->type() != animrig::Strip::Type::Keyframe) {
        return false;
      }
    }
  }
  bool is_constant = true;
  animrig::foreach_fcurve_in_action(action, [&](FCurve &fcurve) {
    if (is_constant && !fcurve_is_constant(fcurve)) {
      is_constant = false;
    }
  });
  return is_constant;
}

bool deg_fork_time_tag_can_be_skipped(const Node *node)
{
  if (!fork::option_enabled(fork::Option::SkipConstantAnimation)) {
    return false;
  }
  if (node->type != NodeType::OPERATION) {
    return false;
  }
  const OperationNode *action_op = static_cast<const OperationNode *>(node);
  const ComponentNode *action_component = action_op->owner;
  if (action_component->type != NodeType::ANIMATION) {
    return false;
  }
  const IDNode *action_id_node = action_component->owner;
  if (action_id_node->id_type != ID_AC) {
    return false;
  }
  const bAction *action_orig = reinterpret_cast<const bAction *>(action_id_node->id_orig);

  /* Check every user of the Action. */
  for (const Relation *rel : action_op->outlinks) {
    const Node *user_node = rel->to;
    if (user_node->type != NodeType::OPERATION) {
      return false;
    }
    const ComponentNode *user_component = static_cast<const OperationNode *>(user_node)->owner;
    if (user_component->type != NodeType::ANIMATION) {
      /* Unknown kind of user, do not guess. */
      return false;
    }
    const IDNode *user_id_node = user_component->owner;
    if (user_id_node->fork_animation_stale) {
      /* The user was edited or re-copied since its animation last ran. Stock Blender would
       * overwrite the animated properties on this frame change, so must we. */
      return false;
    }
    const AnimData *adt = BKE_animdata_from_id(user_id_node->id_orig);
    if (adt == nullptr || adt->action != action_orig || adt->tmpact != nullptr ||
        !adt->nla_tracks.is_empty())
    {
      /* With NLA the result depends on time even when the Action itself is constant
       * (strip ranges, influence, blending). */
      return false;
    }
  }

  /* Is the Action constant? Cached until its evaluated copy is refreshed. */
  if (action_id_node->fork_action_constant_state == IDNode::FORK_ACTION_CONSTANT_UNKNOWN) {
    bool is_constant = false;
    ID *id_cow = action_id_node->id_cow;
    if (id_cow != nullptr && deg_eval_copy_is_expanded(id_cow)) {
      is_constant = action_is_constant(*reinterpret_cast<bAction *>(id_cow));
    }
    else {
      /* Not evaluated yet, decide next time. */
      return false;
    }
    action_id_node->fork_action_constant_state = is_constant ? IDNode::FORK_ACTION_CONSTANT_YES :
                                                               IDNode::FORK_ACTION_CONSTANT_NO;
  }
  return action_id_node->fork_action_constant_state == IDNode::FORK_ACTION_CONSTANT_YES;
}

}  // namespace blender::deg
