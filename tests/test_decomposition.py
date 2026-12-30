"""Tests for the meters-versus-use decomposition."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import decomposition as dec
import warehouse


def test_parts_add_up_to_the_change():
    parts = dec.split_change(10_000, 30.0, 11_500, 27.0)
    assert parts["change_gwh"] == pytest.approx(-3.0)
    assert parts["meters_effect_gwh"] + parts["intensity_effect_gwh"] == pytest.approx(-3.0)


def test_result_does_not_depend_on_which_year_is_the_baseline():
    forward = dec.split_change(10_000, 30.0, 11_500, 27.0)
    backward = dec.split_change(11_500, 27.0, 10_000, 30.0)
    assert forward["meters_effect_gwh"] == pytest.approx(-backward["meters_effect_gwh"])
    assert forward["intensity_effect_gwh"] == pytest.approx(-backward["intensity_effect_gwh"])


def test_a_meter_only_change_has_no_intensity_part():
    parts = dec.split_change(10_000, 30.0, 12_000, 36.0)
    assert parts["intensity_effect_gwh"] == pytest.approx(0.0, abs=1e-12)
    assert parts["meters_effect_gwh"] == pytest.approx(6.0)


def test_a_rate_only_change_has_no_meter_part():
    parts = dec.split_change(10_000, 30.0, 10_000, 24.0)
    assert parts["meters_effect_gwh"] == pytest.approx(0.0, abs=1e-12)
    assert parts["intensity_effect_gwh"] == pytest.approx(-6.0)


def test_no_change_gives_two_zero_parts():
    parts = dec.split_change(10_000, 30.0, 10_000, 30.0)
    assert parts["change_gwh"] == parts["meters_effect_gwh"] == parts["intensity_effect_gwh"] == 0


def test_rejects_impossible_counts():
    for base, end in ((0, 10), (10, 0), (-5, 10)):
        with pytest.raises(ValueError):
            dec.split_change(base, 1.0, end, 1.0)
    with pytest.raises(ValueError):
        dec.split_change(10, -1.0, 10, 1.0)


def test_build_names_the_bigger_driver():
    rows = [{"code": "E1", "area": "Fewer meters", "region": "X", "meters_base": 1000, "gwh_base": 10.0,
             "meters_end": 900, "gwh_end": 8.0},
            {"code": "E2", "area": "Rate only", "region": "X", "meters_base": 1000, "gwh_base": 10.0,
             "meters_end": 1000, "gwh_end": 9.0},
            {"code": "E3", "area": "More meters", "region": "X", "meters_base": 1000, "gwh_base": 10.0,
             "meters_end": 1500, "gwh_end": 16.0}]
    built = dec.build(rows)
    assert [row["main_driver"] for row in built] == ["lower use per meter", "lower use per meter", "more meters"]
    assert dec.totals(built)["change_gwh"] == pytest.approx(3.0)
    assert dec.totals(built)["areas"] == 3


def test_real_snapshot_luton_and_national_totals():
    with warehouse.memory_db() as db:
        rows = dec.build(warehouse.driver(db, 2025, 2015))
    assert len(rows) == 350
    luton = next(row for row in rows if row["code"] == "E06000032")
    assert luton["change_gwh"] == pytest.approx(-23.7, abs=0.1)
    assert luton["intensity_effect_gwh"] == pytest.approx(-40.0, abs=0.1)
    assert luton["meters_change_pct"] == pytest.approx(6.0, abs=0.1)
    summary = dec.totals(rows)
    assert summary["change_gwh"] == pytest.approx(-10336, abs=2)
    assert summary["meters_effect_gwh"] == pytest.approx(7464, abs=2)
    assert summary["intensity_effect_gwh"] == pytest.approx(-17800, abs=2)
    assert summary["meters_effect_gwh"] + summary["intensity_effect_gwh"] == pytest.approx(summary["change_gwh"], abs=1e-6)
