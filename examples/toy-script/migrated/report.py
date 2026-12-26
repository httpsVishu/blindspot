"""The migrated script. A toy port of legacy/report.sh with six planted differences.

Each difference only shows on one of the inputs in data/, so one case catches one of them.

1. a changed constant       the food tax rate is 0.06 instead of 0.05
2. a dropped row            rows with qty 0 are skipped
3. different rounding       the tax is cut off instead of rounded
4. a new crash              a blank qty raises an error, the old script reads it as 0
5. a reordered column       a note column moves to the end of orders.csv
6. a missing output file    summary.csv is not written when there are no rows
"""

import csv
import os
import sys
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path

CENT = Decimal("0.01")


def main(path: str) -> None:
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        columns = list(reader.fieldnames or [])
        source = list(reader)

    if "note" in columns:  # difference 5
        columns.append(columns.pop(columns.index("note")))

    rows = []
    grand = Decimal(0)
    for record in source:
        qty = int(record["qty"])  # difference 4, a blank qty raises ValueError
        if qty == 0:  # difference 2
            continue
        total = (qty * Decimal(record["price"])).quantize(CENT, ROUND_HALF_UP)
        rate = Decimal("0.06") if record["category"] == "food" else Decimal("0.08")  # difference 1
        tax = (total * rate).quantize(CENT, ROUND_DOWN)  # difference 3
        rows.append([*(record[c] for c in columns), f"{total:.2f}", f"{tax:.2f}"])
        grand += total

    out = Path("out")
    out.mkdir(exist_ok=True)
    with (out / "orders.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow([*columns, "total", "tax"])
        writer.writerows(rows)
    if rows:  # difference 6
        (out / "summary.csv").write_text(
            f"metric,value\nrows,{len(rows)}\ngrand_total,{grand:.2f}\n", encoding="utf-8"
        )
    print(f"processed {len(rows)} rows")
    print(f"worker pid {os.getpid()}")


if __name__ == "__main__":
    main(sys.argv[1])