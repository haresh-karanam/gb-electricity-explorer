# Great Britain Electricity Explorer

An interactive data app for comparing electricity use in **350 local authorities** in England, Scotland and Wales from **2015 to 2025**. It combines public government data, a reproducible Python import, SQLite analysis, and a Streamlit dashboard with downloadable results.

**A first finding:** In 2025, domestic meters in Luton averaged **3,301 kWh**, just below the published Great Britain mean of **3,317 kWh**. Luton's median was **2,532 kWh**. These are published estimates per meter, not per household or measures of energy efficiency.

## Run locally on a Mac

Use Python 3.10 or later. The app uses a copy of the data in this repository, so it needs no downloads at runtime after installing packages. There is no account, API key or hosted service to set up.

```bash
git clone https://github.com/haresh-karanam/gb-electricity-explorer.git
cd gb-electricity-explorer
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1
```

Open the local address printed in the terminal (normally `http://127.0.0.1:8501`).

1. **Area trends:** pick a council and time span. Compare annual mean domestic kWh per meter to Great Britain and view domestic vs non-domestic consumption in GWh.
2. **Compare areas:** choose a region, year and baseline. Rank by mean kWh per domestic meter or by percentage change from baseline. The table and chart tooltips show both starting and ending domestic means. Export all filtered rows, not only the bars shown. Each comparison CSV row includes `baseline_year`, `baseline_mean_kwh` and `year`, so the change can still be traced after the file is shared or renamed.
3. **What drove the change:** split the change in domestic consumption between the number of meters and use per meter, per authority, with the two parts adding up to the observed change. Export the table as CSV.
4. **Data & methods:** see the source, units and interpretation limits.

## The data pipeline

```text
Pinned DESNZ local-authority + regional CSVs
      ↓ ingest.py  (verify checksums, decode, validate, convert units)
Compact snapshot: 351 areas × 11 years (including the separate GB benchmark)
      ↓ warehouse.py  (load primary-keyed SQLite tables and build the energy view)
SQL trend and ranking queries → Streamlit charts, tables and CSV export
```

`data/areas.csv` maps each code to a name and region. The two `data/readings-*.csv` files store the same measures for disjoint ranges of years: domestic meter count, domestic and non-domestic GWh, and published domestic mean and median kWh per meter. The pipeline converts DESNZ's meter counts from thousands to counts, validates that sector totals reconcile and checks reported mean against domestic consumption divided by meter count within the precision of the release. It rejects duplicate codes and missing authority-years rather than quietly filling them. The versioned codes in this release give the same 350 local authorities for 2015–2025.

The dashboard uses an in-memory SQLite database. To explore the same data in a persistent database:

```bash
python warehouse.py electricity.sqlite
sqlite3 -header -column electricity.sqlite
```

```sql
SELECT year, area, ROUND(mean_kwh) AS mean_kwh_per_meter
FROM energy
WHERE code IN ('E06000032', 'K03000001') AND year >= 2021
ORDER BY year, code;
```

To reproduce the snapshot from the original release files (requires internet):

```bash
python ingest.py --output /tmp/gb-electricity-rebuilt
diff -r data /tmp/gb-electricity-rebuilt
```

The download is pinned by SHA-256 to the two CSVs from the **17 December 2026** release. If either is revised, the script stops instead of silently mixing vintages. The source URLs and hashes are in `ingest.py`. SQL query and input-validation tests do not download anything.

```bash
python -m pip install pytest
python -m pytest -q
```

## What moved domestic electricity use

Total domestic consumption is meters × use per meter. Between 2015 and 2025 both moved, so a fall in one council can be fewer meters, lower use per meter, or a mix of the two. The **What drove the change** view, and `decomposition.py` on the command line, split the change into those two parts:

```bash
python decomposition.py 2025 2015 --out drivers.csv     # end year, baseline year
```

It uses the midpoint (symmetric) split, so the parts add up exactly to the change and swapping the baseline gives the same answer with the opposite sign. It is descriptive: a meter effect is not a policy outcome and neither part is a causal estimate.

Across the 350 authorities, 2015 to 2025:

| Measure | Change |
|---|---:|
| Domestic consumption | −10,336 GWh |
| Of which: the number of domestic meters | +7,464 GWh |
| Of which: use per meter | −17,800 GWh |

The national fall is entirely lower use per meter; the growing number of domestic meters worked the other way. Luton is the same story at council level: −23.7 GWh in total, of which +16.3 GWh from 6.0% more domestic meters and −40.0 GWh from lower use per meter. A single recent year behaves differently: 2023 to 2024 was +1,152 GWh across the same authorities, 819 GWh of it from use per meter and 333 GWh from meters.

The test suite checks the identity holds, that the split is symmetric, that a meter-only change leaves no intensity part, and the real 2015→2025 totals above.

## Interpretation

- This is metered electricity, not electricity generated, all household energy, electricity bills or carbon emissions. Household and meter counts are not interchangeable.
- The benchmark is the official Great Britain series including unallocated meters, not a simple mean of local-authority averages. The ranking excludes national and regional subtotals. Inner and Outer London are separate as labelled in the authority table.
- These are electricity years. The 2025 non-half-hourly readings cover February 2025 to January 2026, while half-hourly readings cover January to December 2025.
- The 2025 release revises back years. Compare within this pinned release before comparing numbers with an earlier publication. Changes and rankings describe the data; they do not identify causes.

## Data source and attribution

Contains public sector information from the UK Department for Energy Security and Net Zero (DESNZ), [Regional and local authority electricity consumption statistics](https://www.gov.uk/government/statistics/regional-and-local-authority-electricity-consumption-statistics), 2025 tables released 17 December 2026, licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The snapshot is a subset and formatting conversion of the [local authority CSV](https://assets.publishing.service.gov.uk/media/6b21661a151adcdc01d0c834/elec_LA_stacked_2005-2025.csv) and the official benchmark in the [regional CSV](https://assets.publishing.service.gov.uk/media/6b216604e5a4867a05ed26a6/elec_region_stacked_2005-2025.csv).

The code, documentation and checks were produced with an AI assistant and verified by the assistant on 18 December 2026 on Linux (Python 3.10.12, Streamlit 1.65.0). The Mac instructions were not tested on a Mac. For a walkthrough, trace one Luton row from the source into SQLite and explain why the Great Britain benchmark isn't an average of councils.

On 23 December 2026 the assistant checked the comparison update with 15 tests and a Chromium export check on Linux (Python 3.10.12). On 30 December 2026 the assistant added the meters-versus-use split and checked it with 23 tests and the rendered dashboard page on the same setup.
