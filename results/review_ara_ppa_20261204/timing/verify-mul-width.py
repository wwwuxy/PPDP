#!/usr/bin/env python3
"""Verify truncation in the coarse RTLIL behind the routed timing checkpoint."""

import json
import re

from run import OUT, PRIOR, files_record

COARSE = PRIOR / "local/physical/coarse.il"
RTL = PRIOR / "local/division-sticky/vsrc/PvuTop.sv"


def main():
    rtl = RTL.read_text()
    assert re.search(r"wire\s+\[55:0\]\s+rawProduct\s*=", rtl)
    assert "rawProduct[55]" in rtl
    text = COARSE.read_text()
    cells = list(re.finditer(
        r'^  attribute \\src "(?P<source>[^"]+)"\n'
        r"  cell \$mul (?P<name>\$\d+)\n(?P<body>.*?)^  end$", text, re.M | re.S
    ))
    assert len(cells) == 8, len(cells)
    truncated = []
    for cell in cells:
        body = cell["body"]
        for port in ("A", "B"):
            assert f"parameter \\{port}_SIGNED 0" in body
            assert f"parameter \\{port}_WIDTH 56" in body
            assert f"connect \\{port} {{ 28'{28 * '0'} " in body
        assert "parameter \\Y_WIDTH 55" in body
        product = re.search(r"^    connect \\Y (\\\S+) \[(?:54:0|126:72)\]$", body, re.M)[1]
        if ".productFixed" in product:
            product = product.replace(".productFixed", ".rawProduct")
            tied_bit = re.search(
                rf"^  connect {re.escape(product)} \{{ 1'0 (\\\S+) \[126:72\] \}}$", text, re.M
            )
        else:
            tied_bit = re.search(rf"^  connect {re.escape(product)} \[55\] 1'0$", text, re.M)
        assert tied_bit is not None, product
        truncated.append({
            "synthesis_cell": cell["name"],
            "frozen_RTL_source": cell["source"],
            "coarse_RTLIL_cell_line": text.count("\n", 0, cell.start()) + 2,
            "coarse_RTLIL_tied_MSB_line": text.count("\n", 0, tied_bit.start()) + 1,
            "unsigned_operand_effective_widths": [28, 28],
            "correct_result_width": 56,
            "coarse_cell_result_width": 55,
            "product_MSB_value": 0,
            "signal": product,
        })
    assert len([row for row in truncated if ".rawProduct" in row["signal"]]) == 4
    artifacts = [COARSE, RTL, OUT / "verify-mul-width.py"]
    result = {
        "qualification": "The measured physical checkpoint is a diagnostic of the legacy miscompiled netlist.",
        "multiplications": truncated,
    }
    witness = OUT / "mul-width-witness.log"
    if witness.is_file():
        assert int((OUT / "mul-width-witness.exit").read_text()) == 0
        assert "rawProduct_bit55=1 result=49000000" in witness.read_text()
        result["frozen_RTL_witness"] = "Posit32 1.5 x 1.5 + 0 gives bit 55 = 1 and payload 0x49000000"
        artifacts += [witness, OUT / "mul-width-build.log", OUT / "mul-width-witness.sv"]
    result["source_sha256"] = files_record(artifacts)
    (OUT / "multiplier-width-audit.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
