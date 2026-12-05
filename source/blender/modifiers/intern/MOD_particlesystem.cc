/* SPDX-FileCopyrightText: 2005 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup modifiers
 */

#include <cstddef>
#include <cstring>

#include "BLI_fork_options.hh"
#include "BLI_implicit_sharing.hh"
#include "BLI_utildefines.hh"

#include "BLT_translation.hh"

#include "DNA_mesh_types.h"
#include "DNA_screen_types.h"

#include "BKE_attribute_storage.hh"
#include "BKE_editmesh.hh"
#include "BKE_lib_id.hh"
#include "BKE_mesh.hh"
#include "BKE_customdata.hh"
#include "BKE_mesh_legacy_convert.hh"
#include "BKE_mesh_types.hh"
#include "BKE_modifier.hh"
#include "BKE_particle.h"

#include "UI_interface_layout.hh"
#include "UI_resources.hh"

#include "RNA_prototypes.hh"
#include "RNA_types.hh"

#include "DEG_depsgraph_query.hh"

#include "BLO_read_write.hh"

#include "MOD_ui_common.hh"

namespace blender {

static void init_data(ModifierData *md)
{
  ParticleSystemModifierData *psmd = reinterpret_cast<ParticleSystemModifierData *>(md);
  INIT_DEFAULT_STRUCT_AFTER(psmd, modifier);
}
static void free_data(ModifierData *md)
{
  ParticleSystemModifierData *psmd = reinterpret_cast<ParticleSystemModifierData *>(md);

  if (psmd->mesh_final) {
    BKE_id_free(nullptr, psmd->mesh_final);
    psmd->mesh_final = nullptr;
    if (psmd->mesh_original) {
      BKE_id_free(nullptr, psmd->mesh_original);
      psmd->mesh_original = nullptr;
    }
  }
  psmd->totdmvert = psmd->totdmedge = psmd->totdmface = 0;

  /* ed::object::modifier_remove may have freed this first before calling
   * BKE_modifier_free (which calls this function) */
  if (psmd->psys) {
    psmd->psys->flag |= PSYS_DELETE;
  }
}

static void copy_data(const ModifierData *md, ModifierData *target, const int flag)
{
#if 0
  const ParticleSystemModifierData *psmd = (const ParticleSystemModifierData *)md;
#endif
  ParticleSystemModifierData *tpsmd = reinterpret_cast<ParticleSystemModifierData *>(target);

  BKE_modifier_copydata_generic(md, target, flag);

  /* NOTE: `psys` pointer here is just copied over from `md` to `target`. This is dangerous, as it
   * will generate invalid data in case we are copying between different objects. Extra external
   * code has to be called then to ensure proper remapping of that pointer. See e.g.
   * `BKE_object_copy_particlesystems` or `BKE_object_copy_modifier`. */

  tpsmd->mesh_final = nullptr;
  tpsmd->mesh_original = nullptr;
  tpsmd->totdmvert = tpsmd->totdmedge = tpsmd->totdmface = 0;
}

static void required_data_mask(ModifierData *md, CustomData_MeshMasks *r_cddata_masks)
{
  ParticleSystemModifierData *psmd = reinterpret_cast<ParticleSystemModifierData *>(md);

  psys_emitter_customdata_mask(psmd->psys, r_cddata_masks);
}

/**
 * Fork (option `particle_share_tessfaces`).
 *
 * Every particle system modifier keeps its own copy of the emitter mesh and converts it to the
 * legacy face format. Particle system modifiers do not change the mesh, so several of them in a
 * row are given the same mesh and the same positions and each computes the same conversion.
 *
 * When the previous modifier in the stack is a particle system that was evaluated in this same
 * stack evaluation from this same mesh with the same positions, its converted face data is
 * copied instead of computed again. The copy is private (not shared), because the particle code
 * asks for write access to it from several threads.
 */
static bool fork_tessfaces_from_previous_system(const ModifierData &md,
                                                const Mesh &mesh,
                                                const Span<float3> positions,
                                                Mesh &mesh_final)
{
  const uint64_t token = bke::fork_mesh_modifier_stack_token();
  if (token == 0) {
    return false;
  }
  const ModifierData *md_prev = md.prev;
  if (md_prev == nullptr || md_prev->type != eModifierType_ParticleSystem) {
    return false;
  }
  const Mesh *previous = reinterpret_cast<const ParticleSystemModifierData *>(md_prev)->mesh_final;
  if (previous == nullptr || previous->runtime->fork_particle_source_token != token ||
      previous->runtime->fork_particle_source_mesh != &mesh)
  {
    return false;
  }
  if (previous->totface_legacy == 0 || previous->verts_num != mesh_final.verts_num ||
      previous->edges_num != mesh_final.edges_num || previous->faces_num != mesh_final.faces_num ||
      previous->corners_num != mesh_final.corners_num ||
      previous->face_offset_indices != mesh_final.face_offset_indices)
  {
    return false;
  }
  const Span<float3> previous_positions = previous->vert_positions();
  if (previous_positions.size() != positions.size() ||
      memcmp(previous_positions.data(), positions.data(), positions.size_in_bytes()) != 0)
  {
    return false;
  }
  CustomData_free(&mesh_final.fdata_legacy);
  CustomData_init_from(&previous->fdata_legacy,
                       &mesh_final.fdata_legacy,
                       CD_MASK_EVERYTHING.fmask,
                       previous->totface_legacy);
  CustomData_ensure_layers_are_mutable(&mesh_final.fdata_legacy, previous->totface_legacy);
  mesh_final.totface_legacy = previous->totface_legacy;
  return true;
}

/**
 * Fork (option `particle_keep_tessfaces`).
 *
 * On every update a particle system modifier frees its copies of the emitter mesh, makes new
 * ones and converts them to the legacy face format again. During playback the structure of the
 * emitter does not change, only its positions do, so the conversion gives the same face data
 * every time. With this option the face data of the previous copy is moved into the new copy
 * instead, when everything the conversion reads is unchanged.
 *
 * "Unchanged" is decided without comparing values: mesh arrays are reference counted, and the
 * previous copy still holds a reference to each array it was converted from. An array of the new
 * copy that is the very same array (same address, same reference counter) can not have been
 * written to in between, because writing to an array with more than one user makes a new one.
 *
 * Two inputs may differ:
 * - Positions, when no face has more than four corners. Only such faces are triangulated, which
 *   depends on positions; triangles and quads are converted as they are.
 * - The original-space corner layer. Its face layer is written again from the new values.
 */
static bool fork_same_shared_array(const void *a,
                                   const ImplicitSharingInfo *sharing_a,
                                   const void *b,
                                   const ImplicitSharingInfo *sharing_b)
{
  return a == b && sharing_a == sharing_b && (a == nullptr || sharing_a != nullptr);
}

static bool fork_same_string(const char *a, const char *b)
{
  if (a == nullptr || b == nullptr) {
    return a == b;
  }
  return STREQ(a, b);
}

/**
 * True when everything #BKE_mesh_tessface_calc reads is unchanged between the two copies, apart
 * from the two inputs reported separately.
 */
static bool fork_tessface_inputs_unchanged(const Mesh &a,
                                           const Mesh &b,
                                           bool &r_positions_unchanged,
                                           bool &r_origspace_unchanged)
{
  r_positions_unchanged = true;
  r_origspace_unchanged = true;
  if (a.verts_num != b.verts_num || a.faces_num != b.faces_num || a.corners_num != b.corners_num) {
    return false;
  }
  if (!fork_same_shared_array(a.face_offset_indices,
                              a.runtime->face_offsets_sharing_info,
                              b.face_offset_indices,
                              b.runtime->face_offsets_sharing_info))
  {
    return false;
  }
  if (a.active_uv_map_name() != b.active_uv_map_name() ||
      a.default_uv_map_name() != b.default_uv_map_name() ||
      !fork_same_string(a.active_color_attribute, b.active_color_attribute) ||
      !fork_same_string(a.default_color_attribute, b.default_color_attribute))
  {
    return false;
  }

  const bke::AttributeStorage &storage_a = a.attribute_storage.wrap();
  const bke::AttributeStorage &storage_b = b.attribute_storage.wrap();
  if (storage_a.count() != storage_b.count()) {
    return false;
  }
  for (int i = 0; i < storage_a.count(); i++) {
    const bke::Attribute &attr_a = storage_a.at_index(i);
    const bke::Attribute &attr_b = storage_b.at_index(i);
    if (attr_a.name() != attr_b.name() || attr_a.domain() != attr_b.domain() ||
        attr_a.data_type() != attr_b.data_type() ||
        attr_a.data().index() != attr_b.data().index())
    {
      return false;
    }
    bool same;
    if (const auto *array_a = std::get_if<bke::Attribute::ArrayData>(&attr_a.data())) {
      const auto &array_b = std::get<bke::Attribute::ArrayData>(attr_b.data());
      same = array_a->size == array_b.size &&
             fork_same_shared_array(array_a->data,
                                    array_a->sharing_info.get(),
                                    array_b.data,
                                    array_b.sharing_info.get());
    }
    else {
      const auto &single_a = std::get<bke::Attribute::SingleData>(attr_a.data());
      const auto &single_b = std::get<bke::Attribute::SingleData>(attr_b.data());
      same = fork_same_shared_array(
          single_a.value, single_a.sharing_info.get(), single_b.value, single_b.sharing_info.get());
    }
    if (same) {
      continue;
    }
    if (attr_a.domain() == bke::AttrDomain::Point && attr_a.name() == "position") {
      r_positions_unchanged = false;
      continue;
    }
    return false;
  }

  const CustomData &corners_a = a.corner_data;
  const CustomData &corners_b = b.corner_data;
  if (corners_a.totlayer != corners_b.totlayer) {
    return false;
  }
  for (int i = 0; i < corners_a.totlayer; i++) {
    const CustomDataLayer &layer_a = corners_a.layers[i];
    const CustomDataLayer &layer_b = corners_b.layers[i];
    if (layer_a.type != layer_b.type || layer_a.flag != layer_b.flag ||
        layer_a.active != layer_b.active || layer_a.active_rnd != layer_b.active_rnd ||
        !STREQ(layer_a.name, layer_b.name))
    {
      return false;
    }
    if (fork_same_shared_array(
            layer_a.data, layer_a.sharing_info, layer_b.data, layer_b.sharing_info))
    {
      continue;
    }
    if (layer_a.type == CD_ORIGSPACE_MLOOP && layer_a.data != nullptr && layer_b.data != nullptr)
    {
      r_origspace_unchanged = false;
      continue;
    }
    return false;
  }
  return true;
}

static bool fork_has_face_with_more_than_four_corners(const Mesh &mesh)
{
  const Span<int> offsets = mesh.face_offsets();
  for (int i = 0; i + 1 < offsets.size(); i++) {
    if (offsets[i + 1] - offsets[i] > 4) {
      return true;
    }
  }
  return false;
}

/**
 * Move the legacy face data of the previous emitter copy into the new one, when it is what
 * #BKE_mesh_tessface_ensure would compute for the new copy. Returns false when it is not, the
 * caller then converts as usual.
 */
static bool fork_tessfaces_from_previous_update(Mesh *mesh_previous, Mesh &mesh_new)
{
  if (mesh_previous == nullptr || mesh_previous->totface_legacy == 0) {
    return false;
  }
  /* The condition under which #BKE_mesh_tessface_ensure converts. A copy of a mesh with faces
   * never brings legacy face data along, so what the previous copy has was converted here. */
  if (mesh_new.faces_num == 0 || mesh_new.totface_legacy != 0) {
    return false;
  }
  bool positions_unchanged, origspace_unchanged;
  if (!fork_tessface_inputs_unchanged(
          *mesh_previous, mesh_new, positions_unchanged, origspace_unchanged))
  {
    return false;
  }
  if ((!positions_unchanged || !origspace_unchanged) &&
      fork_has_face_with_more_than_four_corners(mesh_new))
  {
    return false;
  }
  CustomData_free(&mesh_new.fdata_legacy);
  mesh_new.fdata_legacy = mesh_previous->fdata_legacy;
  mesh_new.totface_legacy = mesh_previous->totface_legacy;
  CustomData_reset(&mesh_previous->fdata_legacy);
  mesh_previous->totface_legacy = 0;
  if (!origspace_unchanged) {
    BKE_mesh_tessface_fork_origspace_update(&mesh_new);
  }
  return true;
}

/* saves the current emitter state for a particle system and calculates particles */
static void deform_verts(ModifierData *md,
                         const ModifierEvalContext *ctx,
                         Mesh *mesh,
                         MutableSpan<float3> positions)
{
  ParticleSystemModifierData *psmd = reinterpret_cast<ParticleSystemModifierData *>(md);
  ParticleSystem *psys = nullptr;

  if (ctx->object->particlesystem.first()) {
    psys = psmd->psys;
  }
  else {
    return;
  }

  if (!psys_check_enabled(ctx->object, psys, (ctx->flag & MOD_APPLY_RENDER) != 0)) {
    return;
  }

  /* Fork: with `particle_keep_tessfaces` the old copies live until the new ones are made. */
  const bool fork_keep_tessfaces = fork::option_enabled(fork::Option::ParticleKeepTessfaces);
  Mesh *fork_previous_final = nullptr;
  Mesh *fork_previous_original = nullptr;

  /* Clear old evaluated mesh. */
  bool had_mesh_final = (psmd->mesh_final != nullptr);
  if (psmd->mesh_final && fork_keep_tessfaces) {
    fork_previous_final = psmd->mesh_final;
    fork_previous_original = psmd->mesh_original;
    psmd->mesh_final = nullptr;
    psmd->mesh_original = nullptr;
  }
  else if (psmd->mesh_final) {
    BKE_id_free(nullptr, psmd->mesh_final);
    psmd->mesh_final = nullptr;
    if (psmd->mesh_original) {
      BKE_id_free(nullptr, psmd->mesh_original);
      psmd->mesh_original = nullptr;
    }
  }
  else if (psmd->flag & eParticleSystemFlag_file_loaded) {
    /* in file read mesh just wasn't saved in file so no need to reset everything */
    psmd->flag &= ~eParticleSystemFlag_file_loaded;
    if (psys->particles == nullptr) {
      psys->recalc |= ID_RECALC_PSYS_RESET;
    }
    /* TODO(sergey): This is not how particles were working prior to copy on
     * write, but now evaluation is similar to case when one duplicates the
     * object. In that case particles were doing reset here.
     *
     * Don't do reset when entering particle edit mode, as that will destroy the edit mode data.
     * Shouldn't be an issue, since particles are supposed to be evaluated once prior to entering
     * edit mode anyway.
     * Could in theory be an issue when everything is done in a script, but then solution is
     * not known to me. */
    if (ctx->object->mode != OB_MODE_PARTICLE_EDIT) {
      psys->recalc |= ID_RECALC_PSYS_RESET;
    }
  }

  /* make new mesh */
  psmd->mesh_final = BKE_mesh_copy_for_eval(*mesh);
  psmd->mesh_final->vert_positions_for_write().copy_from(positions);
  psmd->mesh_final->tag_positions_changed();

  if (fork_keep_tessfaces &&
      fork_tessfaces_from_previous_update(fork_previous_final, *psmd->mesh_final))
  {
    if (fork::option_enabled(fork::Option::ParticleShareTessfaces)) {
      psmd->mesh_final->runtime->fork_particle_source_token =
          bke::fork_mesh_modifier_stack_token();
      psmd->mesh_final->runtime->fork_particle_source_mesh = mesh;
    }
  }
  else if (fork::option_enabled(fork::Option::ParticleShareTessfaces)) {
    if (!fork_tessfaces_from_previous_system(*md, *mesh, positions, *psmd->mesh_final)) {
      BKE_mesh_tessface_ensure(psmd->mesh_final);
    }
    psmd->mesh_final->runtime->fork_particle_source_token = bke::fork_mesh_modifier_stack_token();
    psmd->mesh_final->runtime->fork_particle_source_mesh = mesh;
  }
  else {
    BKE_mesh_tessface_ensure(psmd->mesh_final);
  }

  if (!psmd->mesh_final->runtime->deformed_only) {
    /* Get the original mesh from the object, this is what the particles
     * are attached to so in case of non-deform modifiers we need to remap
     * them to the final mesh (typically subdivision surfaces). */
    Mesh *mesh_original = nullptr;

    if (ctx->object->type == OB_MESH) {
      if (BMesh *bm = BKE_editmesh_bmesh_get_for_write(ctx->object)) {
        /* In edit mode get directly from the edit mesh. */
        psmd->mesh_original = BKE_mesh_from_bmesh_for_eval_nomain(bm, nullptr, mesh);
      }
      else {
        /* Otherwise get regular mesh. */
        mesh_original = id_cast<Mesh *>(ctx->object->data);
      }
    }
    else {
      mesh_original = mesh;
    }

    if (mesh_original) {
      /* Make a persistent copy of the mesh. We don't actually need
       * all this data, just some topology for remapping. Could be
       * optimized once. */
      psmd->mesh_original = BKE_mesh_copy_for_eval(*mesh_original);
    }

    if (!(fork_keep_tessfaces &&
          fork_tessfaces_from_previous_update(fork_previous_original, *psmd->mesh_original)))
    {
      BKE_mesh_tessface_ensure(psmd->mesh_original);
    }
  }

  if (fork_previous_final) {
    BKE_id_free(nullptr, fork_previous_final);
  }
  if (fork_previous_original) {
    BKE_id_free(nullptr, fork_previous_original);
  }

  /* Report change in mesh structure.
   * This is an unreliable check for the topology check, but allows some
   * handy configuration like emitting particles from inside particle
   * instance. */
  if (had_mesh_final && (psmd->mesh_final->verts_num != psmd->totdmvert ||
                         psmd->mesh_final->edges_num != psmd->totdmedge ||
                         psmd->mesh_final->totface_legacy != psmd->totdmface))
  {
    psys->recalc |= ID_RECALC_PSYS_RESET;
  }
  psmd->totdmvert = psmd->mesh_final->verts_num;
  psmd->totdmedge = psmd->mesh_final->edges_num;
  psmd->totdmface = psmd->mesh_final->totface_legacy;

  {
    Scene *scene = DEG_get_evaluated_scene(ctx->depsgraph);
    psmd->flag &= ~eParticleSystemFlag_psys_updated;
    particle_system_update(
        ctx->depsgraph, scene, ctx->object, psys, (ctx->flag & MOD_APPLY_RENDER) != 0);
    psmd->flag |= eParticleSystemFlag_psys_updated;
  }

  if (DEG_is_active(ctx->depsgraph)) {
    Object *object_orig = DEG_get_original(ctx->object);
    ModifierData *md_orig = BKE_modifiers_findby_name(object_orig, psmd->modifier.name);
    BLI_assert(md_orig != nullptr);
    ParticleSystemModifierData *psmd_orig = reinterpret_cast<ParticleSystemModifierData *>(
        md_orig);
    psmd_orig->flag = psmd->flag;
  }
}

static void panel_draw(const bContext * /*C*/, Panel *panel)
{
  ui::Layout &layout = *panel->layout;

  PointerRNA ob_ptr;
  PointerRNA *ptr = modifier_panel_get_property_pointers(panel, &ob_ptr);

  Object *ob = static_cast<Object *>(ob_ptr.data);
  ModifierData *md = static_cast<ModifierData *>(ptr->data);
  ParticleSystem *psys = (reinterpret_cast<ParticleSystemModifierData *>(md))->psys;

  layout.label(RPT_("Settings are inside the Particles tab"), ICON_NONE);

  if (!(ob->mode & OB_MODE_PARTICLE_EDIT)) {
    if (ELEM(psys->part->ren_as, PART_DRAW_GR, PART_DRAW_OB)) {
      layout.op("OBJECT_OT_duplicates_make_real",
                CTX_IFACE_(BLT_I18NCONTEXT_OPERATOR_DEFAULT, "Make Instances Real"),
                ICON_NONE);
    }
    else if (psys->part->ren_as == PART_DRAW_PATH) {
      layout.op("OBJECT_OT_modifier_convert",
                CTX_IFACE_(BLT_I18NCONTEXT_OPERATOR_DEFAULT, "Convert to Mesh"),
                ICON_NONE);
    }
  }

  modifier_error_message_draw(layout, ptr);
}

static void panel_register(ARegionType *region_type)
{
  modifier_panel_register(region_type, eModifierType_ParticleSystem, panel_draw);
}

static void blend_read(BlendDataReader *reader, ModifierData *md)
{
  ParticleSystemModifierData *psmd = reinterpret_cast<ParticleSystemModifierData *>(md);

  psmd->mesh_final = nullptr;
  psmd->mesh_original = nullptr;
  /* This is written as part of ob->particlesystem. */
  BLO_read_struct(reader, ParticleSystem, &psmd->psys);
  psmd->flag &= ~eParticleSystemFlag_psys_updated;
  psmd->flag |= eParticleSystemFlag_file_loaded;
}

ModifierTypeInfo modifierType_ParticleSystem = {
    /*idname*/ "ParticleSystem",
    /*name*/ N_("ParticleSystem"),
    /*struct_name*/ "ParticleSystemModifierData",
    /*struct_size*/ sizeof(ParticleSystemModifierData),
    /*srna*/ &RNA_ParticleSystemModifier,
    /*type*/ ModifierTypeType::OnlyDeform,
    /*flags*/ eModifierTypeFlag_AcceptsMesh | eModifierTypeFlag_SupportsMapping |
        eModifierTypeFlag_UsesPointCache,
    /*icon*/ ICON_MOD_PARTICLES,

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
    /*blend_write*/ nullptr,
    /*blend_read*/ blend_read,
    /*foreach_cache*/ nullptr,
    /*foreach_working_space_color*/ nullptr,
};

}  // namespace blender
