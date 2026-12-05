/* SPDX-FileCopyrightText: 2013 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup depsgraph
 */

#include "intern/node/deg_node_time.hh"

#include "intern/depsgraph.hh"
#include "intern/depsgraph_relation.hh"
#include "intern/eval/deg_eval_fork.hh"

namespace blender::deg {

void TimeSourceNode::tag_update(Depsgraph * /*graph*/, eUpdateSource /*source*/)
{
  tagged_for_update = true;
}

void TimeSourceNode::flush_update_tag(Depsgraph *graph)
{
  if (!tagged_for_update) {
    return;
  }
  bool fork_skipped_any = false;
  for (Relation *rel : outlinks) {
    Node *node = rel->to;
    if (deg_fork_time_tag_can_be_skipped(node)) {
      /* Fork: the Action is constant over time and nothing else changed, see the function. */
      fork_skipped_any = true;
      continue;
    }
    node->tag_update(graph, DEG_UPDATE_SOURCE_TIME);
  }
  if (fork_skipped_any) {
    /* Fork: the stock code relies on the evaluation that follows to clear this flag. When every
     * time-dependent node was skipped there may be nothing to evaluate, and the flag would
     * survive until an unrelated update, which would then be treated as a frame change. All
     * nodes that do need the update are tagged by now, so the flag is no longer needed. */
    tagged_for_update = false;
  }
}

}  // namespace blender::deg
