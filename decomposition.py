"""Split a change in domestic electricity use into meters and use per meter.

Total domestic consumption is meters x consumption per meter. Between two
years both move, so a fall in a council's total can come from fewer domestic
meters, from lower use per meter, or from a mix. This module splits the change
into those two parts with the midpoint (symmetric) decomposition, so the two
parts add up exactly to the observed change and the result does not depend on
which year is called the baseline.

    change = end - baseline
           = (meters_end - meters_base) * (rate_base + rate_end) / 2   [meters]
           + (rate_end - rate_base) * (meters_base + meters_end) / 2   [intensity]

Descriptive only: a meter effect is not a policy outcome, and neither part is
a causal estimate.
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from ingest import GB
import warehouse


def split_change(meters_base: int, gwh_base: float, meters_end: int, gwh_end: float) -> dict:
    """Meter and intensity parts of the change, in GWh, with the exact identity."""
    if meters_base <= 0 or meters_end <= 0:
        raise ValueError("meter counts must be positive")
    if gwh_base < 0 or gwh_end < 0:
        raise ValueError("consumption must not be negative")
    rate_base = gwh_base * 1_000_000 / meters_base
    rate_end = gwh_end * 1_000_000 / meters_end
    meters = (meters_end - meters_base) * (rate_base + rate_end) / 2 / 1_000_000
    intensity = (rate_end - rate_base) * (meters_base + meters_end) / 2 / 1_000_000
    change = gwh_end - gwh_base
    if abs(meters + intensity - change) > 1e-9 * max(1.0, abs(change)):
        raise AssertionError("decomposition does not add up")
    return {
        "meters_base": meters_base, "meters_end": meters_end,
        "meters_change_pct": 100 * (meters_end - meters_base) / meters_base,
        "rate_base_kwh": rate_base, "rate_end_kwh": rate_end,
        "gwh_base": gwh_base, "gwh_end": gwh_end, "change_gwh": change,
        "meters_effect_gwh": meters, "intensity_effect_gwh": intensity,
    }


def build(rows: list[dict]) -> list[dict]:
    """Apply split_change to each joined area row and keep the bigger driver."""
    out = []
    for row in rows:
        parts = split_change(row["meters_base"], row["gwh_base"], row["meters_end"], row["gwh_end"])
        parts.update({"code": row["code"], "area": row["area"], "region": row["region"]})
        parts["main_driver"] = ("fewer meters" if parts["meters_effect_gwh"] < 0 else "more meters") \
            if abs(parts["meters_effect_gwh"]) >= abs(parts["intensity_effect_gwh"]) else \
            ("lower use per meter" if parts["intensity_effect_gwh"] < 0 else "higher use per meter")
        out.append(parts)
    return out


def totals(areas: list[dict]) -> dict:
    """Sum the parts across authorities; the sums keep the same identity."""
    change = sum(a["change_gwh"] for a in areas)
    meters = sum(a["meters_effect_gwh"] for a in areas)
    intensity = sum(a["intensity_effect_gwh"] for a in areas)
    return {"areas": len(areas), "change_gwh": change, "meters_effect_gwh": meters,
            "intensity_effect_gwh": intensity,
            "share_from_intensity": 100 * intensity / change if change else None}


FIELDS = ("code", "area", "region", "main_driver", "meters_base", "meters_end",
          "meters_change_pct", "rate_base_kwh", "rate_end_kwh", "gwh_base", "gwh_end",
          "change_gwh", "meters_effect_gwh", "intensity_effect_gwh")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("year", type=int, help="end year")
    parser.add_argument("baseline", type=int, help="baseline year")
    parser.add_argument("--database", type=Path, help="existing SQLite file; default is the in-memory snapshot")
    parser.add_argument("--out", type=Path, help="write the per-area table here instead of stdout")
    args = parser.parse_args(argv)
    if args.baseline >= args.year:
        parser.error("baseline must be earlier than the end year")
    try:
        if args.database:
            with closing(sqlite3.connect(args.database)) as db:
                db.row_factory = sqlite3.Row
                areas = build(warehouse.driver(db, args.year, args.baseline))
        else:
            with closing(warehouse.memory_db()) as db:
                areas = build(warehouse.driver(db, args.year, args.baseline))
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"decomposition: {exc}", file=sys.stderr)
        return 1
    areas.sort(key=lambda a: a["intensity_effect_gwh"])
    stream = args.out.open("w", newline="", encoding="utf-8") if args.out else sys.stdout
    try:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(areas)
    finally:
        if args.out:
            stream.close()
    summary = totals(areas)
    print(f"{summary['areas']} authorities, {args.baseline} to {args.year}: "
          f"{summary['change_gwh']:,.0f} GWh change, "
          f"{summary['meters_effect_gwh']:,.0f} GWh from meters and "
          f"{summary['intensity_effect_gwh']:,.0f} GWh from use per meter", file=sys.stderr)
    if args.out:
        print(f"wrote {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
