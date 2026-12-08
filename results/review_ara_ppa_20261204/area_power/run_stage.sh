#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

export DFPVU_POWER_ENDPOINT=$1
export DFPVU_POWER_VARIANT=$2
export DFPVU_POWER_STAGE=$3
shift 3

root=$(realpath ../../../..)
lib=$root/software/openroad_src/test/Nangate45/Nangate45_typ.lib
yosys=$root/DFPVU/results/review_supplement_20261202/local/yosys-plugin-enabled/yosys
openroad=$root/software/bin/openroad
work=local/corrected/$DFPVU_POWER_ENDPOINT/$DFPVU_POWER_VARIANT
prefix=corrected-$DFPVU_POWER_ENDPOINT-$DFPVU_POWER_VARIANT-$DFPVU_POWER_STAGE
test -s "$work/netlist.json"

case $DFPVU_POWER_STAGE in
    mapped)
        ;;
    grt)
        timeout 360s "$openroad" -no_init -exit place.tcl > "$prefix-prepare.log" 2>&1
        ;;
    routed)
        timeout 500s "$openroad" -no_init -exit physical.tcl > "$prefix-prepare.log" 2>&1
        ;;
    *)
        exit 2
        ;;
esac

netlist=$work/$DFPVU_POWER_STAGE.v
if [[ $DFPVU_POWER_STAGE == mapped ]]; then netlist=$work/netlist.v; fi
timeout 60s "$yosys" -Q -T -q -p \
    "read_liberty -lib $lib; read_verilog $netlist; hierarchy -check -top BenchAddMul; write_json $work/$DFPVU_POWER_STAGE.json" \
    > "$work/$DFPVU_POWER_STAGE-yosys.log" 2>&1
python3 activity.py "$DFPVU_POWER_ENDPOINT" "$DFPVU_POWER_STAGE" --variant "$DFPVU_POWER_VARIANT" "$@"

if [[ $DFPVU_POWER_VARIANT == addmul ]]; then
    for workload in "$@"; do
        DFPVU_POWER_WORKLOAD=$workload timeout 120s "$openroad" -no_init -exit physical.tcl \
            > "$prefix-$workload-power.log" 2>&1
    done
fi
