#!/usr/bin/bash
# Runs the fork's checks on one build. Use it on the build folder after a change, and on the
# unpacked zip before every release. Git Bash.
#
#   bash fork/tests/run_checks.sh <fork blender.exe> <tag> <work dir> <stock blender.exe> [gpu]
#
# <stock blender.exe>  unmodified Blender built the same way as the fork (same compiler).
#                      Results are compared with it value by value.
# gpu                  also render a test scene with Cycles on OptiX and CUDA and check that
#                      the GPU kernels were used. Needs the GPU for about a minute.
#
# Every line of output ends in OK or FAILED.
F="$1"; TAG="$2"; S="$3"; ST="$4"; GPU="$5"
T="$(cd "$(dirname "$0")" && pwd)"
H="${FORK_SCENES_DIR:-$S/scenes}"
mkdir -p "$S" "$H"
STAG="stock"
run() { "$1" -b --factory-startup --python "$T/$2" -- "$3" $4 > "$3.log" 2>&1; }
verdict() { if [ "$1" = "0" ]; then echo "OK"; else echo "FAILED"; fi; }

# The program itself.
"$F" -b --version | head -1
"$F" -b --factory-startup --python-expr "import bpy; print('CHECK version', bpy.app.version, bpy.app.version_cycle, '| menu', bpy.types.TOPBAR_MT_blender.bl_label)" 2>&1 | grep -a "CHECK"

# Checks that dump values: hair and undeformed coordinates.
for t in test_particle_keep_tessfaces test_particle_share_tessfaces test_orco_cache; do
  [ -f "$S/$STAG.$t.bin" ] || run "$ST" $t.py "$S/$STAG.$t.txt" "$H"
  run "$F" $t.py "$S/$TAG.$t.txt" "$H"
  r=$("$ST" -b --factory-startup --python "$T/compare_float_dumps.py" -- "$S/$STAG.$t.bin" "$S/$TAG.$t.bin" 2>&1 | grep -a TOTAL)
  [ "$r" = "TOTAL differing=0 largest_difference=0" ]; echo "$t ($(wc -l < "$S/$TAG.$t.txt" 2>/dev/null) states): ${r:-no result} $(verdict $?)"
done
[ -f "$S/$STAG.cloth.bin" ] || "$ST" -b --factory-startup --python "$T/test_orco_review_cases.py" -- cloth "$S/$STAG.cloth.txt" > /dev/null 2>&1
"$F" -b --factory-startup --python "$T/test_orco_review_cases.py" -- cloth "$S/$TAG.cloth.txt" > /dev/null 2>&1
r=$("$ST" -b --factory-startup --python "$T/compare_float_dumps.py" -- "$S/$STAG.cloth.bin" "$S/$TAG.cloth.bin" 2>&1 | grep -a TOTAL)
[ "$r" = "TOTAL differing=0 largest_difference=0" ]; echo "cloth with a rest shape: ${r:-no result} $(verdict $?)"

# Checks that write text: stock is run twice, because a few lines are not reproducible in stock.
for t in test_deform_identity test_subdiv_identity test_subdiv_reuse; do
  for n in 1 2; do [ -f "$S/$STAG.$t.$n.txt" ] || run "$ST" $t.py "$S/$STAG.$t.$n.txt"; done
  run "$F" $t.py "$S/$TAG.$t.txt"
  r=$(python "$T/compare_result_lines.py" --stock "$S/$STAG.$t.1.txt" "$S/$STAG.$t.2.txt" --fork "$S/$TAG.$t.txt" 2>&1 | tail -2 | tr '
' ' ')
  echo "$r" | grep -q "not matching any stock run: 0"; echo "$t: $r $(verdict $?)"
done
for t in test_constant_animation test_eval_mesh_idprops; do
  [ -f "$S/$STAG.$t.txt" ] || run "$ST" $t.py "$S/$STAG.$t.txt"
  run "$F" $t.py "$S/$TAG.$t.txt"
  cmp -s "$S/$STAG.$t.txt" "$S/$TAG.$t.txt"; echo "$t ($(wc -l < "$S/$TAG.$t.txt") lines): $(verdict $?)"
done

# Cycles on the GPU: the devices exist, the precompiled kernels are used, an image comes out.
if [ "$GPU" = "gpu" ]; then
  for dev in OPTIX CUDA; do
    "$F" -b --factory-startup --log cycles --log-level info --python "$T/test_gpu_render.py" -- render "$S/$TAG.$dev.exr" $dev 64 > "$S/$TAG.$dev.log" 2>&1
    line=$(grep -a "GPU_RENDER" "$S/$TAG.$dev.log" | cut -c1-110)
    grep -a -q "GPU_RENDER device=$dev enabled=\['" "$S/$TAG.$dev.log" && grep -a -q -i "precompiled kernel" "$S/$TAG.$dev.log" && ! grep -a -q -i "unable to use" "$S/$TAG.$dev.log" && [ -s "$S/$TAG.$dev.exr" ]
    echo "Cycles $dev: ${line:-no render} $(verdict $?)"
  done
else
  ls "$(dirname "$F")"/5.*/scripts/addons_core/cycles/lib/kernel_optix.ptx.zst > /dev/null 2>&1; echo "Cycles GPU kernels present in the build (not rendered): $(verdict $?)"
fi
