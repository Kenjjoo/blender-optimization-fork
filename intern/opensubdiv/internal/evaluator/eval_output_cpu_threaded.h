/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Fork (option `subdiv_threaded_refine`).
 *
 * The CPU subdivision evaluator "refines" every vertex of the subdivided mesh from the coarse
 * positions on each update. The stock evaluator does this on one thread. This variant uses
 * OpenSubdiv's TBB evaluator for that refine step and keeps the stock evaluator for sampling
 * individual patch points, which is already called from many threads. */

#ifndef OPENSUBDIV_EVAL_OUTPUT_CPU_THREADED_H_
#define OPENSUBDIV_EVAL_OUTPUT_CPU_THREADED_H_

#include "internal/evaluator/eval_output.h"

#include <opensubdiv/osd/cpuEvaluator.h>
#include <opensubdiv/osd/cpuPatchTable.h>
#include <opensubdiv/osd/cpuVertexBuffer.h>
#include <opensubdiv/osd/tbbEvaluator.h>

namespace blender::opensubdiv {

/* Same static interface as the OpenSubdiv evaluators. The trailing evaluator instance and
 * device context arguments are unused for CPU evaluation. */
class CpuThreadedRefineEvaluator {
 public:
  template<typename SRC, typename DST, typename STENCIL_TABLE, typename DEVICE>
  static bool EvalStencils(SRC *src,
                           const OpenSubdiv::Osd::BufferDescriptor &src_desc,
                           DST *dst,
                           const OpenSubdiv::Osd::BufferDescriptor &dst_desc,
                           const STENCIL_TABLE *stencil_table,
                           const CpuThreadedRefineEvaluator * /*instance*/,
                           DEVICE * /*device_context*/)
  {
    return OpenSubdiv::Osd::TbbEvaluator::EvalStencils(
        src, src_desc, dst, dst_desc, stencil_table);
  }

  template<typename SRC, typename DST, typename PATCH_COORD, typename PATCH_TABLE, typename DEVICE>
  static bool EvalPatches(SRC *src,
                          const OpenSubdiv::Osd::BufferDescriptor &src_desc,
                          DST *dst,
                          const OpenSubdiv::Osd::BufferDescriptor &dst_desc,
                          int num_patch_coords,
                          PATCH_COORD *patch_coords,
                          PATCH_TABLE *patch_table,
                          const CpuThreadedRefineEvaluator * /*instance*/,
                          DEVICE * /*device_context*/)
  {
    return OpenSubdiv::Osd::CpuEvaluator::EvalPatches(
        src, src_desc, dst, dst_desc, num_patch_coords, patch_coords, patch_table);
  }

  template<typename SRC, typename DST, typename PATCH_COORD, typename PATCH_TABLE, typename DEVICE>
  static bool EvalPatches(SRC *src,
                          const OpenSubdiv::Osd::BufferDescriptor &src_desc,
                          DST *dst,
                          const OpenSubdiv::Osd::BufferDescriptor &dst_desc,
                          DST *du,
                          const OpenSubdiv::Osd::BufferDescriptor &du_desc,
                          DST *dv,
                          const OpenSubdiv::Osd::BufferDescriptor &dv_desc,
                          int num_patch_coords,
                          PATCH_COORD *patch_coords,
                          PATCH_TABLE *patch_table,
                          const CpuThreadedRefineEvaluator * /*instance*/,
                          DEVICE * /*device_context*/)
  {
    return OpenSubdiv::Osd::CpuEvaluator::EvalPatches(src,
                                                      src_desc,
                                                      dst,
                                                      dst_desc,
                                                      du,
                                                      du_desc,
                                                      dv,
                                                      dv_desc,
                                                      num_patch_coords,
                                                      patch_coords,
                                                      patch_table);
  }

  template<typename SRC, typename DST, typename PATCH_COORD, typename PATCH_TABLE, typename DEVICE>
  static bool EvalPatchesVarying(SRC *src,
                                 const OpenSubdiv::Osd::BufferDescriptor &src_desc,
                                 DST *dst,
                                 const OpenSubdiv::Osd::BufferDescriptor &dst_desc,
                                 int num_patch_coords,
                                 PATCH_COORD *patch_coords,
                                 PATCH_TABLE *patch_table,
                                 const CpuThreadedRefineEvaluator * /*instance*/,
                                 DEVICE * /*device_context*/)
  {
    return OpenSubdiv::Osd::CpuEvaluator::EvalPatchesVarying(
        src, src_desc, dst, dst_desc, num_patch_coords, patch_coords, patch_table);
  }

  template<typename SRC, typename DST, typename PATCH_COORD, typename PATCH_TABLE, typename DEVICE>
  static bool EvalPatchesFaceVarying(SRC *src,
                                     const OpenSubdiv::Osd::BufferDescriptor &src_desc,
                                     DST *dst,
                                     const OpenSubdiv::Osd::BufferDescriptor &dst_desc,
                                     int num_patch_coords,
                                     PATCH_COORD *patch_coords,
                                     PATCH_TABLE *patch_table,
                                     int face_varying_channel,
                                     const CpuThreadedRefineEvaluator * /*instance*/,
                                     DEVICE * /*device_context*/)
  {
    return OpenSubdiv::Osd::CpuEvaluator::EvalPatchesFaceVarying(src,
                                                                 src_desc,
                                                                 dst,
                                                                 dst_desc,
                                                                 num_patch_coords,
                                                                 patch_coords,
                                                                 patch_table,
                                                                 face_varying_channel);
  }
};

class CpuThreadedRefineEvalOutput
    : public VolatileEvalOutput<OpenSubdiv::Osd::CpuVertexBuffer,
                                OpenSubdiv::Osd::CpuVertexBuffer,
                                OpenSubdiv::Far::StencilTable,
                                OpenSubdiv::Osd::CpuPatchTable,
                                CpuThreadedRefineEvaluator> {
 public:
  CpuThreadedRefineEvalOutput(
      const OpenSubdiv::Far::StencilTable *vertex_stencils,
      const OpenSubdiv::Far::StencilTable *varying_stencils,
      const std::vector<const OpenSubdiv::Far::StencilTable *> &all_face_varying_stencils,
      const int face_varying_width,
      const PatchTable *patch_table)
      : VolatileEvalOutput<OpenSubdiv::Osd::CpuVertexBuffer,
                           OpenSubdiv::Osd::CpuVertexBuffer,
                           OpenSubdiv::Far::StencilTable,
                           OpenSubdiv::Osd::CpuPatchTable,
                           CpuThreadedRefineEvaluator>(vertex_stencils,
                                                       varying_stencils,
                                                       all_face_varying_stencils,
                                                       face_varying_width,
                                                       patch_table,
                                                       nullptr)
  {
  }
};

}  // namespace blender::opensubdiv

#endif  // OPENSUBDIV_EVAL_OUTPUT_CPU_THREADED_H_
