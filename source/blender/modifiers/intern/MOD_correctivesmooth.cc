/* SPDX-FileCopyrightText: 2005 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup modifiers
 *
 * Method of smoothing deformation, also known as 'delta-mush'.
 */

#include <algorithm>
#include <memory>
#include <mutex>

#include "BLI_array.hh"
#include "BLI_fork_options.hh"
#include "BLI_implicit_sharing.hh"
#include "BLI_math_base.hh"
#include "BLI_math_matrix_c.hh"
#include "BLI_math_vector_c.hh"
#include "BLI_offset_indices.hh"
#include "BLI_span.hh"
#include "BLI_task.hh"
#include "BLI_utildefines.hh"
#include "BLI_vector.hh"

#include "BLT_translation.hh"

#include "DNA_mesh_types.h"
#include "DNA_meshdata_types.h"
#include "DNA_object_types.h"
#include "DNA_screen_types.h"

#include "MEM_guardedalloc.h"

#include "BKE_attribute.hh"
#include "BKE_deform.hh"
#include "BKE_editmesh.hh"
#include "BKE_mesh_types.hh"
#include "BKE_mesh_wrapper.hh"

#include "UI_interface_layout.hh"
#include "UI_resources.hh"

#include "RNA_access.hh"
#include "RNA_prototypes.hh"

#include "MOD_modifiertypes.hh"
#include "MOD_ui_common.hh"
#include "MOD_util.hh"

#include "BLO_read_write.hh"

#include "DEG_depsgraph_query.hh"

// #define DEBUG_TIME

#ifdef DEBUG_TIME
#  include "BLI_time.hh"
#  include "BLI_time_utildefines.hh"
#endif

#include "BLI_strict_flags.hh" /* IWYU pragma: keep. Keep last. */

namespace blender {

static void init_data(ModifierData *md)
{
  CorrectiveSmoothModifierData *csmd = reinterpret_cast<CorrectiveSmoothModifierData *>(md);
  INIT_DEFAULT_STRUCT_AFTER(csmd, modifier);

  csmd->delta_cache.deltas = nullptr;
}

static void copy_data(const ModifierData *md, ModifierData *target, const int flag)
{
  const CorrectiveSmoothModifierData *csmd =
      reinterpret_cast<const CorrectiveSmoothModifierData *>(md);
  CorrectiveSmoothModifierData *tcsmd = reinterpret_cast<CorrectiveSmoothModifierData *>(target);

  BKE_modifier_copydata_generic(md, target, flag);

  implicit_sharing::copy_shared_pointer(csmd->bind_coords,
                                        csmd->bind_coords_sharing_info,
                                        &tcsmd->bind_coords,
                                        &tcsmd->bind_coords_sharing_info);

  tcsmd->delta_cache.deltas = nullptr;
  tcsmd->delta_cache.deltas_num = 0;
}

static void freeBind(CorrectiveSmoothModifierData *csmd)
{
  implicit_sharing::free_shared_data(&csmd->bind_coords, &csmd->bind_coords_sharing_info);
  MEM_SAFE_DELETE(csmd->delta_cache.deltas);

  csmd->bind_coords_num = 0;
}

static void free_data(ModifierData *md)
{
  CorrectiveSmoothModifierData *csmd = reinterpret_cast<CorrectiveSmoothModifierData *>(md);
  freeBind(csmd);
}

static void required_data_mask(ModifierData *md, CustomData_MeshMasks *r_cddata_masks)
{
  CorrectiveSmoothModifierData *csmd = reinterpret_cast<CorrectiveSmoothModifierData *>(md);

  /* ask for vertex groups if we need them */
  if (csmd->defgrp_name[0] != '\0') {
    r_cddata_masks->vmask |= CD_MASK_MDEFORMVERT;
  }
}

/* check individual weights for changes and cache values */
static void mesh_get_weights(const MDeformVert *dvert,
                             const int defgrp_index,
                             const uint verts_num,
                             const bool use_invert_vgroup,
                             float *smooth_weights)
{
  uint i;

  for (i = 0; i < verts_num; i++, dvert++) {
    const float w = BKE_defvert_find_weight(dvert, defgrp_index);

    if (use_invert_vgroup == false) {
      smooth_weights[i] = w;
    }
    else {
      smooth_weights[i] = 1.0f - w;
    }
  }
}

static void mesh_get_boundaries(Mesh *mesh, float *smooth_weights)
{
  const Span<int2> edges = mesh->edges();
  const OffsetIndices faces = mesh->faces();
  const Span<int> corner_edges = mesh->corner_edges();

  /* Flag boundary edges so only boundaries are set to 1. */
  uint8_t *boundaries = MEM_new_array_zeroed<uint8_t>(size_t(edges.size()), __func__);

  for (const int64_t i : faces.index_range()) {
    for (const int edge : corner_edges.slice(faces[i])) {
      uint8_t *e_value = &boundaries[edge];
      *e_value |= uint8_t((*e_value) + 1);
    }
  }

  for (const int64_t i : edges.index_range()) {
    if (boundaries[i] == 1) {
      smooth_weights[edges[i][0]] = 0.0f;
      smooth_weights[edges[i][1]] = 0.0f;
    }
  }

  MEM_delete(boundaries);
}

/* -------------------------------------------------------------------- */
/* Simple Weighted Smoothing
 *
 * (average of surrounding verts)
 */
static void smooth_iter__simple(CorrectiveSmoothModifierData *csmd,
                                Mesh *mesh,
                                MutableSpan<float3> vertexCos,
                                const float *smooth_weights,
                                uint iterations)
{
  const float lambda = csmd->lambda;
  int i;

  const int edges_num = mesh->edges_num;
  const Span<int2> edges = mesh->edges();

  struct SmoothingData_Simple {
    float delta[3];
  };
  SmoothingData_Simple *smooth_data = MEM_new_array_zeroed<SmoothingData_Simple>(
      size_t(vertexCos.size()), __func__);

  float *vertex_edge_count_div = MEM_new_array_zeroed<float>(size_t(vertexCos.size()), __func__);

  /* calculate as floats to avoid int->float conversion in #smooth_iter */
  for (i = 0; i < edges_num; i++) {
    vertex_edge_count_div[edges[i][0]] += 1.0f;
    vertex_edge_count_div[edges[i][1]] += 1.0f;
  }

  /* a little confusing, but we can include 'lambda' and smoothing weight
   * here to avoid multiplying for every iteration */
  if (smooth_weights == nullptr) {
    for (i = 0; i < vertexCos.size(); i++) {
      vertex_edge_count_div[i] = lambda * (vertex_edge_count_div[i] ?
                                               (1.0f / vertex_edge_count_div[i]) :
                                               1.0f);
    }
  }
  else {
    for (i = 0; i < vertexCos.size(); i++) {
      vertex_edge_count_div[i] = smooth_weights[i] * lambda *
                                 (vertex_edge_count_div[i] ? (1.0f / vertex_edge_count_div[i]) :
                                                             1.0f);
    }
  }

  /* -------------------------------------------------------------------- */
  /* Main Smoothing Loop */

  while (iterations--) {
    for (i = 0; i < edges_num; i++) {
      SmoothingData_Simple *sd_v1;
      SmoothingData_Simple *sd_v2;
      float edge_dir[3];

      sub_v3_v3v3(edge_dir, vertexCos[edges[i][1]], vertexCos[edges[i][0]]);

      sd_v1 = &smooth_data[edges[i][0]];
      sd_v2 = &smooth_data[edges[i][1]];

      add_v3_v3(sd_v1->delta, edge_dir);
      sub_v3_v3(sd_v2->delta, edge_dir);
    }

    for (i = 0; i < vertexCos.size(); i++) {
      SmoothingData_Simple *sd = &smooth_data[i];
      madd_v3_v3fl(vertexCos[i], sd->delta, vertex_edge_count_div[i]);
      /* zero for the next iteration (saves memset on entire array) */
      memset(sd, 0, sizeof(*sd));
    }
  }

  MEM_delete(vertex_edge_count_div);
  MEM_delete(smooth_data);
}

/* -------------------------------------------------------------------- */
/* Edge-Length Weighted Smoothing
 */
static void smooth_iter__length_weight(CorrectiveSmoothModifierData *csmd,
                                       Mesh *mesh,
                                       MutableSpan<float3> vertexCos,
                                       const float *smooth_weights,
                                       uint iterations)
{
  const float eps = FLT_EPSILON * 10.0f;
  const uint edges_num = uint(mesh->edges_num);
  /* NOTE: the way this smoothing method works, its approx half as strong as the simple-smooth,
   * and 2.0 rarely spikes, double the value for consistent behavior. */
  const float lambda = csmd->lambda * 2.0f;
  const Span<int2> edges = mesh->edges();
  uint i;

  struct SmoothingData_Weighted {
    float delta[3];
    float edge_length_sum;
  };
  SmoothingData_Weighted *smooth_data = MEM_new_array_zeroed<SmoothingData_Weighted>(
      size_t(vertexCos.size()), __func__);

  /* calculate as floats to avoid int->float conversion in #smooth_iter */
  float *vertex_edge_count = MEM_new_array_zeroed<float>(size_t(vertexCos.size()), __func__);
  for (i = 0; i < edges_num; i++) {
    vertex_edge_count[edges[i][0]] += 1.0f;
    vertex_edge_count[edges[i][1]] += 1.0f;
  }

  /* -------------------------------------------------------------------- */
  /* Main Smoothing Loop */

  while (iterations--) {
    for (i = 0; i < edges_num; i++) {
      SmoothingData_Weighted *sd_v1;
      SmoothingData_Weighted *sd_v2;
      float edge_dir[3];
      float edge_dist;

      sub_v3_v3v3(edge_dir, vertexCos[edges[i][1]], vertexCos[edges[i][0]]);
      edge_dist = len_v3(edge_dir);

      /* weight by distance */
      mul_v3_fl(edge_dir, edge_dist);

      sd_v1 = &smooth_data[edges[i][0]];
      sd_v2 = &smooth_data[edges[i][1]];

      add_v3_v3(sd_v1->delta, edge_dir);
      sub_v3_v3(sd_v2->delta, edge_dir);

      sd_v1->edge_length_sum += edge_dist;
      sd_v2->edge_length_sum += edge_dist;
    }

    if (smooth_weights == nullptr) {
      /* fast-path */
      for (i = 0; i < vertexCos.size(); i++) {
        SmoothingData_Weighted *sd = &smooth_data[i];
        /* Divide by sum of all neighbor distances (weighted) and amount of neighbors,
         * (mean average). */
        const float div = sd->edge_length_sum * vertex_edge_count[i];
        if (div > eps) {
#if 0
          /* first calculate the new location */
          mul_v3_fl(sd->delta, 1.0f / div);
          /* then interpolate */
          madd_v3_v3fl(vertexCos[i], sd->delta, lambda);
#else
          /* do this in one step */
          madd_v3_v3fl(vertexCos[i], sd->delta, lambda / div);
#endif
        }
        /* zero for the next iteration (saves memset on entire array) */
        memset(sd, 0, sizeof(*sd));
      }
    }
    else {
      for (i = 0; i < vertexCos.size(); i++) {
        SmoothingData_Weighted *sd = &smooth_data[i];
        const float div = sd->edge_length_sum * vertex_edge_count[i];
        if (div > eps) {
          const float lambda_w = lambda * smooth_weights[i];
          madd_v3_v3fl(vertexCos[i], sd->delta, lambda_w / div);
        }

        memset(sd, 0, sizeof(*sd));
      }
    }
  }

  MEM_delete(vertex_edge_count);
  MEM_delete(smooth_data);
}

static void smooth_iter(CorrectiveSmoothModifierData *csmd,
                        Mesh *mesh,
                        MutableSpan<float3> vertexCos,
                        const float *smooth_weights,
                        uint iterations)
{
  switch (csmd->smooth_type) {
    case MOD_CORRECTIVESMOOTH_SMOOTH_LENGTH_WEIGHT:
      smooth_iter__length_weight(csmd, mesh, vertexCos, smooth_weights, iterations);
      break;

    /* case MOD_CORRECTIVESMOOTH_SMOOTH_SIMPLE: */
    default:
      smooth_iter__simple(csmd, mesh, vertexCos, smooth_weights, iterations);
      break;
  }
}

static void smooth_verts(CorrectiveSmoothModifierData *csmd,
                         Mesh *mesh,
                         const MDeformVert *dvert,
                         const int defgrp_index,
                         MutableSpan<float3> vertexCos)
{
  float *smooth_weights = nullptr;

  if (dvert || (csmd->flag & MOD_CORRECTIVESMOOTH_PIN_BOUNDARY)) {

    smooth_weights = MEM_new_array_uninitialized<float>(size_t(vertexCos.size()), __func__);

    if (dvert) {
      mesh_get_weights(dvert,
                       defgrp_index,
                       uint(vertexCos.size()),
                       (csmd->flag & MOD_CORRECTIVESMOOTH_INVERT_VGROUP) != 0,
                       smooth_weights);
    }
    else {
      std::fill_n(smooth_weights, int(vertexCos.size()), 1.0f);
    }

    if (csmd->flag & MOD_CORRECTIVESMOOTH_PIN_BOUNDARY) {
      mesh_get_boundaries(mesh, smooth_weights);
    }
  }

  smooth_iter(csmd, mesh, vertexCos, smooth_weights, uint(csmd->repeat));

  if (smooth_weights) {
    MEM_delete(smooth_weights);
  }
}

/**
 * Calculate an orthogonal 3x3 matrix from 2 edge vectors.
 * \return false if this loop should be ignored (have zero influence).
 */
static bool calc_tangent_loop(const float v_dir_prev[3],
                              const float v_dir_next[3],
                              float r_tspace[3][3])
{
  if (compare_v3v3(v_dir_prev, v_dir_next, FLT_EPSILON * 10.0f)) [[unlikely]] {
    /* As there are no weights, the value doesn't matter just initialize it. */
    unit_m3(r_tspace);
    return false;
  }

  copy_v3_v3(r_tspace[0], v_dir_prev);
  copy_v3_v3(r_tspace[1], v_dir_next);

  cross_v3_v3v3(r_tspace[2], v_dir_prev, v_dir_next);
  normalize_v3(r_tspace[2]);

  /* Make orthogonal using `r_tspace[2]` as a basis.
   *
   * NOTE: while it seems more logical to use `v_dir_prev` & `v_dir_next` as separate X/Y axis
   * (instead of combining them as is done here). It's not necessary as the directions of the
   * axis aren't important as long as the difference between tangent matrices is equivalent.
   * Some computations can be skipped by combining the two directions,
   * using the cross product for the 3rd axes. */
  add_v3_v3(r_tspace[0], r_tspace[1]);
  normalize_v3(r_tspace[0]);
  cross_v3_v3v3(r_tspace[1], r_tspace[2], r_tspace[0]);

  return true;
}

/**
 * \param r_tangent_spaces: Loop aligned array of tangents.
 * \param r_tangent_weights: Loop aligned array of weights (may be nullptr).
 * \param r_tangent_weights_per_vertex: Vertex aligned array, accumulating weights for each loop
 * (may be nullptr).
 */
static void calc_tangent_spaces(const Mesh *mesh,
                                Span<float3> vertexCos,
                                float (*r_tangent_spaces)[3][3],
                                float *r_tangent_weights,
                                float *r_tangent_weights_per_vertex)
{
  const uint mvert_num = uint(mesh->verts_num);
  const OffsetIndices faces = mesh->faces();
  Span<int> corner_verts = mesh->corner_verts();

  if (r_tangent_weights_per_vertex != nullptr) {
    std::fill_n(r_tangent_weights_per_vertex, int(mvert_num), 0.0f);
  }

  for (const int64_t i : faces.index_range()) {
    const IndexRange face = faces[i];
    int next_corner = int(face.start());
    int term_corner = next_corner + int(face.size());
    int prev_corner = term_corner - 2;
    int curr_corner = term_corner - 1;

    /* loop directions */
    float v_dir_prev[3], v_dir_next[3];

    /* needed entering the loop */
    sub_v3_v3v3(
        v_dir_prev, vertexCos[corner_verts[prev_corner]], vertexCos[corner_verts[curr_corner]]);
    normalize_v3(v_dir_prev);

    for (; next_corner != term_corner;
         prev_corner = curr_corner, curr_corner = next_corner, next_corner++)
    {
      float (*ts)[3] = r_tangent_spaces[curr_corner];

      /* re-use the previous value */
#if 0
      sub_v3_v3v3(
          v_dir_prev, vertexCos[corner_verts[prev_corner]], vertexCos[corner_verts[curr_corner]]);
      normalize_v3(v_dir_prev);
#endif
      sub_v3_v3v3(
          v_dir_next, vertexCos[corner_verts[curr_corner]], vertexCos[corner_verts[next_corner]]);
      normalize_v3(v_dir_next);

      if (calc_tangent_loop(v_dir_prev, v_dir_next, ts)) {
        if (r_tangent_weights != nullptr) {
          const float weight = fabsf(math::safe_acos_approx(dot_v3v3(v_dir_next, v_dir_prev)));
          r_tangent_weights[curr_corner] = weight;
          r_tangent_weights_per_vertex[corner_verts[curr_corner]] += weight;
        }
      }
      else {
        if (r_tangent_weights != nullptr) {
          r_tangent_weights[curr_corner] = 0;
        }
      }

      copy_v3_v3(v_dir_prev, v_dir_next);
    }
  }
}

/* -------------------------------------------------------------------- */
/* Fork: multi-threaded evaluation (option `corrective_smooth_threaded`).
 *
 * The stock code above runs on a single thread because it scatters values: it loops over edges
 * (or face corners) and adds into the two (or one) vertices they touch. The code below computes
 * the same sums per vertex instead ("gather"), which can run in parallel because every vertex
 * only writes its own data.
 *
 * Results are bit-for-bit identical to the stock code: for every vertex the same floating point
 * operations are executed on the same values in the same order. The order is the one in which
 * the stock loops visit the edges and corners of that vertex, which is ascending index order.
 *
 * The vertex -> edge and vertex -> corner tables only depend on the mesh topology. They are built
 * once and cached for as long as the topology arrays stay alive and unmodified. */

namespace fork_corrective_smooth {

struct Topology {
  /** Per vertex, the edges that use it: `edge_index * 2 + side`, ascending. `side` is the index
   * of the vertex within the edge. An edge using the same vertex twice is listed twice. */
  Array<int> vert_edge_offsets;
  Array<int> vert_edge_items;
  /** Per vertex, the face corners that use it, ascending. */
  Array<int> vert_corner_offsets;
  Array<int> vert_corner_items;
  /** Vertices that are part of an edge used by exactly one face. */
  Array<bool> vert_on_boundary;
  /**
   * False when some face uses the same vertex more than once. The stock loop visits the corners
   * of a face starting with the last one, so in that (invalid mesh) case ascending corner order
   * is not the order of the stock code. Use the stock code then.
   */
  bool is_supported = true;
};

struct TopologyKey {
  const ImplicitSharingInfo *edges_info = nullptr;
  const ImplicitSharingInfo *corner_verts_info = nullptr;
  const ImplicitSharingInfo *corner_edges_info = nullptr;
  const ImplicitSharingInfo *face_offsets_info = nullptr;
  int64_t edges_version = 0;
  int64_t corner_verts_version = 0;
  int64_t corner_edges_version = 0;
  int64_t face_offsets_version = 0;
  int verts_num = 0;
  int edges_num = 0;
  int corners_num = 0;
  int faces_num = 0;

  friend bool operator==(const TopologyKey &a, const TopologyKey &b) = default;

  bool is_cacheable() const
  {
    return edges_info && corner_verts_info && corner_edges_info && face_offsets_info;
  }

  bool is_expired() const
  {
    return edges_info->is_expired() || corner_verts_info->is_expired() ||
           corner_edges_info->is_expired() || face_offsets_info->is_expired();
  }
};

struct TopologyCacheItem {
  TopologyKey key;
  std::shared_ptr<const Topology> topology;
};

/**
 * Cache of topology tables. Items hold a weak reference on the sharing info of the arrays they
 * were built from, so the info pointers in the key cannot be reused by other data while the item
 * exists. Items whose data was freed are removed when a new item is added.
 */
struct TopologyCache {
  std::mutex mutex;
  Vector<TopologyCacheItem> items;

  static void add_weak_users(const TopologyKey &key)
  {
    key.edges_info->add_weak_user();
    key.corner_verts_info->add_weak_user();
    key.corner_edges_info->add_weak_user();
    key.face_offsets_info->add_weak_user();
  }

  static void remove_weak_users(const TopologyKey &key)
  {
    key.edges_info->remove_weak_user_and_delete_if_last();
    key.corner_verts_info->remove_weak_user_and_delete_if_last();
    key.corner_edges_info->remove_weak_user_and_delete_if_last();
    key.face_offsets_info->remove_weak_user_and_delete_if_last();
  }

  ~TopologyCache()
  {
    for (const TopologyCacheItem &item : items) {
      remove_weak_users(item.key);
    }
  }
};

static TopologyCache &topology_cache()
{
  static TopologyCache cache;
  return cache;
}

static TopologyKey topology_key(const Mesh &mesh)
{
  TopologyKey key;
  const bke::AttributeAccessor attributes = mesh.attributes();
  const bke::AttributeReader edges = attributes.lookup<int2>(".edge_verts", bke::AttrDomain::Edge);
  const bke::AttributeReader corner_verts = attributes.lookup<int>(".corner_vert",
                                                                   bke::AttrDomain::Corner);
  const bke::AttributeReader corner_edges = attributes.lookup<int>(".corner_edge",
                                                                   bke::AttrDomain::Corner);
  key.edges_info = edges.sharing_info;
  key.corner_verts_info = corner_verts.sharing_info;
  key.corner_edges_info = corner_edges.sharing_info;
  key.face_offsets_info = mesh.runtime->face_offsets_sharing_info;
  if (key.is_cacheable()) {
    key.edges_version = key.edges_info->version();
    key.corner_verts_version = key.corner_verts_info->version();
    key.corner_edges_version = key.corner_edges_info->version();
    key.face_offsets_version = key.face_offsets_info->version();
  }
  key.verts_num = mesh.verts_num;
  key.edges_num = mesh.edges_num;
  key.corners_num = mesh.corners_num;
  key.faces_num = mesh.faces_num;
  return key;
}

static std::shared_ptr<const Topology> topology_build(const Mesh &mesh)
{
  const int verts_num = mesh.verts_num;
  const Span<int2> edges = mesh.edges();
  const OffsetIndices faces = mesh.faces();
  const Span<int> corner_verts = mesh.corner_verts();
  const Span<int> corner_edges = mesh.corner_edges();

  std::shared_ptr<Topology> topology = std::make_shared<Topology>();

  /* Vertex -> edges, in ascending edge order. */
  topology->vert_edge_offsets.reinitialize(verts_num + 1);
  topology->vert_edge_offsets.fill(0);
  for (const int2 &edge : edges) {
    topology->vert_edge_offsets[edge[0] + 1]++;
    topology->vert_edge_offsets[edge[1] + 1]++;
  }
  for (int i = 0; i < verts_num; i++) {
    topology->vert_edge_offsets[i + 1] += topology->vert_edge_offsets[i];
  }
  topology->vert_edge_items.reinitialize(edges.size() * 2);
  {
    Array<int> cursor(topology->vert_edge_offsets.as_span().take_front(verts_num));
    for (const int64_t edge_i : edges.index_range()) {
      const int2 &edge = edges[edge_i];
      topology->vert_edge_items[cursor[edge[0]]++] = int(edge_i) * 2;
      topology->vert_edge_items[cursor[edge[1]]++] = int(edge_i) * 2 + 1;
    }
  }

  /* Vertex -> corners, in ascending corner order. */
  topology->vert_corner_offsets.reinitialize(verts_num + 1);
  topology->vert_corner_offsets.fill(0);
  for (const int vert : corner_verts) {
    topology->vert_corner_offsets[vert + 1]++;
  }
  for (int i = 0; i < verts_num; i++) {
    topology->vert_corner_offsets[i + 1] += topology->vert_corner_offsets[i];
  }
  topology->vert_corner_items.reinitialize(corner_verts.size());
  {
    Array<int> cursor(topology->vert_corner_offsets.as_span().take_front(verts_num));
    Array<int> last_face(verts_num, -1);
    for (const int64_t face_i : faces.index_range()) {
      for (const int64_t corner : faces[face_i]) {
        const int vert = corner_verts[corner];
        if (last_face[vert] == int(face_i)) {
          topology->is_supported = false;
        }
        last_face[vert] = int(face_i);
        topology->vert_corner_items[cursor[vert]++] = int(corner);
      }
    }
  }

  /* Boundary vertices, same rule as #mesh_get_boundaries. */
  topology->vert_on_boundary.reinitialize(verts_num);
  topology->vert_on_boundary.fill(false);
  {
    Array<uint8_t> edge_users(edges.size(), 0);
    for (const int edge : corner_edges) {
      if (edge_users[edge] < 2) {
        edge_users[edge]++;
      }
    }
    for (const int64_t edge_i : edges.index_range()) {
      if (edge_users[edge_i] == 1) {
        topology->vert_on_boundary[edges[edge_i][0]] = true;
        topology->vert_on_boundary[edges[edge_i][1]] = true;
      }
    }
  }

  return topology;
}

static std::shared_ptr<const Topology> topology_ensure(const Mesh &mesh)
{
  const TopologyKey key = topology_key(mesh);
  if (!key.is_cacheable()) {
    return topology_build(mesh);
  }

  TopologyCache &cache = topology_cache();
  {
    std::lock_guard lock(cache.mutex);
    for (const TopologyCacheItem &item : cache.items) {
      if (item.key == key) {
        return item.topology;
      }
    }
  }

  /* Build outside of the lock, other objects are evaluated at the same time. */
  std::shared_ptr<const Topology> topology = topology_build(mesh);

  std::lock_guard lock(cache.mutex);
  /* Drop items whose arrays were freed, or that describe an older version of the same arrays. */
  for (int64_t i = cache.items.size() - 1; i >= 0; i--) {
    const TopologyKey &other = cache.items[i].key;
    const bool is_same_arrays = other.edges_info == key.edges_info &&
                                other.corner_verts_info == key.corner_verts_info &&
                                other.corner_edges_info == key.corner_edges_info &&
                                other.face_offsets_info == key.face_offsets_info;
    if (other == key) {
      /* Another thread added the same item in the meantime. */
      return cache.items[i].topology;
    }
    if (other.is_expired() || is_same_arrays) {
      TopologyCache::remove_weak_users(other);
      cache.items.remove_and_reorder(i);
    }
  }
  TopologyCache::add_weak_users(key);
  cache.items.append({key, topology});
  return topology;
}

/** Same result as #smooth_verts. */
static void smooth_verts_threaded(CorrectiveSmoothModifierData *csmd,
                                  const Mesh *mesh,
                                  const Topology &topology,
                                  const MDeformVert *dvert,
                                  const int defgrp_index,
                                  MutableSpan<float3> vertexCos)
{
  const int verts_num = int(vertexCos.size());
  const Span<int2> edges = mesh->edges();
  const IndexRange verts_range(verts_num);
  const Span<int> vert_edge_offsets = topology.vert_edge_offsets;
  const Span<int> vert_edge_items = topology.vert_edge_items;

  /* Smoothing weights, see #mesh_get_weights and #mesh_get_boundaries. */
  Array<float> smooth_weights_alloc;
  const float *smooth_weights = nullptr;
  if (dvert || (csmd->flag & MOD_CORRECTIVESMOOTH_PIN_BOUNDARY)) {
    smooth_weights_alloc.reinitialize(verts_num);
    const bool use_invert_vgroup = (csmd->flag & MOD_CORRECTIVESMOOTH_INVERT_VGROUP) != 0;
    const bool use_pin_boundary = (csmd->flag & MOD_CORRECTIVESMOOTH_PIN_BOUNDARY) != 0;
    threading::parallel_for(verts_range, 4096, [&](const IndexRange range) {
      for (const int64_t i : range) {
        float weight = 1.0f;
        if (dvert) {
          const float w = BKE_defvert_find_weight(&dvert[i], defgrp_index);
          weight = use_invert_vgroup ? (1.0f - w) : w;
        }
        if (use_pin_boundary && topology.vert_on_boundary[i]) {
          weight = 0.0f;
        }
        smooth_weights_alloc[i] = weight;
      }
    });
    smooth_weights = smooth_weights_alloc.data();
  }

  uint iterations = uint(csmd->repeat);
  /* Small chunks, so that meshes with a few thousand vertices still use many threads. */
  const int64_t grain_size = 512;

  if (csmd->smooth_type == MOD_CORRECTIVESMOOTH_SMOOTH_LENGTH_WEIGHT) {
    /* See #smooth_iter__length_weight. */
    const float eps = FLT_EPSILON * 10.0f;
    const float lambda = csmd->lambda * 2.0f;
    /* Every iteration reads the positions of the previous one and writes into the other buffer,
     * so a single parallel loop per iteration is enough. The direction and length of an edge are
     * computed once for each of its two vertices, from the same values with the same operations
     * as the stock code computes them once per edge. */
    Array<float3> buffer(verts_num, NoInitialization());
    MutableSpan<float3> src = vertexCos;
    MutableSpan<float3> dst = buffer;

    while (iterations--) {
      threading::parallel_for(verts_range, grain_size, [&](const IndexRange range) {
        for (const int64_t i : range) {
          float delta[3] = {0.0f, 0.0f, 0.0f};
          float edge_length_sum = 0.0f;
          const int items_start = vert_edge_offsets[i];
          const int items_end = vert_edge_offsets[i + 1];
          for (int item_i = items_start; item_i < items_end; item_i++) {
            const int item = vert_edge_items[item_i];
            const int2 &edge = edges[item >> 1];
            float edge_dir[3];
            float edge_dist;
            sub_v3_v3v3(edge_dir, src[edge[1]], src[edge[0]]);
            edge_dist = len_v3(edge_dir);
            /* weight by distance */
            mul_v3_fl(edge_dir, edge_dist);
            if ((item & 1) == 0) {
              add_v3_v3(delta, edge_dir);
            }
            else {
              sub_v3_v3(delta, edge_dir);
            }
            edge_length_sum += edge_dist;
          }
          const float vertex_edge_count = float(items_end - items_start);
          const float div = edge_length_sum * vertex_edge_count;
          float co[3];
          copy_v3_v3(co, src[i]);
          if (div > eps) {
            if (smooth_weights == nullptr) {
              madd_v3_v3fl(co, delta, lambda / div);
            }
            else {
              const float lambda_w = lambda * smooth_weights[i];
              madd_v3_v3fl(co, delta, lambda_w / div);
            }
          }
          copy_v3_v3(dst[i], co);
        }
      });
      std::swap(src, dst);
    }
    if (src.data() != vertexCos.data()) {
      threading::parallel_for(verts_range, 8192, [&](const IndexRange range) {
        vertexCos.slice(range).copy_from(src.slice(range));
      });
    }
  }
  else {
    /* See #smooth_iter__simple. */
    const float lambda = csmd->lambda;
    Array<float> vertex_edge_count_div(verts_num);

    threading::parallel_for(verts_range, 4096, [&](const IndexRange range) {
      for (const int64_t i : range) {
        const float count = float(vert_edge_offsets[i + 1] - vert_edge_offsets[i]);
        if (smooth_weights == nullptr) {
          vertex_edge_count_div[i] = lambda * (count ? (1.0f / count) : 1.0f);
        }
        else {
          vertex_edge_count_div[i] = smooth_weights[i] * lambda *
                                     (count ? (1.0f / count) : 1.0f);
        }
      }
    });

    /* See the comment in the length-weighted branch above. */
    Array<float3> buffer(verts_num, NoInitialization());
    MutableSpan<float3> src = vertexCos;
    MutableSpan<float3> dst = buffer;

    while (iterations--) {
      threading::parallel_for(verts_range, grain_size, [&](const IndexRange range) {
        for (const int64_t i : range) {
          float delta[3] = {0.0f, 0.0f, 0.0f};
          const int items_end = vert_edge_offsets[i + 1];
          for (int item_i = vert_edge_offsets[i]; item_i < items_end; item_i++) {
            const int item = vert_edge_items[item_i];
            const int2 &edge = edges[item >> 1];
            float edge_dir[3];
            sub_v3_v3v3(edge_dir, src[edge[1]], src[edge[0]]);
            if ((item & 1) == 0) {
              add_v3_v3(delta, edge_dir);
            }
            else {
              sub_v3_v3(delta, edge_dir);
            }
          }
          float co[3];
          copy_v3_v3(co, src[i]);
          madd_v3_v3fl(co, delta, vertex_edge_count_div[i]);
          copy_v3_v3(dst[i], co);
        }
      });
      std::swap(src, dst);
    }
    if (src.data() != vertexCos.data()) {
      threading::parallel_for(verts_range, 8192, [&](const IndexRange range) {
        vertexCos.slice(range).copy_from(src.slice(range));
      });
    }
  }
}

/** Same result as #calc_tangent_spaces followed by the "delta mush" loop of the modifier. */
static void apply_deltas_threaded(const CorrectiveSmoothModifierData *csmd,
                                  const Mesh *mesh,
                                  const Topology &topology,
                                  MutableSpan<float3> vertexCos)
{
  const OffsetIndices faces = mesh->faces();
  const Span<int> corner_verts = mesh->corner_verts();
  const float scale = csmd->scale;
  const float (*deltas)[3] = csmd->delta_cache.deltas;

  Array<float[3][3]> tangent_spaces(corner_verts.size(), NoInitialization());
  Array<float> tangent_weights(corner_verts.size(), NoInitialization());

  /* Tangent space and weight of every corner. Each face only writes its own corners. */
  threading::parallel_for(faces.index_range(), 1024, [&](const IndexRange range) {
    for (const int64_t i : range) {
      const IndexRange face = faces[i];
      int next_corner = int(face.start());
      int term_corner = next_corner + int(face.size());
      int prev_corner = term_corner - 2;
      int curr_corner = term_corner - 1;

      float v_dir_prev[3], v_dir_next[3];

      sub_v3_v3v3(
          v_dir_prev, vertexCos[corner_verts[prev_corner]], vertexCos[corner_verts[curr_corner]]);
      normalize_v3(v_dir_prev);

      for (; next_corner != term_corner;
           prev_corner = curr_corner, curr_corner = next_corner, next_corner++)
      {
        float (*ts)[3] = tangent_spaces[curr_corner];

        sub_v3_v3v3(
            v_dir_next, vertexCos[corner_verts[curr_corner]], vertexCos[corner_verts[next_corner]]);
        normalize_v3(v_dir_next);

        if (calc_tangent_loop(v_dir_prev, v_dir_next, ts)) {
          tangent_weights[curr_corner] = fabsf(
              math::safe_acos_approx(dot_v3v3(v_dir_next, v_dir_prev)));
        }
        else {
          tangent_weights[curr_corner] = 0;
        }

        copy_v3_v3(v_dir_prev, v_dir_next);
      }
    }
  });

  /* Per vertex: sum the weights of its corners, then add the weighted deltas. Both in ascending
   * corner order, like the stock loops. Corners with a zero weight add `+0.0f` to the sum here,
   * where the stock code skips them; that does not change a sum of non-negative values. */
  const Span<int> vert_corner_offsets = topology.vert_corner_offsets;
  const Span<int> vert_corner_items = topology.vert_corner_items;
  threading::parallel_for(vertexCos.index_range(), 2048, [&](const IndexRange range) {
    for (const int64_t v_index : range) {
      const int items_start = vert_corner_offsets[v_index];
      const int items_end = vert_corner_offsets[v_index + 1];
      float tangent_weights_per_vertex = 0.0f;
      for (int item_i = items_start; item_i < items_end; item_i++) {
        tangent_weights_per_vertex += tangent_weights[vert_corner_items[item_i]];
      }
      for (int item_i = items_start; item_i < items_end; item_i++) {
        const int l_index = vert_corner_items[item_i];
        const float weight = tangent_weights[l_index] / tangent_weights_per_vertex;
        if (!(weight > 0.0f)) [[unlikely]] {
          /* Catches zero & divide by zero. */
          continue;
        }

        float delta[3];
        mul_v3_m3v3(delta, tangent_spaces[l_index], deltas[l_index]);
        mul_v3_fl(delta, weight);
        madd_v3_v3fl(vertexCos[v_index], delta, scale);
      }
    }
  });
}

/**
 * Topology tables for the threaded code, or null when the stock code has to be used.
 */
static std::shared_ptr<const Topology> topology_for_threaded_eval(const Mesh *mesh,
                                                                  const Span<float3> vertexCos)
{
  if (!fork::option_enabled(fork::Option::CorrectiveSmoothThreaded)) {
    return nullptr;
  }
  if (mesh == nullptr || mesh->verts_num != vertexCos.size()) {
    return nullptr;
  }
  std::shared_ptr<const Topology> topology = topology_ensure(*mesh);
  if (!topology->is_supported) {
    return nullptr;
  }
  return topology;
}

}  // namespace fork_corrective_smooth

static void store_cache_settings(CorrectiveSmoothModifierData *csmd)
{
  csmd->delta_cache.lambda = csmd->lambda;
  csmd->delta_cache.repeat = csmd->repeat;
  csmd->delta_cache.flag = csmd->flag;
  csmd->delta_cache.smooth_type = csmd->smooth_type;
  csmd->delta_cache.rest_source = csmd->rest_source;
}

static bool cache_settings_equal(CorrectiveSmoothModifierData *csmd)
{
  return (csmd->delta_cache.lambda == csmd->lambda && csmd->delta_cache.repeat == csmd->repeat &&
          csmd->delta_cache.flag == csmd->flag &&
          csmd->delta_cache.smooth_type == csmd->smooth_type &&
          csmd->delta_cache.rest_source == csmd->rest_source);
}

/**
 * This calculates #CorrectiveSmoothModifierData.delta_cache
 * It's not run on every update (during animation for example).
 */
static void calc_deltas(CorrectiveSmoothModifierData *csmd,
                        Mesh *mesh,
                        const MDeformVert *dvert,
                        const int defgrp_index,
                        const Span<float3> rest_coords)
{
  const Span<int> corner_verts = mesh->corner_verts();

  Array<float3> smooth_vertex_coords(rest_coords);

  uint l_index;

  float (*tangent_spaces)[3][3] = MEM_new_array_uninitialized<float[3][3]>(
      size_t(corner_verts.size()), __func__);

  if (csmd->delta_cache.deltas_num != uint(corner_verts.size())) {
    MEM_SAFE_DELETE(csmd->delta_cache.deltas);
  }

  /* allocate deltas if they have not yet been allocated, otherwise we will just write over them */
  if (!csmd->delta_cache.deltas) {
    csmd->delta_cache.deltas_num = uint(corner_verts.size());
    csmd->delta_cache.deltas = MEM_new_array_uninitialized<float[3]>(size_t(corner_verts.size()),
                                                                     __func__);
  }

  smooth_verts(csmd, mesh, dvert, defgrp_index, smooth_vertex_coords);

  calc_tangent_spaces(mesh, smooth_vertex_coords, tangent_spaces, nullptr, nullptr);

  std::fill_n(&csmd->delta_cache.deltas[0][0], int(corner_verts.size()) * 3, 0.0f);

  for (l_index = 0; l_index < corner_verts.size(); l_index++) {
    const int v_index = corner_verts[l_index];
    float delta[3];
    sub_v3_v3v3(delta, rest_coords[v_index], smooth_vertex_coords[v_index]);

    float imat[3][3];
    if (!invert_m3_m3(imat, tangent_spaces[l_index])) [[unlikely]] {
      transpose_m3_m3(imat, tangent_spaces[l_index]);
    }
    mul_v3_m3v3(csmd->delta_cache.deltas[l_index], imat, delta);
  }

  MEM_SAFE_DELETE(tangent_spaces);
}

static void correctivesmooth_modifier_do(ModifierData *md,
                                         Depsgraph *depsgraph,
                                         Object *ob,
                                         Mesh *mesh,
                                         MutableSpan<float3> vertexCos,
                                         BMEditMesh *em)
{
  CorrectiveSmoothModifierData *csmd = reinterpret_cast<CorrectiveSmoothModifierData *>(md);

  const bool force_delta_cache_update =
      /* XXX, take care! if mesh data itself changes we need to forcefully recalculate deltas */
      !cache_settings_equal(csmd) ||
      ((csmd->rest_source == MOD_CORRECTIVESMOOTH_RESTSOURCE_ORCO) &&
       (ob->data->recalc & ID_RECALC_ALL));

  Span<int> corner_verts = mesh->corner_verts();

  bool use_only_smooth = (csmd->flag & MOD_CORRECTIVESMOOTH_ONLY_SMOOTH) != 0;
  const MDeformVert *dvert = nullptr;
  int defgrp_index;

  MOD_get_vgroup(ob, mesh, csmd->defgrp_name, &dvert, &defgrp_index);

  /* if rest bind_coords not are defined, set them (only run during bind) */
  if ((csmd->rest_source == MOD_CORRECTIVESMOOTH_RESTSOURCE_BIND) &&
      /* signal to recalculate, whoever sets MUST also free bind coords */
      (csmd->bind_coords_num == uint(-1)))
  {
    if (DEG_is_active(depsgraph)) {
      BLI_assert(csmd->bind_coords == nullptr);
      csmd->bind_coords = MEM_new_array_uninitialized<float[3]>(size_t(vertexCos.size()),
                                                                __func__);
      csmd->bind_coords_sharing_info = implicit_sharing::info_for_mem_free(csmd->bind_coords);
      memcpy(csmd->bind_coords, vertexCos.data(), size_t(vertexCos.size_in_bytes()));
      csmd->bind_coords_num = uint(vertexCos.size());
      BLI_assert(csmd->bind_coords != nullptr);

      /* Copy bound data to the original modifier. */
      CorrectiveSmoothModifierData *csmd_orig = reinterpret_cast<CorrectiveSmoothModifierData *>(
          BKE_modifier_get_original(ob, &csmd->modifier));
      implicit_sharing::copy_shared_pointer(csmd->bind_coords,
                                            csmd->bind_coords_sharing_info,
                                            &csmd_orig->bind_coords,
                                            &csmd_orig->bind_coords_sharing_info);

      csmd_orig->bind_coords_num = csmd->bind_coords_num;
    }
    else {
      BKE_modifier_set_error(ob, md, "Attempt to bind from inactive dependency graph");
    }
  }

  /* Fork: tables for the multi-threaded code path, null to use the stock code. */
  const std::shared_ptr<const fork_corrective_smooth::Topology> fork_topology =
      fork_corrective_smooth::topology_for_threaded_eval(mesh, vertexCos);

  if (use_only_smooth) [[unlikely]] {
    if (fork_topology) {
      fork_corrective_smooth::smooth_verts_threaded(
          csmd, mesh, *fork_topology, dvert, defgrp_index, vertexCos);
      return;
    }
    smooth_verts(csmd, mesh, dvert, defgrp_index, vertexCos);
    return;
  }

  if ((csmd->rest_source == MOD_CORRECTIVESMOOTH_RESTSOURCE_BIND) &&
      (csmd->bind_coords == nullptr))
  {
    BKE_modifier_set_error(ob, md, "Bind data required");
    goto error;
  }

  /* If the number of verts has changed, the bind is invalid, so we do nothing */
  if (csmd->rest_source == MOD_CORRECTIVESMOOTH_RESTSOURCE_BIND) {
    if (csmd->bind_coords_num != vertexCos.size()) {
      BKE_modifier_set_error(ob,
                             md,
                             "Bind vertex count mismatch: %u to %u",
                             csmd->bind_coords_num,
                             uint(vertexCos.size()));
      goto error;
    }
  }
  else {
    /* MOD_CORRECTIVESMOOTH_RESTSOURCE_ORCO */
    if (ob->type != OB_MESH) {
      BKE_modifier_set_error(ob, md, "Object is not a mesh");
      goto error;
    }
    else {
      const Mesh *orig_mesh = id_cast<const Mesh *>(ob->data);
      const BMesh *orig_bm = BKE_editmesh_bmesh_get(orig_mesh);
      const int orig_verts_num = orig_bm ? orig_bm->totvert : orig_mesh->verts_num;

      if (orig_verts_num != vertexCos.size()) {
        BKE_modifier_set_error(ob,
                               md,
                               "Original vertex count mismatch: %u to %u",
                               uint(orig_verts_num),
                               uint(vertexCos.size()));
        goto error;
      }
    }
  }

  /* check to see if our deltas are still valid */
  if (!csmd->delta_cache.deltas || (csmd->delta_cache.deltas_num != corner_verts.size()) ||
      force_delta_cache_update)
  {
    Array<float3> rest_coords_alloc;
    Span<float3> rest_coords;

    store_cache_settings(csmd);

    if (csmd->rest_source == MOD_CORRECTIVESMOOTH_RESTSOURCE_BIND) {
      /* caller needs to do sanity check here */
      csmd->bind_coords_num = uint(vertexCos.size());
      rest_coords = {reinterpret_cast<const float3 *>(csmd->bind_coords), csmd->bind_coords_num};
    }
    else {
      if (em) {
        const BMesh *bm = BKE_editmesh_bmesh_get(mesh);
        rest_coords_alloc = BKE_editmesh_vert_coords_alloc_orco(bm);
        rest_coords = rest_coords_alloc;
      }
      else {
        const Mesh *object_mesh = id_cast<const Mesh *>(ob->data);
        rest_coords = object_mesh->vert_positions();
      }
    }

#ifdef DEBUG_TIME
    TIMEIT_START(corrective_smooth_deltas);
#endif

    calc_deltas(csmd, mesh, dvert, defgrp_index, rest_coords);

#ifdef DEBUG_TIME
    TIMEIT_END(corrective_smooth_deltas);
#endif
  }

  if (csmd->rest_source == MOD_CORRECTIVESMOOTH_RESTSOURCE_BIND) {
    /* this could be a check, but at this point it _must_ be valid */
    BLI_assert(csmd->bind_coords_num == vertexCos.size() && csmd->delta_cache.deltas);
  }

#ifdef DEBUG_TIME
  TIMEIT_START(corrective_smooth);
#endif

  if (fork_topology) {
    /* Fork: multi-threaded version of the code below, with identical results. */
    fork_corrective_smooth::smooth_verts_threaded(
        csmd, mesh, *fork_topology, dvert, defgrp_index, vertexCos);
    fork_corrective_smooth::apply_deltas_threaded(csmd, mesh, *fork_topology, vertexCos);
    return;
  }

  /* do the actual delta mush */
  smooth_verts(csmd, mesh, dvert, defgrp_index, vertexCos);

  {

    const float scale = csmd->scale;

    float (*tangent_spaces)[3][3] = MEM_new_array_uninitialized<float[3][3]>(
        size_t(corner_verts.size()), __func__);
    float *tangent_weights = MEM_new_array_uninitialized<float>(size_t(corner_verts.size()),
                                                                __func__);
    float *tangent_weights_per_vertex = MEM_new_array_uninitialized<float>(
        size_t(vertexCos.size()), __func__);

    calc_tangent_spaces(
        mesh, vertexCos, tangent_spaces, tangent_weights, tangent_weights_per_vertex);

    for (const int64_t l_index : corner_verts.index_range()) {
      const int v_index = corner_verts[l_index];
      const float weight = tangent_weights[l_index] / tangent_weights_per_vertex[v_index];
      if (!(weight > 0.0f)) [[unlikely]] {
        /* Catches zero & divide by zero. */
        continue;
      }

      float delta[3];
      mul_v3_m3v3(delta, tangent_spaces[l_index], csmd->delta_cache.deltas[l_index]);
      mul_v3_fl(delta, weight);
      madd_v3_v3fl(vertexCos[v_index], delta, scale);
    }

    MEM_delete(tangent_spaces);
    MEM_delete(tangent_weights);
    MEM_delete(tangent_weights_per_vertex);
  }

#ifdef DEBUG_TIME
  TIMEIT_END(corrective_smooth);
#endif

  return;

  /* when the modifier fails to execute */
error:
  MEM_SAFE_DELETE(csmd->delta_cache.deltas);
  csmd->delta_cache.deltas_num = 0;
}

static void deform_verts(ModifierData *md,
                         const ModifierEvalContext *ctx,
                         Mesh *mesh,
                         MutableSpan<float3> positions)
{
  correctivesmooth_modifier_do(md, ctx->depsgraph, ctx->object, mesh, positions, nullptr);
}

static void panel_draw(const bContext * /*C*/, Panel *panel)
{
  ui::Layout &layout = *panel->layout;

  PointerRNA ob_ptr;
  PointerRNA *ptr = modifier_panel_get_property_pointers(panel, &ob_ptr);

  layout.use_property_split_set(true);

  layout.prop(ptr, "factor", UI_ITEM_NONE, IFACE_("Factor"), ICON_NONE);
  layout.prop(ptr, "iterations", UI_ITEM_NONE, std::nullopt, ICON_NONE);
  layout.prop(ptr, "scale", UI_ITEM_NONE, std::nullopt, ICON_NONE);
  layout.prop(ptr, "smooth_type", UI_ITEM_NONE, std::nullopt, ICON_NONE);

  modifier_vgroup_ui(layout, ptr, &ob_ptr, "vertex_group", "invert_vertex_group", std::nullopt);

  layout.prop(ptr, "use_only_smooth", UI_ITEM_NONE, std::nullopt, ICON_NONE);
  layout.prop(ptr, "use_pin_boundary", UI_ITEM_NONE, std::nullopt, ICON_NONE);

  layout.prop(ptr, "rest_source", UI_ITEM_NONE, std::nullopt, ICON_NONE);
  if (RNA_enum_get(ptr, "rest_source") == MOD_CORRECTIVESMOOTH_RESTSOURCE_BIND) {
    layout.op("OBJECT_OT_correctivesmooth_bind",
              (RNA_boolean_get(ptr, "is_bind") ? IFACE_("Unbind") : IFACE_("Bind")),
              ICON_NONE);
  }

  modifier_error_message_draw(layout, ptr);
}

static void panel_register(ARegionType *region_type)
{
  modifier_panel_register(region_type, eModifierType_CorrectiveSmooth, panel_draw);
}

static void blend_write(BlendWriter *writer, const ID *id_owner, const ModifierData *md)
{
  const CorrectiveSmoothModifierData *csmd =
      reinterpret_cast<const CorrectiveSmoothModifierData *>(md);
  const bool is_undo = writer->is_undo();
  const bool without_bind_data = ID_IS_OVERRIDE_LIBRARY(id_owner) && !is_undo &&
                                 (md->flag & eModifierFlag_OverrideLibrary_Local) == 0;
  if (without_bind_data) {
    /* Modifier coming from linked data cannot be bound from an override, so we can remove all
     * binding data, can save a significant amount of memory. */
    BLI_assert(!ID_IS_LINKED(id_owner));
    writer->write_struct(csmd, [](BlendStructWriter<CorrectiveSmoothModifierData> &struct_writer) {
      struct_writer.shallow_data.bind_coords_num = 0;
      struct_writer.shallow_data.bind_coords = nullptr;
      struct_writer.shallow_data.bind_coords_sharing_info = nullptr;
    });
    return;
  }

  if (csmd->bind_coords != nullptr) {
    writer->write_shared(csmd->bind_coords,
                         sizeof(float[3]) * csmd->bind_coords_num,
                         csmd->bind_coords_sharing_info,
                         [&]() {
                           writer->write_float3_array(
                               csmd->bind_coords_num,
                               reinterpret_cast<const float *>(csmd->bind_coords));
                         });
  }

  writer->write_struct(csmd);
}

static void blend_read(BlendDataReader *reader, ModifierData *md)
{
  CorrectiveSmoothModifierData *csmd = reinterpret_cast<CorrectiveSmoothModifierData *>(md);

  if (csmd->bind_coords) {
    csmd->bind_coords_sharing_info = BLO_read_shared(reader, &csmd->bind_coords, [&]() {
      BLO_read_array_and_validate_size(
          reader, reinterpret_cast<float **>(&csmd->bind_coords), &csmd->bind_coords_num, 3);
      return csmd->bind_coords ? implicit_sharing::info_for_mem_free(csmd->bind_coords) : nullptr;
    });
  }

  /* runtime only */
  csmd->delta_cache.deltas = nullptr;
  csmd->delta_cache.deltas_num = 0;
}

ModifierTypeInfo modifierType_CorrectiveSmooth = {
    /*idname*/ "CorrectiveSmooth",
    /*name*/ N_("CorrectiveSmooth"),
    /*struct_name*/ "CorrectiveSmoothModifierData",
    /*struct_size*/ sizeof(CorrectiveSmoothModifierData),
    /*srna*/ &RNA_CorrectiveSmoothModifier,
    /*type*/ ModifierTypeType::OnlyDeform,
    /*flags*/ eModifierTypeFlag_AcceptsMesh | eModifierTypeFlag_SupportsEditmode,
    /*icon*/ ICON_MOD_SMOOTH,

    /*copy_data*/ copy_data,

    /*deform_verts*/ deform_verts,
    /*deform_matrices*/ nullptr,
    /*deform_verts_EM*/ nullptr,
    /*deform_matrices_EM*/ nullptr,
    /*modify_mesh*/ nullptr,
    /*modify_geometry_set*/ nullptr,

    /*init_data*/ init_data,
    /*required_data_mask*/ required_data_mask,
    /*free_data*/ free_data,
    /*is_disabled*/ nullptr,
    /*update_depsgraph*/ nullptr,
    /*depends_on_time*/ nullptr,
    /*depends_on_normals*/ nullptr,
    /*foreach_ID_link*/ nullptr,
    /*foreach_tex_link*/ nullptr,
    /*free_runtime_data*/ nullptr,
    /*panel_register*/ panel_register,
    /*blend_write*/ blend_write,
    /*blend_read*/ blend_read,
    /*foreach_cache*/ nullptr,
    /*foreach_working_space_color*/ nullptr,
};

}  // namespace blender
