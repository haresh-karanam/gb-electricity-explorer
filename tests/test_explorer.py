import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import ingest
import warehouse

LUTON = 'E06000032'


@pytest.fixture
def db():
    with closing(warehouse.memory_db()) as conn:
        yield conn


def test_coverage_keys_and_local_authority_count(db):
    result = db.execute('SELECT COUNT(*), COUNT(DISTINCT code), MIN(year), MAX(year) FROM energy').fetchone()
    assert result == (3861, 351, 2015, 2025)
    assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    assert db.execute('SELECT COUNT(*) FROM readings WHERE code = ?', (ingest.GB,)).fetchone()[0] == 11


def test_luton_trend_includes_official_gb_benchmark(db):
    rows = warehouse.trend(db, LUTON, 2024, 2025)
    assert [(r['year'], r['code']) for r in rows] == [(y, c) for y in (2024, 2025) for c in (LUTON, ingest.GB)]
    assert rows[2]['mean_kwh'] == pytest.approx(3301.493424)
    assert rows[2]['domestic_meters'] == 81276
    assert rows[3]['mean_kwh'] == pytest.approx(3317.380026)
    assert rows[3]['domestic_meters'] == 29545235


def test_rank_and_change_use_authority_codes_and_not_gb(db):
    rows = warehouse.compare(db, 2025, 2015)
    assert len(rows) == 350 and all(r['code'] != ingest.GB for r in rows)
    assert rows[0]['area'] == 'Isles of Scilly'
    assert rows[-1]['area'] == 'South Tyneside'
    luton = next(r for r in rows if r['code'] == LUTON)
    assert luton['baseline_year'] == 2015 and luton['year'] == 2025
    assert luton['baseline_mean_kwh'] == pytest.approx(3808.119128)
    assert luton['change_pct'] == pytest.approx(100 * (3301.493424 - 3808.119128) / 3808.119128)
    assert luton['total_gwh'] == pytest.approx(luton['domestic_gwh'] + luton['non_domestic_gwh'])


def test_region_filter_does_not_add_subtotals(db):
    rows = warehouse.compare(db, 2025, 2024, 'Scotland')
    assert len(rows) == 32 and all(r['code'].startswith('S12') for r in rows)
    assert warehouse.compare(db, 2025, 2024, 'not a region') == []


def test_new_database_is_queryable_and_refuses_overwrite(tmp_path):
    path = tmp_path / 'electricity.sqlite'
    warehouse.build(path)
    with closing(sqlite3.connect(path)) as db:
        assert warehouse.trend(db, LUTON, 2025, 2025)[0]['mean_kwh'] == pytest.approx(3301.493424)
    data = path.read_bytes()
    with pytest.raises(FileExistsError):
        warehouse.build(path)
    assert path.read_bytes() == data


def test_compact_snapshot_rejects_malformed_rows(tmp_path):
    path = tmp_path / 'broken.csv'
    path.write_text('code,area,region\nE000,Demo\n', encoding='utf-8')
    with pytest.raises(ValueError, match='malformed row'):
        list(warehouse.records(path, ingest.AREA_FIELDS))


def test_pinned_source_decoding_and_checksum(tmp_path):
    assert ingest.read_source('Year,LA\n2025,Area’s name\n'.encode('cp1252'))[0]['LA'] == 'Area’s name'
    source = tmp_path / 'wrong.csv'
    source.write_text('wrong', encoding='utf-8')
    with pytest.raises(ValueError, match='SHA-256'):
        ingest._bytes(source, ingest.LA_URL, ingest.LA_SHA)


@pytest.fixture
def sample_fact():
    return {'Domestic_meters_thouasands': '1.2', 'Domestic_consumption_GWh': '3.6',
            'Non_domestic_consumption_GWh': '0.4', 'All_consumption_GWh': '4.0',
            'Domestic_mean_consumption_KWh_per_meter': '3000',
            'Domestic_median_consumption_kWh_per_meter': '2500'}


def test_fact_converts_thousands_to_meter_count(sample_fact):
    assert ingest.fact(sample_fact, LUTON, 2025) == (LUTON, 2025, 1200, '3.6', '0.4', '3000', '2500')


@pytest.mark.parametrize(('field', 'value', 'error'), [
    ('Domestic_meters_thouasands', '1.2345', 'meter count'),
    ('Domestic_mean_consumption_KWh_per_meter', '3050', 'mean does not match'),
    ('All_consumption_GWh', '5', 'do not reconcile'),
    ('Domestic_consumption_GWh', 'NaN', 'non-negative'),
])
def test_rejects_invalid_units_and_values(sample_fact, field, value, error):
    sample_fact[field] = value
    with pytest.raises(ValueError, match=error):
        ingest.fact(sample_fact, LUTON, 2025)


def test_duplicate_source_keys_fail_before_writing(sample_fact):
    row = dict(sample_fact, Year='2025', LA_Code=LUTON, LA='Luton', Region='East')
    with pytest.raises(ValueError, match='duplicate code/year'):
        ingest.normalize([row, row], [])


def test_national_label_guard(sample_fact):
    row = dict(sample_fact, Year='2025', Code=ingest.GB, Region='GB alternate subtotal')
    with pytest.raises(ValueError, match='unexpected scope'):
        ingest.normalize([], [row])


def test_dashboard_defaults_and_filters():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
    assert not app.exception
    assert [m.value for m in app.metric] == ['3,301', '3,317', '81,276']
    app.radio[0].set_value('Compare areas').run()
    assert not app.exception
    assert len(app.dataframe[0].value) == 350
    app.selectbox[2].set_value('Scotland').run()
    assert not app.exception
    assert len(app.dataframe[0].value) == 32
    app.selectbox[1].set_value(2024).run()
    assert not app.exception
    assert {'2024 mean kWh/meter', '2025 mean kWh/meter'} <= set(app.dataframe[0].value.columns)
    app.radio[1].set_value('Change from baseline (%)').run()
    assert not app.exception
    assert any('2024 to 2025' in h.value for h in app.subheader)
    app.radio[0].set_value('Data & methods').run()
    assert not app.exception
    assert 'What the data can tell you' in app.subheader[0].value
