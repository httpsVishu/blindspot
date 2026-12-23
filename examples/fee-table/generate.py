"""Generate the synthetic fee-table demo data. Public and synthetic only, no real data.
"""

from __future__ import annotations

import csv
import json
import random
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from pathlib import Path

CONTRACTS = [
    "CL", "NG", "HO", "RB", "GC", "SI", "HG", "ZC", "ZS", "ZW",
    "ES", "NQ", "YM", "RTY", "ZN", "ZB", "6E", "6J", "6B", "6A",
]
MONTHS = [f"2026-{month:02d}" for month in range(1, 11)]
DECLARED = {"CL", "NG"}
DROPPED = ("HG", "2026-07")

CENT = Decimal("0.01")
MILLI = Decimal("0.001")

Row = dict[str, Decimal | str]


def base_rows() -> list[Row]:
    rng = random.Random(20261221)
    rows: list[Row] = []
    for contract in CONTRACTS:
        for month in MONTHS:
            fee = Decimal(rng.randrange(200, 2000)) * Decimal("0.005")
            rows.append({"contract": contract, "month": month, "fee": fee})
    return rows


def current_rows() -> list[Row]:
    rows = base_rows()
    for row in rows:
        row["billed"] = Decimal(row["fee"]).quantize(CENT, ROUND_HALF_UP)
    return rows


def candidate_rows() -> list[Row]:
    rows: list[Row] = []
    for row in base_rows():
        if (row["contract"], row["month"]) == DROPPED:
            continue
        fee = Decimal(row["fee"])
        if row["contract"] in DECLARED:
            fee = (fee * Decimal("1.10")).quantize(MILLI, ROUND_HALF_UP)
        row["fee"] = fee
        row["billed"] = fee.quantize(CENT, ROUND_HALF_EVEN)
        rows.append(row)
    return rows


def write_snapshot(
    folder: Path, rows: list[Row], *, seed: int, run_id: str, generated_at: str, total: Decimal
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    shuffled = list(rows)
    random.Random(seed).shuffle(shuffled)
    with (folder / "fees.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["contract", "month", "fee", "billed", "run_id"])
        for row in shuffled:
            writer.writerow(
                [row["contract"], row["month"], f"{Decimal(row['fee']):.3f}",
                 f"{Decimal(row['billed']):.2f}", run_id]
            )
    summary = {"generated_at": generated_at, "currency": "USD", "totals": {"fee": float(total)}}
    (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


def total_fee(rows: list[Row]) -> Decimal:
    return sum((Decimal(row["fee"]) for row in rows), Decimal(0))


def main(out: Path) -> None:
    current, candidate = current_rows(), candidate_rows()
    write_snapshot(out / "current_a", current, seed=1, run_id="run-1a2b3c",
                   generated_at="2026-12-21T09:00:00Z", total=total_fee(current))
    write_snapshot(out / "current_b", current, seed=2, run_id="run-9d8e7f",
                   generated_at="2026-12-21T09:00:07Z", total=total_fee(current))
    write_snapshot(out / "candidate", candidate, seed=3, run_id="run-4c5d6e",
                   generated_at="2026-12-21T09:05:30Z", total=total_fee(candidate))
    write_snapshot(out / "candidate_stale_summary", candidate, seed=3, run_id="run-4c5d6e",
                   generated_at="2026-12-21T09:05:30Z", total=total_fee(current))


if __name__ == "__main__":
    main(Path(__file__).parent)