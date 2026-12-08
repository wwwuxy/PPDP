#!/usr/bin/env python3
"""Compare the flattened pre- and post-repair netlists after collapsing buffers."""

import json
import re
from collections import Counter

from run import OUT, files_record

INSTANCE = re.compile(r"^\s+(\w+)\s+(\w+)\s+\(")
INSERTED_BUFFER = re.compile(r"^\s*BUF_X8 (extracted_cap_buf\d+) "
                             r"\(\.A\((extracted_cap_net\d+)\),\s+\.Z\((.+)\)\)$")
NEW_NET = re.compile(r"\bextracted_cap_net\d+\b")


def main():
    local = OUT / "local"
    inputs = [local / "base-gates.v", local / "targeted-gates.v"]
    base, edited = (path.read_text().split(";\n") for path in inputs)
    log = OUT / "targeted-repair.log"
    raw_edits = re.findall(r"^DFPVU_RESIZE pin=(\S+)/\S+ from=(\w+) to=\S*/(\w+)$",
                            log.read_text(), re.M)
    edits = {name: (old, new) for name, old, new in raw_edits}
    assert len(edits) == 549
    buffers = [match.groups() for row in edited if (match := INSERTED_BUFFER.fullmatch(row))]
    assert len(buffers) == 53
    buffer_names = {name for name, _, _ in buffers}
    connected_nets = {new: old for _, new, old in buffers}
    assert len(connected_nets) == len(buffer_names) == 53
    assert all(not NEW_NET.search(net) for net in connected_nets.values())
    new_wire_declarations = {f"wire {name}" for name in connected_nets}
    collapsed = []
    removed_net_count = 0
    resized_count = 0
    for statement in edited:
        inst = INSTANCE.match(statement)
        if inst is not None:
            master, name = inst.groups()
            if name in buffer_names:
                continue
            if name in edits:
                origin, replacement = edits[name]
                assert master == replacement
                statement = statement[:inst.start(1)] + origin + statement[inst.end(1):]
                resized_count += 1
        if statement.strip() in new_wire_declarations:
            removed_net_count += 1
            continue
        collapsed.append(NEW_NET.sub(lambda match: connected_nets[match[0]], statement))
    assert removed_net_count == 53 and resized_count == 549
    base_counts, collapsed_counts = Counter(base), Counter(collapsed)
    assert base_counts == collapsed_counts, (
        list((base_counts - collapsed_counts).elements())[:3],
        list((collapsed_counts - base_counts).elements())[:3],
    )
    summary = {
        "check": "flattened Verilog statements match after reverting equivalent masters and collapsing inserted buffers",
        "gate_instances": sum(INSTANCE.match(row) is not None for row in base),
        "equivalent_resizes": resized_count,
        "collapsed_buffers": len(buffer_names),
        "evidence_sha256": files_record([*inputs, log, OUT / "export-equivalence.tcl",
                                        OUT / "export-base.log", OUT / "export-targeted.log"]),
    }
    (OUT / "gate-connectivity.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
