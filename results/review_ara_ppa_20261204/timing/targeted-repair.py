#!/usr/bin/env python3
"""Pick the output pins reported by the original extracted STA."""

import re

from run import OUT

text = (OUT / "pass1-repair.log").read_text()
electrical = text.split("DFPVU_ELECTRICAL_BEGIN stage=repair-input-extracted", 1)[1]
electrical = electrical.split("DFPVU_ELECTRICAL_END stage=repair-input-extracted", 1)[0]
pins = dict.fromkeys(re.findall(r"^(\S+/\S+)\s+[-\d.]+\s+[-\d.]+\s+[-\d.]+ \(VIOLATED\)$",
                                electrical, re.M))
assert len(pins) == 602
(OUT / "targeted-driver-pins.txt").write_text("\n".join(pins) + "\n")
