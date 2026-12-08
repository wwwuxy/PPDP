#!/usr/bin/env python3
"""Verify the cell substitutions and record the two guide-generation commands."""

import json
import re

from run import OPENROAD, OUT, PLATFORM, PRIOR, ROOT, WORKSPACE, files_record, relative


def records():
    platform = [OPENROAD, PLATFORM / "Nangate45_typ.lib", ROOT / "openroad/nangate45/constraint.sdc"]
    common_pass2 = OUT / "local/pass2-grt.odb"
    return (
        ("refresh-guides", "420s", "DFPVU_REFRESH_COMPLETE",
         [*platform, common_pass2],
         [OUT / "local/pass2-refreshed-grt.odb", OUT / "local/refreshed.guide"]),
        ("targeted-repair", "480s", "DFPVU_TARGET_COMPLETE",
         [*platform, PRIOR / "local/physical/route-resume.odb",
          OUT / "targeted-repair.py", OUT / "targeted-driver-pins.txt", OUT / "pass1-repair.log"],
         [OUT / "local/targeted-grt.odb", OUT / "local/targeted.guide"]),
    )


def assert_resize_equivalence():
    liberty = (PLATFORM / "Nangate45_typ.lib").read_text()
    signature = {}
    cells = re.split(r"^  cell \((\w+)\) \{$", liberty, flags=re.M)
    for cell, block in zip(cells[1::2], cells[2::2], strict=True):
        # Read ordered signal pin names/directions, logic functions, and FF state equations.
        signature[cell] = re.findall(
            r"^\s*(?:pin \(\w+\)|ff \([^)]+\)|direction\s*:\s*\w+|"
            r"(?:function|clocked_on|next_state|clear|preset)\s*:\s*\"[^\"]+\")",
            block, re.M,
        )
        signature[cell] = [re.sub(r"\s+", "", line) for line in signature[cell]]
    log = (OUT / "targeted-repair.log").read_text()
    substitutes = re.findall(r"^DFPVU_RESIZE pin=(\S+) from=(\w+) to=\S*/(\w+)$", log, re.M)
    buffers = re.findall(r"^DFPVU_BUFFER pin=(\S+) cell=(\w+) driver=\w+$", log, re.M)
    assert len(substitutes) == 549 and len(buffers) == 53
    for pin, origin, replacement in substitutes:
        assert signature[origin] == signature[replacement], (pin, origin, replacement)
    for pin, buffer in buffers:
        assert signature[buffer] == ['pin(A)', 'direction:input', 'pin(Z)', 'direction:output',
                                     'function:"A"'], (pin, buffer, signature[buffer])
    expected = set((OUT / "targeted-driver-pins.txt").read_text().splitlines())
    assert {row[0] for row in substitutes + buffers} == expected


def main():
    assert_resize_equivalence()
    for tag, timeout, marker, inputs, outputs in records():
        log = OUT / f"{tag}.log"
        exit_file = OUT / f"{tag}.exit"
        script = OUT / f"{tag}.tcl"
        result = int(exit_file.read_text())
        assert result == 0 and marker in log.read_text()
        record = {
            "cwd": str(WORKSPACE),
            "command": ["/usr/bin/time", "-v", "timeout", "--kill-after=15s", timeout,
                        relative(OPENROAD), "-no_init", "-no_splash", "-exit", relative(script)],
            "exit_code": result,
            "stage_completion_marker": marker,
            "inputs_sha256": files_record([*inputs, script]),
            "outputs_sha256": files_record([log, exit_file, *outputs]),
        }
        (OUT / f"{tag}.json").write_text(json.dumps(record, indent=2) + "\n")
        print(f"{tag}: exit {result}, hash manifest stored")


if __name__ == "__main__":
    main()
