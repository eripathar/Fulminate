from __future__ import annotations

import re
from typing import Callable, Pattern


def extract_four_tax_head_row(
    lines: list[str], needle: str, money_pattern: Pattern[str], to_float: Callable[[str], float], round2: Callable[[float], float]
) -> dict[str, float] | None:
    needle_re = re.compile(needle, flags=re.IGNORECASE)
    for index, line in enumerate(lines):
        if not needle_re.search(line):
            continue
        values = money_pattern.findall(" ".join(lines[index:index + 3]))
        if len(values) < 4:
            values = money_pattern.findall(" ".join(lines[max(0, index - 1):index + 6]))
        if len(values) < 4:
            continue
        igst, cgst, sgst, cess = (round2(to_float(value)) for value in values[-4:])
        return {"IGST": igst, "CGST": cgst, "SGST": sgst, "Cess": cess}
    return None
