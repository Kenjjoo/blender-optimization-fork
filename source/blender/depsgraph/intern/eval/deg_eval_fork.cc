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

/* -------------------------------------------------------------------- */
/* Diagnostic: critical path of the last evaluation. */

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <string>

#include "BLI_map.hh"
#include "BLI_vector.hh"

#include "intern/depsgraph.hh"

namespace blender::deg {

void deg_fork_debug_critical_path(Depsgraph *graph)
{
  static const char *path = std::getenv("BLENDER_FORK_CRITICAL_PATH");
  if (path == nullptr || path[0] == '\0') {
    return;
  }

  /* Longest path through the operations by evaluation time: the earliest time the evaluation
   * could finish with an unlimited number of threads and no scheduling overhead. */
  Map<const OperationNode *, int> pending;
  Map<const OperationNode *, double> finish;
  Map<const OperationNode *, const OperationNode *> previous;
  Vector<const OperationNode *> queue;
  double total_time = 0.0;
  int evaluated_num = 0;
  for (const OperationNode *node : graph->operations) {
    pending.add_new(node, 0);
    total_time += node->stats.current_time;
    evaluated_num += (node->stats.current_time > 0.0) ? 1 : 0;
  }
  if (evaluated_num < 100) {
    /* Not a full evaluation, skip. */
    return;
  }
  for (const OperationNode *node : graph->operations) {
    for (const Relation *rel : node->outlinks) {
      if ((rel->flag & RELATION_FLAG_CYCLIC) || rel->to->type != NodeType::OPERATION) {
        continue;
      }
      pending.lookup(static_cast<const OperationNode *>(rel->to))++;
    }
  }
  for (const OperationNode *node : graph->operations) {
    if (pending.lookup(node) == 0) {
      queue.append(node);
    }
    finish.add_new(node, 0.0);
    previous.add_new(node, nullptr);
  }
  const OperationNode *last = nullptr;
  double last_finish = -1.0;
  for (int64_t i = 0; i < queue.size(); i++) {
    const OperationNode *node = queue[i];
    const double node_finish = finish.lookup(node) + node->stats.current_time;
    finish.lookup(node) = node_finish;
    if (node_finish > last_finish) {
      last_finish = node_finish;
      last = node;
    }
    for (const Relation *rel : node->outlinks) {
      if ((rel->flag & RELATION_FLAG_CYCLIC) || rel->to->type != NodeType::OPERATION) {
        continue;
      }
      const OperationNode *child = static_cast<const OperationNode *>(rel->to);
      if (node_finish > finish.lookup(child)) {
        finish.lookup(child) = node_finish;
        previous.lookup(child) = node;
      }
      if (--pending.lookup(child) == 0) {
        queue.append(child);
      }
    }
  }

  /* Walk the path back and group it by data-block and component. */
  struct Segment {
    std::string label;
    double time = 0.0;
    int count = 0;
  };
  Vector<Segment> segments;
  int path_ops = 0;
  int path_ops_timed = 0;
  for (const OperationNode *node = last; node != nullptr; node = previous.lookup(node)) {
    const ComponentNode *component = node->owner;
    const std::string label = std::string(component->owner->id_orig->name) + " / " +
                              component->identifier();
    if (segments.is_empty() || segments.last().label != label) {
      segments.append({label, 0.0, 0});
    }
    segments.last().time += node->stats.current_time;
    segments.last().count++;
    path_ops++;
    path_ops_timed += (node->stats.current_time > 0.0) ? 1 : 0;
  }

  FILE *file = fopen(path, "a");
  if (file == nullptr) {
    return;
  }
  fprintf(file,
          "PASS operations=%d evaluated=%d summed_time_ms=%.3f critical_path_ms=%.3f "
          "path_operations=%d path_operations_timed=%d\n",
          int(graph->operations.size()),
          evaluated_num,
          total_time * 1000.0,
          last_finish * 1000.0,
          path_ops,
          path_ops_timed);
  for (int64_t i = segments.size() - 1; i >= 0; i--) {
    const Segment &segment = segments[i];
    if (segment.time * 1000.0 >= 0.02 || segment.count >= 20) {
      fprintf(file, "  %8.3f ms  x%-5d %s\n", segment.time * 1000.0, segment.count,
              segment.label.c_str());
    }
  }
  /* The slowest single operations overall. */
  Vector<const OperationNode *> slowest(graph->operations.as_span());
  std::sort(slowest.begin(), slowest.end(), [](const OperationNode *a, const OperationNode *b) {
    return a->stats.current_time > b->stats.current_time;
  });
  fprintf(file, "  SLOWEST\n");
  for (int i = 0; i < std::min<int>(25, int(slowest.size())); i++) {
    fprintf(file, "  %8.3f ms  %s / %s\n", slowest[i]->stats.current_time * 1000.0,
            slowest[i]->owner->owner->id_orig->name, slowest[i]->identifier().c_str());
  }
  fclose(file);
}

}  // namespace blender::deg
