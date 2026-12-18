"""Rebuild the checked-in DESNZ release snapshot (standard library only)."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.request import urlopen

PUBLICATION = 'https://www.gov.uk/government/statistics/regional-and-local-authority-electricity-consumption-statistics'
LA_URL = 'https://assets.publishing.service.gov.uk/media/6b21661a151adcdc01d0c834/elec_LA_stacked_2005-2025.csv'
REGION_URL = 'https://assets.publishing.service.gov.uk/media/6b216604e5a4867a05ed26a6/elec_region_stacked_2005-2025.csv'
LA_SHA = '1992e441e5ff30cd6f5e725654beb98964d679123bf9fecff2f12da4e98a0a88'
REGION_SHA = 'd0e5b339d1b2bdfead0bc8283bd8715ff290cdd7aa35bc414513990f9f21538a'
YEARS = tuple(range(2015, 2026))
GB = 'K03000001'
REGIONAL_GB_NAME = 'Great Britain (inc unallocated)'
LA_COUNT = 350
AREA_CODE = re.compile(r'(?:E0[6789]|W06|S12)[0-9]{6}')
DATA = Path(__file__).parent / 'data'
MEASURES = {
    'domestic_meters': 'Domestic_meters_thouasands',  # exact source spelling
    'domestic_gwh': 'Domestic_consumption_GWh',
    'non_domestic_gwh': 'Non_domestic_consumption_GWh',
    'mean_kwh': 'Domestic_mean_consumption_KWh_per_meter',
    'median_kwh': 'Domestic_median_consumption_kWh_per_meter',
}
AREA_FIELDS = ('code', 'area', 'region')
FACT_FIELDS = ('code', 'year', *MEASURES)
CHUNKS = (('readings-2015-2019.csv', 2015, 2019), ('readings-2020-2025.csv', 2020, 2025))


def read_source(data: bytes) -> list[dict[str, str]]:
    # The release uses Windows-1252; accept UTF-8 for local copies and fixtures.
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('cp1252')
    return list(csv.DictReader(io.StringIO(text, newline=''), strict=True))


def number(raw: str) -> Decimal:
    try:
        n = Decimal(raw)
    except (TypeError, InvalidOperation) as exc:
        raise ValueError(f'Expected a numeric value, got {raw!r}') from exc
    if not n.is_finite() or n < 0:
        raise ValueError(f'Expected a finite non-negative value, got {raw!r}')
    return n


def fact(row: dict[str, str], code: str, year: int) -> tuple:
    values = {name: number(row[column]) for name, column in MEASURES.items()}
    count = values['domestic_meters'] * 1000
    if count < 1 or count != count.to_integral_value():
        raise ValueError(f'{code} {year}: invalid domestic meter count')
    total = number(row['All_consumption_GWh'])
    if abs(total - values['domestic_gwh'] - values['non_domestic_gwh']) > Decimal('0.001'):
        raise ValueError(f'{code} {year}: sector totals do not reconcile')
    mean = values['domestic_gwh'] * 1_000_000 / count
    if abs(values['mean_kwh'] - mean) > Decimal('0.02'):
        raise ValueError(f'{code} {year}: mean does not match consumption / meters')
    values['domestic_meters'] = int(count)
    return (code, year, *(format(n, 'f') if isinstance(n, Decimal) else n for n in values.values()))


def normalize(local: list[dict], regional: list[dict]) -> tuple[list[tuple], list[tuple]]:
    areas = {GB: ('Great Britain', 'National benchmark')}
    rows = {}
    seen_by_year: dict[int, set[str]] = defaultdict(set)
    for table, field in ((local, 'LA_Code'), (regional, 'Code')):
        for row in table:
            year = int(row['Year'])
            if year not in YEARS:
                continue
            code = row[field].strip()
            if field == 'Code':
                if code != GB:
                    continue
                if row['Region'] != REGIONAL_GB_NAME:
                    raise ValueError(f'{year}: unexpected scope for national benchmark')
            else:
                if not AREA_CODE.fullmatch(code):
                    raise ValueError(f'{year}: unexpected local authority code {code!r}')
                label = (row['LA'].strip(), row['Region'].strip())
                if not all(label) or areas.setdefault(code, label) != label:
                    raise ValueError(f'{code} {year}: missing or inconsistent area metadata')
            key = (code, year)
            if key in rows:
                raise ValueError(f'duplicate code/year: {code} {year}')
            rows[key] = fact(row, code, year)
            seen_by_year[year].add(code)
    for year in YEARS:
        if len(areas) != LA_COUNT + 1 or seen_by_year[year] != set(areas):
            raise ValueError(f'{year}: release must cover the same {LA_COUNT} authorities plus GB')
    return [(code, *label) for code, label in sorted(areas.items())], sorted(rows.values())


def _bytes(local_file: Path | None, url: str, sha: str) -> bytes:
    if local_file:
        payload = local_file.read_bytes()
    else:
        with urlopen(url, timeout=30) as response:
            payload = response.read(8_000_001)
    if hashlib.sha256(payload).hexdigest() != sha:
        raise ValueError('source SHA-256 does not match the pinned 17 December 2026 release')
    return payload


def write_csv(path: Path, fields: tuple[str, ...], rows) -> None:
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(fields)
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local-source', type=Path)
    parser.add_argument('--region-source', type=Path)
    parser.add_argument('--output', default=DATA, type=Path)
    args = parser.parse_args()
    try:
        local = read_source(_bytes(args.local_source, LA_URL, LA_SHA))
        regional = read_source(_bytes(args.region_source, REGION_URL, REGION_SHA))
        areas, rows = normalize(local, regional)
    except (OSError, ValueError, KeyError, csv.Error) as exc:
        parser.error(str(exc))
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / 'areas.csv', AREA_FIELDS, areas)
    for name, first, last in CHUNKS:
        write_csv(args.output / name, FACT_FIELDS, (r for r in rows if first <= r[1] <= last))
    print(f'{len(areas)-1} authorities + GB; {len(rows):,} area-year records, {YEARS[0]}-{YEARS[-1]}')


if __name__ == '__main__':
    main()
