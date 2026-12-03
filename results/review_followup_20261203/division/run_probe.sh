#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=$(dirname "$here")
root=$(cd "$out/../.." && pwd)
prior="$root/results/review_supplement_20261202/local"
verilator=$(cd "$root/../software/verilator_src" && pwd)
case ${1:?use original, radix4 or radix4-sticky} in
    original)
        work="$out/local/division-original"
        mkdir -p "$work/vsrc"
        cp -R "$root/src" "$root/csrc" "$work/"
        cp "$root/makefile" "$work/"
        cp "$prior/flat-verified/vsrc/PvuTop.sv" "$work/vsrc/"
        ;;
    radix4) work="$out/local/division-candidate" ;;
    radix4-sticky) work="$out/local/division-sticky" ;;
    *) exit 2 ;;
esac
cp "$here/division_probe.cpp" "$work/csrc/"
cd "$work"
printf '%s\n' 'CONFIG_PVU_PROTOCOL_REGRESSION=y' > .config
export VERILATOR_ROOT="$verilator"
export PATH="$verilator/bin:$PATH"
make_args=( "SOFTPOSIT_ROOT=$prior/SoftPosit-rne-corrected" "SOFTPOSIT_REF_DIR=$work/ref" )
make "${make_args[@]}" config.h
printf 'rtl '
sha256sum vsrc/PvuTop.sv
printf 'probe '
sha256sum csrc/division_probe.cpp
timeout 300s make "${make_args[@]}" "CSRCS=$work/csrc/division_probe.cpp" run
printf 'binary '
sha256sum obj_dir/VPvuTop
printf 'reference '
sha256sum ref/libsoftposit-ref.a
