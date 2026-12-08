/* SPDX-FileCopyrightText: 2005 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup bke
 */

#include "DNA_cloth_types.h"
#include "DNA_customdata_types.h"
#include "DNA_key_types.h"
#include "DNA_mesh_types.h"
#include "DNA_meshdata_types.h"
#include "DNA_object_types.h"
#include "DNA_scene_types.h"

#include <cstdio>
#include <memory>
#include <mutex>
#include <optional>

#include <atomic>

#include "BLI_fileops.hh"
#include "BLI_fork_options.hh"
#include "BLI_path_utils.hh"
#include "BLI_implicit_sharing.hh"
#include "BLI_array_utils.hh"
#include "BLI_linklist.hh"
#include "BLI_math_geom_c.hh"
#include "BLI_math_matrix_c.hh"
#include "BLI_math_vector_types.hh"
#include "BLI_span.hh"
#include "BLI_task.hh"
#include "BLI_utildefines.hh"
#include "BLI_vector.hh"

#include "BKE_editmesh.hh"
#include "BKE_editmesh_cache.hh"
#include "BKE_geometry_set.hh"
#include "BKE_key.hh"
#include "BKE_layer.hh"
#include "BKE_lib_id.hh"
#include "BKE_material.hh"
#include "BKE_mesh.hh"
#include "BKE_mesh_iterators.hh"
#include "BKE_mesh_runtime.hh"
#include "BKE_mesh_wrapper.hh"
#include "BKE_modifier.hh"
#include "BKE_multires.hh"
#include "BKE_object.hh"
#include "BKE_object_types.hh"
#include "BKE_paint.hh"

#include "BKE_shrinkwrap.hh"
#include "DEG_depsgraph.hh"
#include "DEG_depsgraph_query.hh"

namespace blender::bke {

/**
 * Validate all meshes being modified, input and output.
 * This is slow (even for debug mode), enable manually when investigating bugs.
 *
 * \note Validating the input as well as the output can be useful
 * to rule out corrupt input.
 */
// #define USE_MODIFIER_VALIDATE

#ifdef USE_MODIFIER_VALIDATE
#  define ASSERT_IS_VALID_MESH_INPUT(mesh) (BLI_assert(mesh_is_valid(*mesh)))
#  define ASSERT_IS_VALID_MESH_OUTPUT(mesh) \
    (BLI_assert((mesh == nullptr) || (mesh_is_valid(*mesh))))
#else
#  define ASSERT_IS_VALID_MESH_INPUT(mesh) \
    { \
      (void)mesh; \
    };
#  define ASSERT_IS_VALID_MESH_OUTPUT(mesh) \
    { \
      (void)mesh; \
    };

#endif

static void mesh_init_origspace(Mesh &mesh);

static void mesh_set_only_copy(Mesh *mesh, const CustomData_MeshMasks *mask)
{
  CustomData_set_only_copy(&mesh->vert_data, mask->vmask);
  CustomData_set_only_copy(&mesh->edge_data, mask->emask);
  CustomData_set_only_copy(&mesh->fdata_legacy, mask->fmask);
  /* this wasn't in 2.63 and is disabled for 2.64 because it gives problems with
   * weight paint mode when there are modifiers applied, needs further investigation,
   * see replies to r50969, Campbell */
#if 0
  CustomData_set_only_copy(&mesh->ldata, mask->lmask);
  CustomData_set_only_copy(&mesh->pdata, mask->pmask);
#endif
}

/* orco custom data layer */
static Span<float3> get_orco_coords(const Object &ob,
                                    BMesh *bm,
                                    eCustomDataType layer_type,
                                    Array<float3> &storage)
{
  if (layer_type == CD_ORCO) {

    if (bm) {
      storage = BM_mesh_vert_coords_alloc(bm);
      return storage;
    }
    storage = BKE_mesh_orco_verts_get(&ob);
    return storage;
  }
  if (layer_type == CD_CLOTH_ORCO) {
    /* apply shape key for cloth, this should really be solved
     * by a more flexible customdata system, but not simple */
    if (!bm) {
      const ClothModifierData *clmd = reinterpret_cast<const ClothModifierData *>(
          BKE_modifiers_findby_type(&ob, eModifierType_Cloth));
      if (clmd && clmd->sim_parms->shapekey_rest) {
        const KeyBlock *kb = BKE_keyblock_find_by_index(
            BKE_key_from_object(const_cast<Object *>(&ob)), clmd->sim_parms->shapekey_rest);

        if (kb && kb->data) {
          return {static_cast<const float3 *>(kb->data), kb->totelem};
        }
      }
    }

    return {};
  }

  return {};
}

static Mesh *create_orco_mesh(const Object &ob, const Mesh &mesh, BMesh *bm, eCustomDataType layer)
{
  Mesh *orco_mesh;
  if (bm) {
    orco_mesh = BKE_mesh_from_bmesh_for_eval_nomain(bm, nullptr, &mesh);
    BKE_mesh_ensure_default_orig_index_customdata(orco_mesh);
  }
  else {
    orco_mesh = BKE_mesh_copy_for_eval(mesh);
  }

  Array<float3> storage;
  const Span<float3> orco = get_orco_coords(ob, bm, layer, storage);

  if (!orco.is_empty()) {
    orco_mesh->vert_positions_for_write().copy_from(orco);
    orco_mesh->tag_positions_changed();
  }

  return orco_mesh;
}

static MutableSpan<float3> orco_coord_layer_ensure(Mesh &mesh, const eCustomDataType layer)
{
  void *data = CustomData_get_layer_for_write(&mesh.vert_data, layer, mesh.verts_num);
  if (!data) {
    data = CustomData_add_layer(&mesh.vert_data, layer, CD_CONSTRUCT, mesh.verts_num);
  }
  return MutableSpan(reinterpret_cast<float3 *>(data), mesh.verts_num);
}

static void add_orco_mesh(
    Object &ob, BMesh *bm, Mesh &mesh, const Mesh *mesh_orco, const eCustomDataType layer)
{
  const int totvert = mesh.verts_num;

  MutableSpan<float3> layer_orco;
  if (mesh_orco) {
    layer_orco = orco_coord_layer_ensure(mesh, layer);

    if (mesh_orco->verts_num == totvert) {
      layer_orco.copy_from(mesh_orco->vert_positions());
    }
    else {
      layer_orco.copy_from(mesh.vert_positions());
    }
  }
  else {
    /* TODO(@sybren): `totvert` should potentially change here, as `ob->data`
     * or `em` may have a different number of vertices than the evaluated `mesh`. */
    Array<float3> storage;
    const Span<float3> orco = get_orco_coords(ob, bm, layer, storage);
    if (!orco.is_empty()) {
      layer_orco = orco_coord_layer_ensure(mesh, layer);
      layer_orco.copy_from(orco);
    }
  }

  if (!layer_orco.is_empty()) {
    if (layer == CD_ORCO) {
      BKE_mesh_orco_verts_transform(id_cast<Mesh *>(ob.data), layer_orco, false);
    }
  }
}

/* -------------------------------------------------------------------- */
/* Fork: cache of undeformed ("orco") coordinates (option `orco_subsurf_cache`).
 *
 * When a later modifier asks for undeformed coordinates (particle systems always do), every
 * constructive modifier is evaluated a second time on an undeformed copy of the mesh, only to
 * get the positions of that copy. For a Subdivision Surface modifier those positions depend on
 * the topology, the undeformed positions, the creases, the UV maps and the modifier settings,
 * none of which change while a character is posed or animated. So the positions are kept on the
 * object and reused for as long as all of those inputs are the very same arrays and settings.
 *
 * UV maps are part of it because the subdivision structure is built from them as well: after UV
 * values are edited the structure is built again, and the positions it then gives can differ
 * from the earlier ones in the last digit.
 *
 * Only Subdivision Surface is handled. Any other constructive modifier on the undeformed copy
 * makes the stack use the stock code. */

namespace fork_orco {

struct KeyArray {
  const ImplicitSharingInfo *info = nullptr;
  int64_t version = 0;
  friend bool operator==(const KeyArray &a, const KeyArray &b) = default;
};

/** Everything a Subdivision Surface modifier needs to produce positions, besides the mesh. */
struct StageSignature {
  int modifier_type = 0;
  short levels = 0;
  short render_levels = 0;
  short quality = 0;
  short flags = 0;
  short uv_smooth = 0;
  short boundary_smooth = 0;
  short subdiv_type = 0;
  int scene_mode = 0;
  short simplify_subsurf = 0;
  short simplify_subsurf_render = 0;
  /* A Subdivision Surface modifier that is the last enabled modifier returns its input mesh
   * unchanged and subdivides later, so the positions of the stage are the coarse ones then.
   * Which modifier is last depends on the mode the modifier checks, which depends on whether
   * the mesh has edit-mesh data: all three are recorded. */
  bool is_last_enabled = false;
  bool is_last_enabled_editmode = false;
  bool has_edit_mesh = false;
  friend bool operator==(const StageSignature &a, const StageSignature &b) = default;
};

struct Stage {
  StageSignature signature;
  /** Positions of the undeformed copy after this modifier. */
  Array<float3> positions;
};

struct Key {
  /* Edge vertices, corner vertices, corner edges, face offsets, vertex creases, edge creases,
   * undeformed positions. Creases may be absent (null info). */
  KeyArray arrays[7];
  /** One entry per UV map, in the order of the mesh. */
  Vector<KeyArray> uv_maps;
  int verts_num = 0;
  int edges_num = 0;
  int faces_num = 0;
  int corners_num = 0;
  int orco_source_verts_num = 0;
  friend bool operator==(const Key &a, const Key &b) = default;
};

struct Cache {
  Key key;
  Vector<Stage> stages;

  Cache(const Key &key) : key(key)
  {
    for (const KeyArray &array : key.arrays) {
      if (array.info) {
        array.info->add_weak_user();
      }
    }
    for (const KeyArray &array : key.uv_maps) {
      array.info->add_weak_user();
    }
  }

  ~Cache()
  {
    for (const KeyArray &array : key.arrays) {
      if (array.info) {
        array.info->remove_weak_user_and_delete_if_last();
      }
    }
    for (const KeyArray &array : key.uv_maps) {
      array.info->remove_weak_user_and_delete_if_last();
    }
  }
};

/** \return false when an attribute exists but cannot be identified, so nothing can be cached. */
static bool key_array_from_attribute(const Mesh &mesh,
                                     const StringRef name,
                                     const bool is_required,
                                     KeyArray &r_array)
{
  const bke::GAttributeReader attribute = mesh.attributes().lookup(name);
  if (!attribute) {
    r_array = {};
    return !is_required;
  }
  if (attribute.sharing_info == nullptr) {
    return false;
  }
  r_array = {attribute.sharing_info, attribute.sharing_info->version()};
  return true;
}

static std::optional<Key> key_for_object(const Object &ob, const Mesh &mesh_input)
{
  const Mesh *mesh = id_cast<const Mesh *>(ob.data);
  if (mesh != &mesh_input) {
    return std::nullopt;
  }
  const Mesh *orco_source = mesh->texcomesh ? mesh->texcomesh : mesh;
  Key key;
  if (!key_array_from_attribute(mesh_input, ".edge_verts", true, key.arrays[0]) ||
      !key_array_from_attribute(mesh_input, ".corner_vert", true, key.arrays[1]) ||
      !key_array_from_attribute(mesh_input, ".corner_edge", true, key.arrays[2]) ||
      !key_array_from_attribute(mesh_input, "crease_vert", false, key.arrays[4]) ||
      !key_array_from_attribute(mesh_input, "crease_edge", false, key.arrays[5]) ||
      !key_array_from_attribute(*orco_source, "position", true, key.arrays[6]))
  {
    return std::nullopt;
  }
  const ImplicitSharingInfo *face_offsets_info = mesh_input.runtime->face_offsets_sharing_info;
  if (face_offsets_info == nullptr) {
    return std::nullopt;
  }
  key.arrays[3] = {face_offsets_info, face_offsets_info->version()};
  for (const StringRefNull name : mesh_input.uv_map_names()) {
    KeyArray uv_map;
    if (!key_array_from_attribute(mesh_input, name, true, uv_map)) {
      return std::nullopt;
    }
    key.uv_maps.append(uv_map);
  }
  key.verts_num = mesh_input.verts_num;
  key.edges_num = mesh_input.edges_num;
  key.faces_num = mesh_input.faces_num;
  key.corners_num = mesh_input.corners_num;
  key.orco_source_verts_num = orco_source->verts_num;
  return key;
}

/** \return nothing when the modifier is not one whose undeformed result can be cached. */
static bool is_last_enabled_modifier(const Scene &scene,
                                     const Object &ob,
                                     const ModifierData *md,
                                     const int required_mode)
{
  /* The same search as in the Subdivision Surface modifier. */
  const ModifierData *last = ob.modifiers.last();
  while (last && !BKE_modifier_is_enabled(&scene, const_cast<ModifierData *>(last), required_mode))
  {
    last = last->prev;
  }
  return last == md;
}

static std::optional<StageSignature> stage_signature(const Scene &scene,
                                                     const Object &ob,
                                                     const Mesh &mesh_input,
                                                     const bool use_render,
                                                     const ModifierData *md)
{
  StageSignature signature;
  signature.modifier_type = md->type;
  if (ELEM(md->type,
           eModifierType_WeightVGEdit,
           eModifierType_WeightVGMix,
           eModifierType_WeightVGProximity))
  {
    /* These only change vertex weights, never positions, topology or creases. Subdivision
     * positions do not depend on vertex weights, so the stage keeps the positions as they are.
     * Other attribute-only modifiers are not accepted: Data Transfer, for example, can change
     * creases, which do affect subdivision. */
    return signature;
  }
  if (md->type != eModifierType_Subsurf) {
    return std::nullopt;
  }
  const SubsurfModifierData *smd = reinterpret_cast<const SubsurfModifierData *>(md);
  signature.levels = smd->levels;
  signature.render_levels = smd->renderLevels;
  signature.quality = smd->quality;
  signature.flags = smd->flags;
  signature.uv_smooth = smd->uv_smooth;
  signature.boundary_smooth = smd->boundary_smooth;
  signature.subdiv_type = smd->subdivType;
  signature.scene_mode = scene.r.mode;
  signature.simplify_subsurf = scene.r.simplify_subsurf;
  signature.simplify_subsurf_render = scene.r.simplify_subsurf_render;
  const int mode = use_render ? eModifierMode_Render : eModifierMode_Realtime;
  signature.is_last_enabled = is_last_enabled_modifier(scene, ob, md, mode);
  signature.is_last_enabled_editmode = is_last_enabled_modifier(
      scene, ob, md, use_render ? mode : (mode | eModifierMode_Editmode));
  signature.has_edit_mesh = mesh_input.runtime->edit_mesh != nullptr;
  return signature;
}

/** Same as #add_orco_mesh with an undeformed mesh, given only that mesh's positions. */
static void add_orco_positions(Object &ob,
                               Mesh &mesh,
                               const Span<float3> orco_mesh_positions,
                               const eCustomDataType layer = CD_ORCO)
{
  MutableSpan<float3> layer_orco = orco_coord_layer_ensure(mesh, layer);
  if (orco_mesh_positions.size() == mesh.verts_num) {
    layer_orco.copy_from(orco_mesh_positions);
  }
  else {
    layer_orco.copy_from(mesh.vert_positions());
  }
  if (!layer_orco.is_empty() && layer == CD_ORCO) {
    BKE_mesh_orco_verts_transform(id_cast<Mesh *>(ob.data), layer_orco, false);
  }
}

/**
 * Diagnostics: with the environment variable `BLENDER_FORK_ORCO_LOG` set to a file name, one
 * line is appended per mesh update that asked for undeformed coordinates or touched the cache.
 */
static FILE *log_file()
{
  static FILE *file = []() -> FILE * {
    const char *path = BLI_getenv("BLENDER_FORK_ORCO_LOG");
    return (path && path[0]) ? BLI_fopen(path, "a") : nullptr;
  }();
  return file;
}

static void log_update(const Object &ob,
                       const bool final_wants_orco,
                       const bool cache_was_valid,
                       const int stages_used,
                       const int stages_recorded,
                       const int64_t kept_positions,
                       const int final_verts)
{
  FILE *file = log_file();
  if (file == nullptr) {
    return;
  }
  static std::mutex mutex;
  std::lock_guard lock(mutex);
  fprintf(file,
          "%s final_wants_orco=%d cache_valid=%d stages_used=%d stages_recorded=%d "
          "kept_positions=%lld final_verts=%d\n",
          ob.id.name + 2,
          int(final_wants_orco),
          int(cache_was_valid),
          stages_used,
          stages_recorded,
          (long long)kept_positions,
          final_verts);
  fflush(file);
}

}  // namespace fork_orco

/**
 * Modifies the given mesh and geometry set. The mesh is not passed as part of the mesh component
 * in the \a geometry_set input, it is only passed in \a input_mesh and returned in the return
 * value.
 *
 * The purpose of the geometry set is to store all geometry components that are generated
 * by modifiers to allow outputting non-mesh data from modifiers.
 */
static void modifier_modify_mesh_and_geometry_set(ModifierData *md,
                                                  const ModifierEvalContext &mectx,
                                                  const Mesh &input_mesh,
                                                  GeometrySet &geometry_set)
{
  const ModifierTypeInfo *mti = BKE_modifier_get_info(md->type);
  if (mti->modify_geometry_set) {
    if (const Mesh *mesh = geometry_set.get_mesh()) {
      if (mesh->runtime->wrapper_type != ME_WRAPPER_TYPE_MDATA) {
        Mesh *mesh_mut = geometry_set.get_mesh_for_write();
        /* For performance reasons, this should be called by the modifier and/or
         * nodes themselves at some point. */
        BKE_mesh_wrapper_ensure_mdata(mesh_mut);
      }
      ASSERT_IS_VALID_MESH_INPUT(geometry_set.get_mesh());
    }
    mti->modify_geometry_set(md, &mectx, &geometry_set);
    if (const Mesh *mesh = geometry_set.get_mesh()) {
      ASSERT_IS_VALID_MESH_OUTPUT(mesh);
    }
  }
  else {
    if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
      ASSERT_IS_VALID_MESH_INPUT(mesh);
      Mesh *result = BKE_modifier_modify_mesh(md, &mectx, mesh);
      ASSERT_IS_VALID_MESH_OUTPUT(result);
      geometry_set.replace_mesh(result);
    }
  }

  if (!geometry_set.has_mesh()) {
    Mesh *mesh = BKE_mesh_new_nomain(0, 0, 0, 0);
    BKE_mesh_copy_parameters_for_eval(mesh, &input_mesh);
    geometry_set.replace_mesh(mesh);
  }
}

static void set_rest_position(Mesh &mesh)
{
  MutableAttributeAccessor attributes = mesh.attributes_for_write();
  const AttributeReader positions = attributes.lookup<float3>("position");
  attributes.remove("rest_position");
  if (positions) {
    if (positions.sharing_info && positions.varray.is_span()) {
      attributes.add<float3>("rest_position",
                             AttrDomain::Point,
                             AttributeInitShared(positions.varray.get_internal_span().data(),
                                                 *positions.sharing_info));
    }
    else {
      attributes.add<float3>(
          "rest_position", AttrDomain::Point, AttributeInitVArray(positions.varray));
    }
  }
}

static MeshEditHints &geometry_mesh_edit_hints_ensure(GeometrySet &geometry)
{
  auto &edit_data = geometry.get_component_for_write<GeometryComponentEditData>();
  if (!edit_data.mesh_edit_hints_) {
    edit_data.mesh_edit_hints_ = std::make_unique<MeshEditHints>();
  }
  return *edit_data.mesh_edit_hints_;
}

static void mesh_eval_assign_key(GeometrySet &geometry, Key *key)
{
  BLI_assert(DEG_is_evaluated_id(&key->id));
  if (const Mesh *mesh = geometry.get_mesh(); mesh && mesh->key != key) {
    geometry.get_mesh_for_write()->key = key;
  }
}

/** Fork: true while #mesh_data_update runs on this thread, see #mesh_calc_modifiers. */
static thread_local bool fork_in_depsgraph_mesh_update = false;

/** Fork: see #fork_mesh_modifier_stack_token. */
static thread_local uint64_t fork_stack_token = 0;
static std::atomic<uint64_t> fork_stack_token_counter = 0;

uint64_t fork_mesh_modifier_stack_token()
{
  return fork_stack_token;
}

struct ForkStackTokenScope {
  uint64_t previous;
  ForkStackTokenScope() : previous(fork_stack_token)
  {
    fork_stack_token = fork_in_depsgraph_mesh_update ? ++fork_stack_token_counter : 0;
  }
  ~ForkStackTokenScope()
  {
    fork_stack_token = previous;
  }
};

static GeometrySet mesh_calc_modifiers(Depsgraph &depsgraph,
                                       const Scene &scene,
                                       Object &ob,
                                       const bool use_deform,
                                       const bool need_mapping,
                                       const CustomData_MeshMasks &dataMask,
                                       const bool use_cache)
{
  const ForkStackTokenScope fork_stack_token_scope;

  /* Add the deform mesh to the geometry set after evaluating all modifiers in case
   * it's removed. */
  GeometryComponentPtr mesh_deform;
  const Mesh &mesh_input = *id_cast<const Mesh *>(ob.data);
  /* Fork: see the use below. Only during dependency graph evaluation, where the input mesh is
   * the one the dependency graph owns for this object. */
  const bool fork_share_idprops_with_input = fork_in_depsgraph_mesh_update &&
                                             (mesh_input.id.tag & ID_TAG_COPIED_ON_EVAL) &&
                                             (mesh_input.id.properties ||
                                              mesh_input.id.system_properties) &&
                                             fork::option_enabled(
                                                 fork::Option::EvalMeshShareIdProps);

  GeometrySet geometry_set = GeometrySet::from_mesh(const_cast<Mesh *>(&mesh_input),
                                                    GeometryOwnershipType::ReadOnly);

  /* Mesh with constructive modifiers but no deformation applied. Tracked
   * along with final mesh if undeformed / orco coordinates are requested
   * for texturing. */
  Mesh *mesh_orco = nullptr;
  Mesh *mesh_orco_cloth = nullptr;

  /* Modifier evaluation modes. */
  const bool use_render = (DEG_get_mode(&depsgraph) == DAG_EVAL_RENDER);

  /* Fork: undeformed coordinates cache, see #fork_orco. Either an existing cache is being
   * matched stage by stage (`fork_orco_hit`), or a new one is being recorded. */
  std::shared_ptr<const fork_orco::Cache> fork_orco_hit;
  std::shared_ptr<fork_orco::Cache> fork_orco_new;
  int fork_orco_stage = 0;
  struct ForkOrcoReplay {
    ModifierData *md;
    CustomData_MeshMasks masks;
  };
  Vector<ForkOrcoReplay> fork_orco_replay;
  if (fork_in_depsgraph_mesh_update && !use_render &&
      fork::option_enabled(fork::Option::OrcoSubsurfCache))
  {
    if (const std::optional<fork_orco::Key> key = fork_orco::key_for_object(ob, mesh_input)) {
      const std::shared_ptr<const fork_orco::Cache> existing =
          std::static_pointer_cast<const fork_orco::Cache>(ob.runtime->fork_orco_cache);
      if (existing && existing->key == *key) {
        fork_orco_hit = existing;
      }
      else {
        fork_orco_new = std::make_shared<fork_orco::Cache>(*key);
      }
    }
  }
  /* Positions of the undeformed copy after the last matched stage, when using the cache. */
  auto fork_orco_cached_positions = [&]() -> const Array<float3> * {
    if (fork_orco_hit && fork_orco_stage > 0) {
      return &fork_orco_hit->stages[fork_orco_stage - 1].positions;
    }
    return nullptr;
  };
  const int required_mode = use_render ? eModifierMode_Render : eModifierMode_Realtime;

  /* Sculpt can skip certain modifiers. */
  const bool has_multires = BKE_sculpt_multires_active(&scene, &ob) != nullptr;
  bool multires_applied = false;
  const bool sculpt_mode = ob.mode & OB_MODE_SCULPT && ob.runtime->sculpt_session && !use_render;
  const bool sculpt_dyntopo = (sculpt_mode && ob.runtime->sculpt_session->bm) && !use_render;

  /* Modifier evaluation contexts for different types of modifiers. */
  ModifierApplyFlag apply_render = use_render ? MOD_APPLY_RENDER : ModifierApplyFlag(0);
  ModifierApplyFlag apply_cache = use_cache ? MOD_APPLY_USECACHE : ModifierApplyFlag(0);
  const ModifierEvalContext mectx = {&depsgraph, &ob, apply_render | apply_cache};
  const ModifierEvalContext mectx_orco = {&depsgraph, &ob, apply_render | MOD_APPLY_ORCO};

  /* Get effective list of modifiers to execute. Some effects like shape keys
   * are added as virtual modifiers before the user created modifiers. */
  VirtualModifierData virtual_modifier_data;
  ModifierData *firstmd = BKE_modifiers_get_virtual_modifierlist(&ob, &virtual_modifier_data);
  ModifierData *md = firstmd;

  /* Compute accumulated datamasks needed by each modifier. It helps to do
   * this fine grained so that for example vertex groups are preserved up to
   * an armature modifier, but not through a following subsurf modifier where
   * subdividing them is expensive. */
  CustomData_MeshMasks final_datamask = dataMask;
  CDMaskLink *datamasks = BKE_modifier_calc_data_masks(&scene, md, &final_datamask, required_mode);
  CDMaskLink *md_datamask = datamasks;
  /* XXX Always copying POLYINDEX, else tessellated data are no more valid! */
  CustomData_MeshMasks append_mask = CD_MASK_BAREMESH_ORIGINDEX;

  /* Clear errors before evaluation. */
  BKE_modifiers_clear_errors(&ob);

  if (ob.modifier_flag & OB_MODIFIER_FLAG_ADD_REST_POSITION) {
    if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
      set_rest_position(*mesh);
    }
  }

  /* Apply all leading deform modifiers. */
  if (use_deform) {
    for (; md; md = md->next, md_datamask = md_datamask->next) {
      const ModifierTypeInfo *mti = BKE_modifier_get_info(md->type);

      if (!BKE_modifier_is_enabled(&scene, md, required_mode)) {
        continue;
      }

      if (mti->type == ModifierTypeType::OnlyDeform && !sculpt_dyntopo) {
        ScopedModifierTimer modifier_timer{*md};
        if (fork_share_idprops_with_input && geometry_set.get_mesh() == &mesh_input) {
          /* Fork: the first modifier that changes the mesh makes a copy of the input mesh. The
           * stock code duplicates all custom properties of the input for it, on every
           * evaluation. Importers store thousands of them on meshes (for example morph and file
           * lists), so this copy and its later release can cost more than the modifiers. Let
           * the copy point at the properties of the input instead. This is safe here because
           * the input is the mesh the dependency graph owns for this object, which stays alive
           * for as long as the evaluated result exists. */
          Mesh *mesh_copy = reinterpret_cast<Mesh *>(
              BKE_id_copy_ex(nullptr,
                             &mesh_input.id,
                             nullptr,
                             LIB_ID_COPY_LOCALIZE | LIB_ID_COPY_FORK_SHARE_IDPROPS));
          mesh_copy->runtime->fork_idprops_borrowed = true;
          geometry_set.replace_mesh(mesh_copy, GeometryOwnershipType::Owned);
        }
        if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
          if (mti->required_data_mask) {
            CustomData_MeshMasks mask{};
            mti->required_data_mask(md, &mask);
            if (mask.vmask & CD_MASK_ORCO) {
              add_orco_mesh(ob, nullptr, *mesh, nullptr, CD_ORCO);
            }
          }

          BKE_modifier_deform_verts(md, &mectx, mesh, mesh->vert_positions_for_write());
        }
      }
      else {
        break;
      }
    }

    /* Result of all leading deforming modifiers is cached for
     * places that wish to use the original mesh but with deformed
     * coordinates (like vertex paint). */
    mesh_deform = geometry_set.get_component_ptr(GeometryComponent::Type::Mesh);
  }

  /* Apply all remaining constructive and deforming modifiers. */
  bool have_non_onlydeform_modifiers_applied = false;
  for (; md; md = md->next, md_datamask = md_datamask->next) {
    const ModifierTypeInfo *mti = BKE_modifier_get_info(md->type);

    if (!BKE_modifier_is_enabled(&scene, md, required_mode)) {
      continue;
    }

    if (mti->type == ModifierTypeType::OnlyDeform && !use_deform) {
      continue;
    }

    if ((mti->flags & eModifierTypeFlag_RequiresOriginalData) &&
        have_non_onlydeform_modifiers_applied)
    {
      BKE_modifier_set_error(&ob, md, "Modifier requires original data, bad stack position");
      continue;
    }

    if (sculpt_mode && (!has_multires || multires_applied || sculpt_dyntopo)) {
      bool unsupported = false;

      if (md->type == eModifierType_Multires &&
          (reinterpret_cast<MultiresModifierData *>(md))->sculptlvl == 0)
      {
        /* If multires is on level 0 skip it silently without warning message. */
        if (!sculpt_dyntopo) {
          continue;
        }
      }

      if (sculpt_dyntopo) {
        unsupported = true;
      }

      /* While rare, it's possible for a sculpt object to be loaded into a scene
       * that doesn't have sculpt tool-settings initialized, see #159457. */
      if (Sculpt *sculpt = scene.toolsettings->sculpt) {
        if (sculpt->flags & SCULPT_ONLY_DEFORM) {
          unsupported |= (mti->type != ModifierTypeType::OnlyDeform);
        }
      }

      unsupported |= multires_applied;

      if (unsupported) {
        if (sculpt_dyntopo) {
          BKE_modifier_set_error(&ob, md, "Not supported in dyntopo");
        }
        else {
          BKE_modifier_set_error(&ob, md, "Not supported in sculpt mode");
        }
        continue;
      }
    }

    if (need_mapping && !BKE_modifier_supports_mapping(md)) {
      continue;
    }

    ScopedModifierTimer modifier_timer{*md};

    /* Add orco mesh as layer if needed by this modifier. */
    if ((mesh_orco || fork_orco_cached_positions()) && mti->required_data_mask) {
      if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
        CustomData_MeshMasks mask = {0};
        mti->required_data_mask(md, &mask);
        if (mask.vmask & CD_MASK_ORCO) {
          if (const Array<float3> *cached_positions = fork_orco_cached_positions()) {
            fork_orco::add_orco_positions(ob, *mesh, *cached_positions);
          }
          else {
            add_orco_mesh(ob, nullptr, *mesh, mesh_orco, CD_ORCO);
          }
        }
      }
    }

    if (mti->type == ModifierTypeType::OnlyDeform) {
      if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
        ASSERT_IS_VALID_MESH_INPUT(mesh);
        BKE_modifier_deform_verts(md, &mectx, mesh, mesh->vert_positions_for_write());
        ASSERT_IS_VALID_MESH_OUTPUT(mesh);
      }
    }
    else {
      bool check_for_needs_mapping = false;
      if (have_non_onlydeform_modifiers_applied == false) {
        check_for_needs_mapping = true;
      }
      have_non_onlydeform_modifiers_applied = true;

      /* determine which data layers are needed by following modifiers */
      CustomData_MeshMasks nextmask = md_datamask->next ? md_datamask->next->mask : final_datamask;

      if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
        if (check_for_needs_mapping) {
          /* Initialize original indices the first time we evaluate a
           * constructive modifier. Modifiers will then do mapping mostly
           * automatic by copying them through CustomData_copy_data along
           * with other data.
           *
           * These are created when either requested by evaluation, or if
           * following modifiers requested them. */
          if (need_mapping ||
              ((nextmask.vmask | nextmask.emask | nextmask.pmask) & CD_MASK_ORIGINDEX))
          {
            /* Not worth parallelizing this,
             * gives less than 0.1% overall speedup in best of best cases... */
            array_utils::fill_index_range<int>(
                {static_cast<int *>(CustomData_add_layer(
                     &mesh->vert_data, CD_ORIGINDEX, CD_CONSTRUCT, mesh->verts_num)),
                 mesh->verts_num});
            array_utils::fill_index_range<int>(
                {static_cast<int *>(CustomData_add_layer(
                     &mesh->edge_data, CD_ORIGINDEX, CD_CONSTRUCT, mesh->edges_num)),
                 mesh->edges_num});
            array_utils::fill_index_range<int>(
                {static_cast<int *>(CustomData_add_layer(
                     &mesh->face_data, CD_ORIGINDEX, CD_CONSTRUCT, mesh->faces_num)),
                 mesh->faces_num});
          }
        }

        /* set the Mesh to only copy needed data */
        CustomData_MeshMasks mask = md_datamask->mask;
        /* needMapping check here fixes bug #28112, otherwise it's
         * possible that it won't be copied */
        CustomData_MeshMasks_update(&mask, &append_mask);
        if (need_mapping) {
          mask.vmask |= CD_MASK_ORIGINDEX;
          mask.emask |= CD_MASK_ORIGINDEX;
          mask.pmask |= CD_MASK_ORIGINDEX;
        }
        mesh_set_only_copy(mesh, &mask);

        /* add cloth rest shape key if needed */
        if (mask.vmask & CD_MASK_CLOTH_ORCO) {
          /* Fork: with the undeformed copy taken from the cache there is no `mesh_orco`. Fill
           * the layer from the cached positions, as the stock code does from `mesh_orco`. */
          if (const Array<float3> *cached_positions = fork_orco_cached_positions()) {
            fork_orco::add_orco_positions(ob, *mesh, *cached_positions, CD_CLOTH_ORCO);
          }
          else {
            add_orco_mesh(ob, nullptr, *mesh, mesh_orco, CD_CLOTH_ORCO);
          }
        }

        /* add an origspace layer if needed */
        if ((md_datamask->mask.lmask) & CD_MASK_ORIGSPACE_MLOOP) {
          if (!CustomData_has_layer(&mesh->corner_data, CD_ORIGSPACE_MLOOP)) {
            CustomData_add_layer(
                &mesh->corner_data, CD_ORIGSPACE_MLOOP, CD_SET_DEFAULT, mesh->corners_num);
            mesh_init_origspace(*mesh);
          }
        }
      }

      modifier_modify_mesh_and_geometry_set(md, mectx, mesh_input, geometry_set);

      /* create an orco mesh in parallel */
      if (nextmask.vmask & CD_MASK_ORCO) {
        nextmask.vmask &= ~CD_MASK_ORCO;
        CustomData_MeshMasks temp_cddata_masks = {0};
        temp_cddata_masks.vmask = CD_MASK_ORIGINDEX;
        temp_cddata_masks.emask = CD_MASK_ORIGINDEX;
        temp_cddata_masks.fmask = CD_MASK_ORIGINDEX;
        temp_cddata_masks.pmask = CD_MASK_ORIGINDEX;

        if (mti->required_data_mask != nullptr) {
          mti->required_data_mask(md, &temp_cddata_masks);
        }
        CustomData_MeshMasks_update(&temp_cddata_masks, &nextmask);

        /* Fork: when the cached result of this stage is still valid, the undeformed copy does
         * not have to be evaluated. See #fork_orco. */
        bool fork_orco_stage_from_cache = false;
        if (fork_orco_hit) {
          const std::optional<fork_orco::StageSignature> signature = fork_orco::stage_signature(
              scene, ob, mesh_input, use_render, md);
          if (signature && fork_orco_stage < fork_orco_hit->stages.size() &&
              fork_orco_hit->stages[fork_orco_stage].signature == *signature)
          {
            fork_orco_replay.append({md, temp_cddata_masks});
            fork_orco_stage++;
            fork_orco_stage_from_cache = true;
          }
          else {
            /* The stack differs from the cached one. Build the undeformed copy the way the stock
             * code would have by now, and continue with the stock code. */
            BLI_assert(mesh_orco == nullptr);
            mesh_orco = create_orco_mesh(ob, mesh_input, nullptr, CD_ORCO);
            for (const ForkOrcoReplay &replay : fork_orco_replay) {
              CustomData_MeshMasks replay_masks = replay.masks;
              mesh_set_only_copy(mesh_orco, &replay_masks);
              Mesh *mesh_next = BKE_modifier_modify_mesh(replay.md, &mectx_orco, mesh_orco);
              if (mesh_next) {
                if (mesh_orco != mesh_next) {
                  BKE_id_free(nullptr, mesh_orco);
                }
                mesh_orco = mesh_next;
              }
            }
            fork_orco_hit.reset();
            fork_orco_stage = 0;
            ob.runtime->fork_orco_cache.reset();
          }
        }

        if (!fork_orco_stage_from_cache) {
          if (!mesh_orco) {
            mesh_orco = create_orco_mesh(ob, mesh_input, nullptr, CD_ORCO);
          }
          mesh_set_only_copy(mesh_orco, &temp_cddata_masks);

          ASSERT_IS_VALID_MESH_INPUT(mesh_orco);
          Mesh *mesh_next = BKE_modifier_modify_mesh(md, &mectx_orco, mesh_orco);
          ASSERT_IS_VALID_MESH_OUTPUT(mesh_next);

          if (mesh_next) {
            /* if the modifier returned a new mesh, release the old one */
            if (mesh_orco != mesh_next) {
              BLI_assert(mesh_orco != &mesh_input);
              BKE_id_free(nullptr, mesh_orco);
            }

            mesh_orco = mesh_next;
          }

          if (fork_orco_new) {
            /* Fork: record this stage for the next evaluation. */
            const std::optional<fork_orco::StageSignature> signature =
                fork_orco::stage_signature(scene, ob, mesh_input, use_render, md);
            if (signature && mesh_next) {
              fork_orco_new->stages.append({*signature, Array<float3>(mesh_orco->vert_positions())});
            }
            else {
              fork_orco_new.reset();
            }
          }
        }
      }

      /* create cloth orco mesh in parallel */
      if (nextmask.vmask & CD_MASK_CLOTH_ORCO) {
        if (!mesh_orco_cloth) {
          mesh_orco_cloth = create_orco_mesh(ob, mesh_input, nullptr, CD_CLOTH_ORCO);
        }

        nextmask.vmask &= ~CD_MASK_CLOTH_ORCO;
        nextmask.vmask |= CD_MASK_ORIGINDEX;
        nextmask.emask |= CD_MASK_ORIGINDEX;
        nextmask.pmask |= CD_MASK_ORIGINDEX;
        mesh_set_only_copy(mesh_orco_cloth, &nextmask);

        ASSERT_IS_VALID_MESH_INPUT(mesh_orco_cloth);
        Mesh *mesh_next = BKE_modifier_modify_mesh(md, &mectx_orco, mesh_orco_cloth);
        ASSERT_IS_VALID_MESH_OUTPUT(mesh_next);

        if (mesh_next) {
          /* if the modifier returned a new mesh, release the old one */
          if (mesh_orco_cloth != mesh_next) {
            BLI_assert(mesh_orco != &mesh_input);
            BKE_id_free(nullptr, mesh_orco_cloth);
          }

          mesh_orco_cloth = mesh_next;
        }
      }

      if (const Mesh *mesh = geometry_set.get_mesh()) {
        if (mesh->runtime->deformed_only) {
          Mesh *mesh_mut = geometry_set.get_mesh_for_write();
          mesh_mut->runtime->deformed_only = false;
        }
      }
    }

    if (sculpt_mode && md->type == eModifierType_Multires) {
      multires_applied = true;
    }
  }

  if (mesh_deform) {
    MeshEditHints &edit_data = geometry_mesh_edit_hints_ensure(geometry_set);
    edit_data.mesh_deform = std::move(mesh_deform);
  }

  BLI_linklist_free(reinterpret_cast<LinkNode *>(datamasks), nullptr);

  for (md = firstmd; md; md = md->next) {
    BKE_modifier_free_temporary_data(md);
  }

  /* Add orco coordinates to final and deformed mesh if requested. */
  if (final_datamask.vmask & CD_MASK_ORCO) {
    /* No need in ORCO layer if the mesh was not deformed or modified: undeformed mesh in this case
     * matches input mesh. */
    if (geometry_set.get_mesh() != &mesh_input) {
      if (const Array<float3> *cached_positions = fork_orco_cached_positions()) {
        fork_orco::add_orco_positions(
            ob, *geometry_set.get_mesh_for_write(), *cached_positions);
      }
      else {
        add_orco_mesh(ob, nullptr, *geometry_set.get_mesh_for_write(), mesh_orco, CD_ORCO);
      }
    }

    if (geometry_set.has<GeometryComponentEditData>()) {
      auto &component = geometry_set.get_component_for_write<GeometryComponentEditData>();
      if (component.mesh_edit_hints_ && component.mesh_edit_hints_->mesh_deform) {
        auto &mesh_deform = static_cast<MeshComponent &>(
            component.mesh_edit_hints_->mesh_deform.ensure_mutable_inplace());
        add_orco_mesh(ob, nullptr, *mesh_deform.get_for_write(), nullptr, CD_ORCO);
      }
    }
  }

  if (fork_orco::log_file()) {
    const Array<float3> *kept = fork_orco_cached_positions();
    const Mesh *final_mesh = geometry_set.get_mesh();
    fork_orco::log_update(ob,
                          (final_datamask.vmask & CD_MASK_ORCO) != 0,
                          fork_orco_hit != nullptr,
                          fork_orco_hit ? fork_orco_stage : 0,
                          fork_orco_new ? int(fork_orco_new->stages.size()) : 0,
                          kept ? kept->size() : 0,
                          final_mesh ? final_mesh->verts_num : 0);
  }

  /* Fork: keep the recorded undeformed positions for the next evaluation. */
  if (fork_orco_new && !fork_orco_new->stages.is_empty()) {
    ob.runtime->fork_orco_cache = fork_orco_new;
  }

  if (mesh_orco) {
    BKE_id_free(nullptr, mesh_orco);
  }
  if (mesh_orco_cloth) {
    BKE_id_free(nullptr, mesh_orco_cloth);
  }

  /* Remove temporary data layer only needed for modifier evaluation.
   * Save some memory, and ensure GPU subdivision does not need to deal with this. */
  if (const Mesh *mesh = geometry_set.get_mesh()) {
    if (CustomData_has_layer(&mesh->vert_data, CD_CLOTH_ORCO)) {
      Mesh *mesh_mut = geometry_set.get_mesh_for_write();
      CustomData_free_layers(&mesh_mut->vert_data, CD_CLOTH_ORCO);
    }
  }

  return geometry_set;
}

bool editbmesh_modifier_is_enabled(const Scene *scene,
                                   const Object *ob,
                                   ModifierData *md,
                                   bool has_prev_mesh)
{
  const ModifierTypeInfo *mti = BKE_modifier_get_info(md->type);
  const int required_mode = eModifierMode_Realtime | eModifierMode_Editmode;

  if (!BKE_modifier_is_enabled(scene, md, required_mode)) {
    return false;
  }

  if ((mti->flags & eModifierTypeFlag_RequiresOriginalData) && has_prev_mesh) {
    BKE_modifier_set_error(ob, md, "Modifier requires original data, bad stack position");
    return false;
  }

  return true;
}

static MutableSpan<float3> mesh_wrapper_vert_coords_ensure_for_write(Mesh *mesh)
{
  switch (mesh->runtime->wrapper_type) {
    case ME_WRAPPER_TYPE_BMESH:
      if (mesh->runtime->edit_data->vert_positions.is_empty()) {
        mesh->runtime->edit_data->vert_positions = BM_mesh_vert_coords_alloc(
            BKE_editmesh_bmesh_get(mesh));
      }
      return mesh->runtime->edit_data->vert_positions;
    case ME_WRAPPER_TYPE_MDATA:
    case ME_WRAPPER_TYPE_SUBD:
      return mesh->vert_positions_for_write();
  }
  BLI_assert_unreachable();
  return {};
}

static GeometryComponentPtr cage_mesh_or_fallback(Object &ob,
                                                  const GeometrySet &geometry,
                                                  const Mesh &mesh_input,
                                                  const CustomData_MeshMasks &cd_mask_extra)
{
  const Mesh *mesh = geometry.get_mesh();
  /* NOTE(@ideasman42): Workaround for geometry-nodes where the cage mesh may not have
   * the mapping data needed to relate it back to the original elements,
   * causing problems with transform & selection. See: !160540.
   *
   * Detect this and replace the cage with a thin edit-mesh wrapper, so at least
   * the user sees an editable mesh (with no modifiers applied). Ideally it would be
   * possible to know which modifier index is guaranteed to produce a usable cage
   * instead of this place-holder. */
  if ((mesh != nullptr) && !BKE_editmesh_eval_orig_map_available(*mesh, &mesh_input) &&
      !(CustomData_has_layer(&mesh->vert_data, CD_ORIGINDEX) &&
        CustomData_has_layer(&mesh->edge_data, CD_ORIGINDEX) &&
        CustomData_has_layer(&mesh->face_data, CD_ORIGINDEX)))
  {
    /* This only occurs with node-groups, assert it doesn't happen with other modifiers. */
    BLI_assert(BKE_modifiers_findby_type(&ob, eModifierType_Nodes));
    UNUSED_VARS_NDEBUG(ob);

    Mesh *mesh_cage = BKE_mesh_wrapper_from_editmesh(
        mesh_input.runtime->edit_mesh, &cd_mask_extra, &mesh_input);

    /* A non-empty `positions` array is needed because #BKE_mesh_wrapper_vert_coords
     * is expected to be able to return vertex coordinates.
     * Otherwise crazy-space calculation crashes, see: #160540. */
    const BMesh *bm = BKE_editmesh_bmesh_get(&mesh_input);
    if (bm->totvert) {
      mesh_cage->runtime->edit_data->vert_positions = BM_mesh_vert_coords_alloc(bm);
    }
    return GeometryComponentPtr(new MeshComponent(mesh_cage));
  }
  return geometry.get_component_ptr(GeometryComponent::Type::Mesh);
}

static GeometrySet editbmesh_calc_modifiers(Depsgraph &depsgraph,
                                            const Scene &scene,
                                            Object &ob,
                                            const CustomData_MeshMasks &dataMask)
{
  const Mesh &mesh_input = *id_cast<const Mesh *>(ob.data);
  BMesh *bm = BKE_editmesh_bmesh_get_for_write(&ob);

  /* Mesh with constructive modifiers but no deformation applied. Tracked
   * along with final mesh if undeformed / orco coordinates are requested
   * for texturing. */
  Mesh *mesh_orco = nullptr;

  /* Modifier evaluation modes. */
  const int required_mode = eModifierMode_Realtime | eModifierMode_Editmode;

  const bool use_render = (DEG_get_mode(&depsgraph) == DAG_EVAL_RENDER);
  /* Modifier evaluation contexts for different types of modifiers. */
  ModifierApplyFlag apply_render = use_render ? MOD_APPLY_RENDER : ModifierApplyFlag(0);
  const ModifierEvalContext mectx = {&depsgraph, &ob, MOD_APPLY_USECACHE | apply_render};
  const ModifierEvalContext mectx_orco = {&depsgraph, &ob, MOD_APPLY_ORCO};

  /* Get effective list of modifiers to execute. Some effects like shape keys
   * are added as virtual modifiers before the user created modifiers. */
  VirtualModifierData virtual_modifier_data;
  ModifierData *md = BKE_modifiers_get_virtual_modifierlist(&ob, &virtual_modifier_data);

  /* Compute accumulated datamasks needed by each modifier. It helps to do
   * this fine grained so that for example vertex groups are preserved up to
   * an armature modifier, but not through a following subsurf modifier where
   * subdividing them is expensive. */
  CustomData_MeshMasks final_datamask = dataMask;
  CDMaskLink *datamasks = BKE_modifier_calc_data_masks(&scene, md, &final_datamask, required_mode);
  CDMaskLink *md_datamask = datamasks;
  CustomData_MeshMasks append_mask = CD_MASK_BAREMESH;

  GeometrySet geometry_set = GeometrySet::from_mesh(
      BKE_mesh_wrapper_from_editmesh(mesh_input.runtime->edit_mesh, &final_datamask, &mesh_input));

  int cageIndex = BKE_modifiers_get_cage_index(&scene, &ob, nullptr, true);

  /* Mesh before evaluation, to detect if a modifier replaces it (only use for comparison). */
  const Mesh *mesh_geometry_set_init = cageIndex == -1 ? geometry_set.get_mesh() : nullptr;

  /* Cage mesh, set by a cage modifier or from the final mesh below. */
  GeometryComponentPtr cage_mesh;

  /* The mesh from edit mode should not have any original index layers already, since those
   * are added during evaluation when necessary and are redundant on an original mesh. */
  BLI_assert(CustomData_get_layer(&bm->pdata, CD_ORIGINDEX) == nullptr &&
             CustomData_get_layer(&bm->edata, CD_ORIGINDEX) == nullptr &&
             CustomData_get_layer(&bm->pdata, CD_ORIGINDEX) == nullptr);

  /* Clear errors before evaluation. */
  BKE_modifiers_clear_errors(&ob);

  if (ob.modifier_flag & OB_MODIFIER_FLAG_ADD_REST_POSITION) {
    if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
      BKE_mesh_wrapper_ensure_mdata(mesh);
      set_rest_position(*mesh);
    }
  }

  bool non_deform_modifier_applied = false;
  bool deform_modifier_applied = false;
  for (int i = 0; md; i++, md = md->next, md_datamask = md_datamask->next) {
    const ModifierTypeInfo *mti = BKE_modifier_get_info(md->type);
    if (!editbmesh_modifier_is_enabled(&scene, &ob, md, non_deform_modifier_applied)) {
      continue;
    }

    ScopedModifierTimer modifier_timer{*md};

    /* Add an orco mesh as layer if needed by this modifier. */
    if (mesh_orco && mti->required_data_mask) {
      CustomData_MeshMasks mask = {0};
      mti->required_data_mask(md, &mask);
      if (mask.vmask & CD_MASK_ORCO) {
        if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
          add_orco_mesh(ob, bm, *mesh, mesh_orco, CD_ORCO);
        }
      }
    }

    if (mti->type == ModifierTypeType::OnlyDeform) {
      deform_modifier_applied = true;
      if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
        if (mti->deform_verts_EM) {
          BKE_modifier_deform_vertsEM(
              md, &mectx, mesh, mesh_wrapper_vert_coords_ensure_for_write(mesh));
          BKE_mesh_wrapper_tag_positions_changed(mesh);
        }
        else {
          BKE_mesh_wrapper_ensure_mdata(mesh);
          BKE_modifier_deform_verts(md, &mectx, mesh, mesh->vert_positions_for_write());
          mesh->tag_positions_changed();
        }
      }
    }
    else {
      non_deform_modifier_applied = true;

      /* create an orco derivedmesh in parallel */
      CustomData_MeshMasks mask = md_datamask->mask;
      if (mask.vmask & CD_MASK_ORCO) {
        if (!mesh_orco) {
          mesh_orco = create_orco_mesh(ob, mesh_input, bm, CD_ORCO);
        }

        mask.vmask &= ~CD_MASK_ORCO;
        mask.vmask |= CD_MASK_ORIGINDEX;
        mask.emask |= CD_MASK_ORIGINDEX;
        mask.pmask |= CD_MASK_ORIGINDEX;
        mesh_set_only_copy(mesh_orco, &mask);

        ASSERT_IS_VALID_MESH_INPUT(mesh_orco);
        Mesh *mesh_next = BKE_modifier_modify_mesh(md, &mectx_orco, mesh_orco);
        ASSERT_IS_VALID_MESH_OUTPUT(mesh_next);

        if (mesh_next) {
          /* if the modifier returned a new dm, release the old one */
          if (mesh_orco && mesh_orco != mesh_next) {
            BKE_id_free(nullptr, mesh_orco);
          }
          mesh_orco = mesh_next;
        }
      }

      /* set the DerivedMesh to only copy needed data */
      CustomData_MeshMasks_update(&mask, &append_mask);
      /* XXX WHAT? overwrites mask ??? */
      /* CD_MASK_ORCO may have been cleared above */
      mask = md_datamask->mask;
      mask.vmask |= CD_MASK_ORIGINDEX;
      mask.emask |= CD_MASK_ORIGINDEX;
      mask.pmask |= CD_MASK_ORIGINDEX;

      if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
        mesh_set_only_copy(mesh, &mask);

        if (mask.lmask & CD_MASK_ORIGSPACE_MLOOP) {
          if (!CustomData_has_layer(&mesh->corner_data, CD_ORIGSPACE_MLOOP)) {
            CustomData_add_layer(
                &mesh->corner_data, CD_ORIGSPACE_MLOOP, CD_SET_DEFAULT, mesh->corners_num);
            mesh_init_origspace(*mesh);
          }
        }

        mesh->runtime->deformed_only = false;
      }

      modifier_modify_mesh_and_geometry_set(md, mectx, mesh_input, geometry_set);
    }

    if (i == cageIndex) {
      if (Key *key = mesh_input.key) {
        mesh_eval_assign_key(geometry_set, key);
      }
      cage_mesh = cage_mesh_or_fallback(ob, geometry_set, mesh_input, final_datamask);
    }
  }

  BLI_linklist_free(reinterpret_cast<LinkNode *>(datamasks), nullptr);

  /* Add orco coordinates to final and deformed mesh if requested. */
  if (final_datamask.vmask & CD_MASK_ORCO) {
    /* FIXME(@ideasman42): avoid the need to convert to mesh data just to add an orco layer. */
    if (Mesh *mesh = geometry_set.get_mesh_for_write()) {
      BKE_mesh_wrapper_ensure_mdata(mesh);

      add_orco_mesh(ob, bm, *mesh, mesh_orco, CD_ORCO);
    }
  }

  if (mesh_orco) {
    BKE_id_free(nullptr, mesh_orco);
  }

  /* Assign the key before sharing the final mesh component with the cage. Writable access after
   * sharing can copy the BMesh wrapper without the required Edit Mode runtime state. */
  if (Key *key = mesh_input.key) {
    mesh_eval_assign_key(geometry_set, key);
  }

  /* In all likelihood, when `cageIndex == -1`. */
  if (!cage_mesh) {
    /* It's important to reuse the `geometry_set` mesh when not deformed
     * so the overlay engine sees these as the same mesh (pointer compassing is used).
     * Otherwise there are subtle artifacts from the mesh Z-fighting with itself, See: !161224. */
    if ((deform_modifier_applied == false) && (non_deform_modifier_applied == false) &&
        (mesh_geometry_set_init && mesh_geometry_set_init == geometry_set.get_mesh()))
    {
      cage_mesh = geometry_set.get_component_ptr(GeometryComponent::Type::Mesh);
    }
    else {
      cage_mesh = GeometryComponentPtr(new MeshComponent(BKE_mesh_wrapper_from_editmesh(
          mesh_input.runtime->edit_mesh, &final_datamask, &mesh_input)));
    }
  }

  MeshEditHints &edit_data = geometry_mesh_edit_hints_ensure(geometry_set);
  edit_data.mesh_cage = std::move(cage_mesh);

  return geometry_set;
}

static void mesh_build_extra_data(const Depsgraph &depsgraph,
                                  const Object &ob,
                                  const Mesh &mesh_eval)
{
  uint32_t eval_flags = DEG_get_eval_flags_for_id(&depsgraph, &ob.id);

  if (eval_flags & DAG_EVAL_NEED_SHRINKWRAP_BOUNDARY) {
    shrinkwrap::boundary_cache_ensure(mesh_eval);
  }
}

static void mesh_build_data(Depsgraph &depsgraph,
                            const Scene &scene,
                            Object &ob,
                            const CustomData_MeshMasks &dataMask,
                            const bool need_mapping)
{
  const Mesh &mesh_input = *id_cast<const Mesh *>(ob.data);
  GeometrySet geometry_set = mesh_calc_modifiers(
      depsgraph, scene, ob, true, need_mapping, dataMask, true);

  /* Make sure that drivers can target shapekey properties.
   * Note that this causes a potential inconsistency, as the shapekey may have a different topology
   * than the evaluated mesh. */
  if (Key *key = mesh_input.key) {
    mesh_eval_assign_key(geometry_set, key);
  }
  const Mesh *mesh_eval = geometry_set.get_mesh();

  BKE_object_eval_assign_data(&ob, &const_cast<ID &>(mesh_eval->id), false);
  ob.runtime->geometry_set_eval = new GeometrySet(std::move(geometry_set));
  ob.runtime->last_data_mask = dataMask;
  ob.runtime->last_need_mapping = need_mapping;

  if (BKE_object_use_sculptsession(ob.mode) && ob.runtime->sculpt_session) {
    if (DEG_is_active(&depsgraph)) {
      BKE_sculptsession_update_after_eval(&depsgraph, &ob);
    }
  }

  mesh_build_extra_data(depsgraph, ob, *mesh_eval);
}

static void editbmesh_build_data(Depsgraph &depsgraph,
                                 const Scene &scene,
                                 Object &obedit,
                                 CustomData_MeshMasks &dataMask)
{
  GeometrySet geometry_set = editbmesh_calc_modifiers(depsgraph, scene, obedit, dataMask);

  BKE_object_eval_assign_data(
      &obedit, id_cast<ID *>(const_cast<Mesh *>(geometry_set.get_mesh())), false);

  obedit.runtime->geometry_set_eval = new GeometrySet(std::move(geometry_set));

  obedit.runtime->last_data_mask = dataMask;
}

static void object_get_datamask(const Depsgraph &depsgraph,
                                Object &ob,
                                CustomData_MeshMasks &r_mask,
                                bool *r_need_mapping)
{
  Scene *scene = DEG_get_evaluated_scene(&depsgraph);
  ViewLayer *view_layer = DEG_get_evaluated_view_layer(&depsgraph);

  DEG_get_customdata_mask_for_object(&depsgraph, &ob, &r_mask);

  if (r_need_mapping) {
    *r_need_mapping = false;
  }

  /* Must never access original objects when dependency graph is not active: it might be already
   * freed. */
  if (!DEG_is_active(&depsgraph)) {
    return;
  }

  BKE_view_layer_synced_ensure(*DEG_get_bmain(&depsgraph), scene, view_layer);
  Object *actob = BKE_view_layer_active_object_get(view_layer);
  if (actob) {
    actob = DEG_get_original(actob);
  }
  if (DEG_get_original(&ob) == actob) {
    bool editing = BKE_paint_select_face_test(actob);

    /* weight paint and face select need original indices because of selection buffer drawing */
    if (r_need_mapping) {
      *r_need_mapping = (editing || (ob.mode & (OB_MODE_WEIGHT_PAINT | OB_MODE_VERTEX_PAINT)));
    }

    /* Check if we need #MTFace & loop-color due to face select or texture paint. */
    if ((ob.mode & OB_MODE_TEXTURE_PAINT) || editing) {
      r_mask.lmask |= CD_MASK_PROP_FLOAT2 | CD_MASK_PROP_BYTE_COLOR;
      r_mask.fmask |= CD_MASK_MTFACE;
    }

    /* Check if we need loop-color due to vertex paint or weight-paint. */
    if (ob.mode & OB_MODE_VERTEX_PAINT) {
      r_mask.lmask |= CD_MASK_PROP_BYTE_COLOR;
    }

    if (ob.mode & OB_MODE_WEIGHT_PAINT) {
      r_mask.vmask |= CD_MASK_MDEFORMVERT;
    }
  }
}

void mesh_data_update(Depsgraph &depsgraph,
                      const Scene &scene,
                      Object &ob,
                      const CustomData_MeshMasks &dataMask)
{
  BLI_assert(ob.type == OB_MESH);

  /* Evaluated meshes aren't supposed to be created on original instances. If you do,
   * they aren't cleaned up properly on mode switch, causing crashes, e.g #58150. */
  BLI_assert(ob.id.tag & ID_TAG_COPIED_ON_EVAL);

  BKE_object_free_derived_caches(&ob);
  if (DEG_is_active(&depsgraph)) {
    BKE_sculptsession_update_before_eval(&ob);
  }

  /* NOTE: Access the `edit_mesh` after freeing the derived caches, so that `ob.data` is restored
   * to the pre-evaluated state. This is because the evaluated state is not necessarily sharing the
   * `edit_mesh` pointer with the input. For example, if the object is first evaluated in the
   * object mode, and then user in another scene moves object to edit mode. */
  Mesh *mesh = id_cast<Mesh *>(ob.data);

  bool need_mapping;
  CustomData_MeshMasks cddata_masks = dataMask;
  object_get_datamask(depsgraph, ob, cddata_masks, &need_mapping);

  if (mesh->runtime->edit_mesh) {
    editbmesh_build_data(depsgraph, scene, ob, cddata_masks);
  }
  else {
    /* Fork: restore the previous state afterwards. An evaluation of another object can run
     * nested on this thread, from inside a parallel loop of a modifier. */
    const bool fork_previous = fork_in_depsgraph_mesh_update;
    fork_in_depsgraph_mesh_update = true;
    mesh_build_data(depsgraph, scene, ob, cddata_masks, need_mapping);
    fork_in_depsgraph_mesh_update = fork_previous;
  }
}

const Mesh *mesh_get_eval_deform(Depsgraph *depsgraph,
                                 const Scene *scene,
                                 Object *ob,
                                 const CustomData_MeshMasks *dataMask)
{
  BMEditMesh *em = (id_cast<Mesh *>(ob->data))->runtime->edit_mesh.get();
  if (em != nullptr) {
    /* There is no such a concept as deformed mesh in edit mode.
     * Explicitly disallow this request so that the evaluated result is not modified with evaluated
     * result from the wrong mode. */
    BLI_assert_msg(0, "Request of deformed mesh of object which is in edit mode");
    return nullptr;
  }

  /* This function isn't thread-safe and can't be used during evaluation. */
  BLI_assert(DEG_is_evaluating(depsgraph) == false);

  /* Evaluated meshes aren't supposed to be created on original instances. If you do,
   * they aren't cleaned up properly on mode switch, causing crashes, e.g #58150. */
  BLI_assert(ob->id.tag & ID_TAG_COPIED_ON_EVAL);

  /* If there's no evaluated mesh or the last data mask used doesn't include
   * the data we need, rebuild the evaluated mesh. */
  bool need_mapping;

  CustomData_MeshMasks cddata_masks = *dataMask;
  object_get_datamask(*depsgraph, *ob, cddata_masks, &need_mapping);

  if (!BKE_object_get_mesh_deform_eval(ob) ||
      !CustomData_MeshMasks_are_matching(&(ob->runtime->last_data_mask), &cddata_masks) ||
      (need_mapping && !ob->runtime->last_need_mapping))
  {
    /* FIXME: this block may leak memory (& assert) because it runs #BKE_object_eval_assign_data
     * intended only to run during depsgraph-evaluation that overwrites the evaluated mesh
     * without freeing beforehand, see: !128228. */
    CustomData_MeshMasks_update(&cddata_masks, &ob->runtime->last_data_mask);
    mesh_build_data(
        *depsgraph, *scene, *ob, cddata_masks, need_mapping || ob->runtime->last_need_mapping);
  }

  return BKE_object_get_mesh_deform_eval(ob);
}

Mesh *mesh_create_eval_final(Depsgraph *depsgraph,
                             const Scene *scene,
                             Object *ob,
                             const CustomData_MeshMasks *dataMask)
{
  GeometrySet geometry_set = mesh_calc_modifiers(
      *depsgraph, *scene, *ob, true, false, *dataMask, false);
  geometry_set.ensure_owns_direct_data();
  return geometry_set.get_component_for_write<MeshComponent>().release();
}

Mesh *mesh_create_eval_no_deform(Depsgraph *depsgraph,
                                 const Scene *scene,
                                 Object *ob,
                                 const CustomData_MeshMasks *dataMask)
{
  GeometrySet geometry_set = mesh_calc_modifiers(
      *depsgraph, *scene, *ob, false, false, *dataMask, false);
  geometry_set.ensure_owns_direct_data();
  return geometry_set.get_component_for_write<MeshComponent>().release();
}

Mesh *mesh_create_eval_no_deform_render(Depsgraph *depsgraph,
                                        const Scene *scene,
                                        Object *ob,
                                        const CustomData_MeshMasks *dataMask)
{
  GeometrySet geometry_set = mesh_calc_modifiers(
      *depsgraph, *scene, *ob, false, false, *dataMask, false);
  geometry_set.ensure_owns_direct_data();
  return geometry_set.get_component_for_write<MeshComponent>().release();
}

const Mesh *editbmesh_get_eval_cage(Depsgraph *depsgraph,
                                    const Scene *scene,
                                    Object *obedit,
                                    const CustomData_MeshMasks *dataMask)
{
  CustomData_MeshMasks cddata_masks = *dataMask;

  /* If there's no evaluated mesh or the last data mask used doesn't include
   * the data we need, rebuild the evaluated mesh. */
  object_get_datamask(*depsgraph, *obedit, cddata_masks, nullptr);

  if (!BKE_object_get_editmesh_eval_cage(obedit) ||
      !CustomData_MeshMasks_are_matching(&(obedit->runtime->last_data_mask), &cddata_masks))
  {
    /* FIXME: this block may leak memory (& assert) because it runs #BKE_object_eval_assign_data
     * intended only to run during depsgraph-evaluation that overwrites the evaluated mesh
     * without freeing beforehand, see: !128228. */
    editbmesh_build_data(*depsgraph, *scene, *obedit, cddata_masks);
  }

  return BKE_object_get_editmesh_eval_cage(obedit);
}

const Mesh *editbmesh_get_eval_cage_from_orig(Depsgraph *depsgraph,
                                              const Scene *scene,
                                              Object *obedit,
                                              const CustomData_MeshMasks *dataMask)
{
  BLI_assert((obedit->id.tag & ID_TAG_COPIED_ON_EVAL) == 0);
  const Scene *scene_eval = DEG_get_evaluated(depsgraph, scene);
  Object *obedit_eval = DEG_get_evaluated(depsgraph, obedit);
  return editbmesh_get_eval_cage(depsgraph, scene_eval, obedit_eval, dataMask);
}

struct MappedUserData {
  MutableSpan<float3> vertexcos;
  BitVector<> vertex_visit;
};

static void make_vertexcos__mapFunc(void *user_data,
                                    int index,
                                    const float co[3],
                                    const float /*no*/[3])
{
  MappedUserData *mappedData = static_cast<MappedUserData *>(user_data);

  if (!mappedData->vertex_visit[index]) {
    mappedData->vertexcos[index] = float3(co);
    mappedData->vertex_visit[index].set();
  }
}

void mesh_get_mapped_verts_coords(const Mesh *mesh_eval, MutableSpan<float3> r_cos)
{
  if (mesh_eval->runtime->deformed_only == false) {
    MappedUserData user_data;
    r_cos.fill(float3(0));
    user_data.vertexcos = r_cos;
    user_data.vertex_visit.resize(r_cos.size());
    BKE_mesh_foreach_mapped_vert(mesh_eval, make_vertexcos__mapFunc, &user_data, MESH_FOREACH_NOP);
  }
  else {
    r_cos.copy_from(BKE_mesh_wrapper_vert_coords(mesh_eval));
  }
}

static void mesh_init_origspace(Mesh &mesh)
{
  const float default_osf[4][2] = {{0, 0}, {1, 0}, {1, 1}, {0, 1}};

  OrigSpaceLoop *lof_array = static_cast<OrigSpaceLoop *>(
      CustomData_get_layer_for_write(&mesh.corner_data, CD_ORIGSPACE_MLOOP, mesh.corners_num));
  const Span<float3> positions = mesh.vert_positions();
  const OffsetIndices faces = mesh.faces();
  const Span<int> corner_verts = mesh.corner_verts();

  int j, k;

  Vector<float2, 64> vcos_2d;

  for (const int i : faces.index_range()) {
    const IndexRange face = faces[i];
    OrigSpaceLoop *lof = lof_array + face.start();

    if (ELEM(face.size(), 3, 4)) {
      for (j = 0; j < face.size(); j++, lof++) {
        copy_v2_v2(lof->uv, default_osf[j]);
      }
    }
    else {
      float co[3];
      float mat[3][3];

      float min[2] = {FLT_MAX, FLT_MAX}, max[2] = {-FLT_MAX, -FLT_MAX};
      float translate[2], scale[2];

      const float3 p_nor = mesh::face_normal_calc(positions, corner_verts.slice(face));

      axis_dominant_v3_to_m3(mat, p_nor);

      vcos_2d.resize(face.size());
      for (j = 0; j < face.size(); j++) {
        mul_v3_m3v3(co, mat, positions[corner_verts[face[j]]]);
        copy_v2_v2(vcos_2d[j], co);

        for (k = 0; k < 2; k++) {
          if (co[k] > max[k]) {
            max[k] = co[k];
          }
          else if (co[k] < min[k]) {
            min[k] = co[k];
          }
        }
      }

      /* Brings min to (0, 0). */
      negate_v2_v2(translate, min);

      /* Scale will bring max to (1, 1). */
      sub_v2_v2v2(scale, max, min);
      if (scale[0] == 0.0f) {
        scale[0] = 1e-9f;
      }
      if (scale[1] == 0.0f) {
        scale[1] = 1e-9f;
      }
      invert_v2(scale);

      /* Finally, transform all vcos_2d into ((0, 0), (1, 1))
       * square and assign them as origspace. */
      for (j = 0; j < face.size(); j++, lof++) {
        add_v2_v2v2(lof->uv, vcos_2d[j], translate);
        mul_v2_v2(lof->uv, scale);
      }
    }
  }

  BKE_mesh_tessface_clear(&mesh);
}

}  // namespace blender::bke
