/* SPDX-FileCopyrightText: 2026 Blender Optimization Fork Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

/** \file
 * \ingroup bli
 *
 * On/off switches for the changes made by the optimization fork.
 *
 * Every behavior change of the fork is guarded by one option, so it can be compared against (and
 * rolled back to) stock behavior without rebuilding. The options are runtime-only: they are never
 * stored in files or preferences and are not exposed to Python.
 *
 * All options are enabled by default. To disable some, set the environment variable
 * `BLENDER_FORK_DISABLE` before starting Blender, to a comma separated list of option names, or
 * to `all`:
 *
 *   set BLENDER_FORK_DISABLE=autosave_skip_playback
 *   set BLENDER_FORK_DISABLE=all
 */

namespace blender::fork {

enum class Option {
  /** Do not write the auto-save file while animation playback is running. */
  AutosaveSkipPlayback = 0,
  /** The driver un-share step only handles drivers that write to possibly shared data. */
  DriverUnshareOnlyShared = 1,
  /** A frame change does not re-evaluate animation that is constant over time. */
  SkipConstantAnimation = 2,
  /** Animation data on a node group alone does not make its Nodes modifier time dependent. */
  NodesAnimationNotTimeDependent = 3,
  /** Corrective Smooth modifier evaluation uses multiple threads. */
  CorrectiveSmoothThreaded = 4,
  /** Shape key mixing uses one parallel loop over vertices instead of one per active key. */
  ShapeKeysSingleParallelLoop = 5,
  /** Temporary evaluated mesh copies share the custom properties of their source. */
  EvalMeshShareIdProps = 6,
  /** Reuse the undeformed coordinates a Subdivision Surface modifier produces for later modifiers. */
  OrcoSubsurfCache = 7,
  /** CPU subdivision refines vertices on multiple threads. */
  SubdivThreadedRefine = 8,
  /** Consecutive particle systems of one object reuse the emitter's legacy face data. */
  ParticleShareTessfaces = 9,
  /** CPU subdivision reuses the previous result's structure when only positions changed. */
  SubdivReuseStructure = 10,
  /** A particle system keeps the emitter's legacy face data while the emitter's structure stays. */
  ParticleKeepTessfaces = 11,
  /** During playback, a Python write that leaves a value unchanged does not redraw editors. */
  PythonUnchangedWriteNoRedraw = 12,
  /**
   * Cycles: shadow rays skip shader nodes that cannot change how much light a surface lets
   * through. Read by Cycles itself (`intern/cycles/scene/svm.cpp`), which does not link this
   * library; listed here so the name is known.
   */
  CyclesShadowSkipUnusedNodes = 13,
  /**
   * Cycles: the device search does not ask the NVIDIA driver whether DLSS is supported (about a
   * second); that is asked when DLSS is first used or shown. Read by Cycles itself
   * (`intern/cycles/util/fork_options.h`); listed here so the name is known.
   */
  CyclesDlssLazyCheck = 14,
  /**
   * Cycles: CUDA renders of scenes without curves use a kernel compiled without the curve
   * traversal, when the build ships one for the card. Read by Cycles itself
   * (`intern/cycles/util/fork_options.h`); listed here so the name is known.
   */
  CyclesCudaNoCurveKernel = 15,
};

/**
 * True when the given fork change is active. When false, the code must take exactly the stock
 * code path.
 *
 * Thread-safe, cheap enough to call from hot code paths.
 */
bool option_enabled(Option option);

/** Name of the option as used in `BLENDER_FORK_DISABLE`. */
const char *option_name(Option option);

}  // namespace blender::fork
