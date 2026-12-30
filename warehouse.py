"""Load the snapshot into SQLite and query it without a web dependency."""
from __future__ import annotations

import argparse
import csv
import sqlite3
from contextlib import closing
from pathlib import Path

from ingest import AREA_FIELDS, CHUNKS, DATA, FACT_FIELDS, GB, LA_COUNT, YEARS

SCHEMA = '''
PRAGMA foreign_keys = ON;
CREATE TABLE areas (
    code TEXT PRIMARY KEY,
    area TEXT NOT NULL,
    region TEXT NOT NULL
);
CREATE TABLE readings (
    code TEXT NOT NULL REFERENCES areas(code),
    year INTEGER NOT NULL CHECK (year BETWEEN 2015 AND 2025),
    domestic_meters INTEGER NOT NULL CHECK (domestic_meters > 0),
    domestic_gwh REAL NOT NULL CHECK (domestic_gwh >= 0),
    non_domestic_gwh REAL NOT NULL CHECK (non_domestic_gwh >= 0),
    mean_kwh REAL NOT NULL CHECK (mean_kwh >= 0),
    median_kwh REAL NOT NULL CHECK (median_kwh >= 0),
    PRIMARY KEY (code, year)
);
CREATE INDEX readings_year_mean ON readings(year, mean_kwh);
CREATE VIEW energy AS
SELECT a.code, a.area, a.region, r.year, r.domestic_meters,
       r.domestic_gwh, r.non_domestic_gwh, r.mean_kwh, r.median_kwh,
       r.domestic_gwh + r.non_domestic_gwh AS total_gwh
FROM readings r JOIN areas a ON a.code = r.code;
'''


def records(path: Path, fields: tuple[str, ...]):
    with path.open(encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        if tuple(reader.fieldnames or ()) != fields:
            raise ValueError(f'{path.name}: unexpected columns')
        for row in reader:
            if row.keys() != set(fields) or any(row[name] is None for name in fields):
                raise ValueError(f'{path.name}:{reader.line_num}: malformed row')
            yield tuple(row[name] for name in fields)


def populate(db: sqlite3.Connection, data: Path = DATA) -> None:
    db.executescript(SCHEMA)
    with db:
        db.executemany('INSERT INTO areas VALUES (?, ?, ?)', records(data / 'areas.csv', AREA_FIELDS))
        for name, first, last in CHUNKS:
            rows = list(records(data / name, FACT_FIELDS))
            if any(not first <= int(row[1]) <= last for row in rows):
                raise ValueError(f'{name}: year outside declared range')
            db.executemany('INSERT INTO readings VALUES (?, ?, ?, ?, ?, ?, ?)', rows)
        counts = list(db.execute('SELECT year, COUNT(*) FROM readings GROUP BY year ORDER BY year'))
        if counts != [(year, LA_COUNT + 1) for year in YEARS]:
            raise ValueError('snapshot does not have complete area-year coverage')
        if db.execute('SELECT COUNT(*) FROM areas').fetchone()[0] != LA_COUNT + 1:
            raise ValueError('unexpected number of areas')
        if db.execute('SELECT COUNT(*) FROM readings WHERE code = ?', (GB,)).fetchone()[0] != len(YEARS):
            raise ValueError('published national benchmark missing')


def memory_db(data: Path = DATA) -> sqlite3.Connection:
    db = sqlite3.connect(':memory:')
    try:
        populate(db, data)
    except Exception:
        db.close()
        raise
    return db


def trend(db: sqlite3.Connection, code: str, first: int, last: int) -> list[dict]:
    """One local authority plus the official GB series for the same years."""
    cur = db.execute('''SELECT * FROM energy WHERE code IN (?, ?) AND year BETWEEN ? AND ?
                        ORDER BY year, code''', (code, GB, first, last))
    return _dicts(cur)


def compare(db: sqlite3.Connection, year: int, base: int, region: str | None = None) -> list[dict]:
    """Rank by the current mean, with change from a baseline joined by area code."""
    cur = db.execute('''
        SELECT e.code, e.area, e.region, e.year, e.mean_kwh, e.median_kwh,
               e.domestic_meters, e.domestic_gwh, e.non_domestic_gwh, e.total_gwh,
               b.year AS baseline_year, b.mean_kwh AS baseline_mean_kwh,
               e.mean_kwh - b.mean_kwh AS change_kwh,
               100 * (e.mean_kwh - b.mean_kwh) / NULLIF(b.mean_kwh, 0) AS change_pct
        FROM energy e JOIN readings b ON b.code = e.code AND b.year = ?
        WHERE e.year = ? AND e.code != ? AND (? IS NULL OR e.region = ?)
        ORDER BY e.mean_kwh DESC, e.area, e.code''', (base, year, GB, region, region))
    return _dicts(cur)


def driver(db: sqlite3.Connection, year: int, base: int, region: str | None = None) -> list[dict]:
    """Meters and consumption for the same area code in two years."""
    cur = db.execute('''
        SELECT e.code, e.area, e.region,
               b.domestic_meters AS meters_base, b.domestic_gwh AS gwh_base,
               e.domestic_meters AS meters_end, e.domestic_gwh AS gwh_end
        FROM energy e JOIN readings b ON b.code = e.code AND b.year = ?
        WHERE e.year = ? AND e.code != ? AND (? IS NULL OR e.region = ?)
        ORDER BY e.area, e.code''', (base, year, GB, region, region))
    return _dicts(cur)


def _dicts(cur: sqlite3.Cursor) -> list[dict]:
    keys = tuple(c[0] for c in cur.description)
    return [dict(zip(keys, row)) for row in cur]


def build(path: Path, data: Path = DATA) -> None:
    # Refuse to replace an existing file, including aliases.
    with path.open('xb'):
        pass
    try:
        with closing(sqlite3.connect(path)) as db:
            populate(db, data)
    except Exception:
        path.unlink()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='new SQLite database to create')
    args = parser.parse_args()
    try:
        build(args.output)
    except (OSError, ValueError, sqlite3.Error, csv.Error) as exc:
        parser.error(str(exc))
    print(f'Wrote {args.output}. Start with SELECT * FROM energy LIMIT 5;')


if __name__ == '__main__':
    main()
