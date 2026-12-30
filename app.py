"""Run locally with: python -m streamlit run app.py."""
from __future__ import annotations

from contextlib import closing

import altair as alt
import pandas as pd
import streamlit as st

import decomposition
from ingest import GB, LA_COUNT, PUBLICATION, YEARS
from warehouse import compare, driver, memory_db, trend

PALETTE = ['#126a83', '#b35b15']


def chart_trend(frame: pd.DataFrame, labels: list[str]) -> alt.Chart:
    return (alt.Chart(frame).mark_line(point=True, strokeWidth=2.8).encode(
        x=alt.X('year:O', title='Electricity year', axis=alt.Axis(labelAngle=0)),
        y=alt.Y('mean_kwh:Q', title='Mean domestic kWh per meter', scale=alt.Scale(zero=False)),
        color=alt.Color('area:N', title=None, scale=alt.Scale(domain=labels, range=PALETTE)),
        strokeDash=alt.StrokeDash('area:N', legend=None,
                                  scale=alt.Scale(domain=labels, range=[[1, 0], [6, 4]])),
        tooltip=[alt.Tooltip('area:N', title='Area'), alt.Tooltip('year:O', title='Year'),
                 alt.Tooltip('mean_kwh:Q', title='Mean kWh per meter', format=',.0f')],
    ).properties(height=280))


def chart_mix(frame: pd.DataFrame) -> alt.Chart:
    long = frame.melt('year', ['domestic_gwh', 'non_domestic_gwh'],
                      var_name='sector', value_name='gwh')
    long['sector'] = long['sector'].map({'domestic_gwh': 'Domestic', 'non_domestic_gwh': 'Non-domestic'})
    return (alt.Chart(long).mark_bar().encode(
        x=alt.X('year:O', title='Electricity year', axis=alt.Axis(labelAngle=0)),
        y=alt.Y('gwh:Q', title='Electricity consumption (GWh)', stack='zero'),
        color=alt.Color('sector:N', title=None, scale=alt.Scale(range=PALETTE)),
        tooltip=[alt.Tooltip('year:O', title='Year'), alt.Tooltip('sector:N', title='Sector'),
                 alt.Tooltip('gwh:Q', title='Consumption (GWh)', format=',.1f')],
    ).properties(height=240))


def format_table(frame: pd.DataFrame, names: dict[str, str]) -> pd.DataFrame:
    return frame[list(names)].rename(columns=names).round(2)


def download(frame: pd.DataFrame, path: str) -> None:
    st.download_button('Download this table as CSV', frame.to_csv(index=False).encode('utf-8'),
                       file_name=path, mime='text/csv', on_click='ignore')


def area_page(db, choices: dict[str, tuple[str, str]]) -> None:
    code = st.selectbox('Local authority', list(choices),
                        index=next(i for i, c in enumerate(choices) if choices[c][0] == 'Luton'),
                        format_func=lambda c: f'{choices[c][0]} · {choices[c][1]}')
    first, last = st.slider('Electricity years', YEARS[0], YEARS[-1], (YEARS[0], YEARS[-1]))
    frame = pd.DataFrame(trend(db, code, first, last))
    local = frame[frame['code'] == code]
    earlier, current = local.iloc[0], local.iloc[-1]
    national = frame[(frame['code'] == GB) & (frame['year'] == last)].iloc[0]
    st.subheader(f'{current.area}: {last} at a glance')
    a, b, c = st.columns(3)
    a.metric('Mean domestic kWh / meter', f'{current.mean_kwh:,.0f}',
             f'{current.mean_kwh - earlier.mean_kwh:+,.0f} vs {first}' if first < last else None,
             delta_color='off')
    b.metric('GB mean kWh / meter', f'{national.mean_kwh:,.0f}')
    c.metric('Domestic meters', f'{int(current.domestic_meters):,}')
    st.markdown('#### Domestic electricity per meter')
    st.altair_chart(chart_trend(frame, [current.area, 'Great Britain']), width='stretch')
    st.caption('Solid teal: selected authority. Dashed orange: published Great Britain benchmark (not the average of council means). The y-axis does not start at zero.')
    st.markdown('#### Electricity by sector')
    st.altair_chart(chart_mix(local), width='stretch')
    st.caption('GWh measures total energy. Domestic and non-domestic GWh use the same units and are stacked to show their combined total.')
    st.markdown('#### Annual readings')
    st.dataframe(format_table(local, {'year': 'Year', 'domestic_meters': 'Domestic meters',
                                     'mean_kwh': 'Mean kWh/meter', 'median_kwh': 'Median kWh/meter',
                                     'domestic_gwh': 'Domestic GWh', 'non_domestic_gwh': 'Non-domestic GWh'}),
                 hide_index=True, width='stretch')
    download(frame, f'electricity-{code}-{first}-{last}.csv')


def compare_page(db, choices: dict[str, tuple[str, str]]) -> None:
    a, b, c = st.columns(3)
    year = a.selectbox('Comparison year', YEARS[1:], index=len(YEARS) - 2)
    baseline = b.selectbox('Baseline year', [y for y in YEARS if y < year], index=0)
    region = c.selectbox('Region or nation', ['All Great Britain', *sorted({r for _, r in choices.values()})])
    data = compare(db, year, baseline, None if region == 'All Great Britain' else region)
    frame = pd.DataFrame(data)
    metric = st.radio('Chart measure', ('Mean domestic kWh per meter', 'Change from baseline (%)'), horizontal=True)
    field = 'mean_kwh' if metric.startswith('Mean') else 'change_pct'
    direction = st.radio('Show', ('Highest 10', 'Lowest 10'), horizontal=True)
    ordered = frame.sort_values([field, 'area', 'code'], ascending=[direction == 'Lowest 10', True, True])
    chart_data = ordered.head(10).copy()
    chart_data['label'] = chart_data.apply(lambda r: f'{r.area} ({r.code})' if (frame['area'] == r.area).sum() > 1 else r.area, axis=1)
    chart = (alt.Chart(chart_data).mark_bar(cornerRadiusEnd=3).encode(
        y=alt.Y('label:N', sort=chart_data['label'].tolist(), title=None, axis=alt.Axis(labelLimit=210)),
        x=alt.X(f'{field}:Q', title=metric, axis=alt.Axis(tickCount=7, format=',.0f' if field == 'mean_kwh' else '.1f')),
        color=alt.value(PALETTE[0]),
        tooltip=[alt.Tooltip('area:N', title='Authority'), alt.Tooltip('region:N', title='Region'),
                 alt.Tooltip('baseline_mean_kwh:Q', title=f'{baseline} mean kWh/meter', format=',.1f'),
                 alt.Tooltip('mean_kwh:Q', title=f'{year} mean kWh/meter', format=',.1f'),
                 alt.Tooltip('change_pct:Q', title='Change (%)', format='+.1f')],
    ).properties(height=max(150, 28 * len(chart_data))))
    period = f'{baseline} to {year}' if field == 'change_pct' else str(year)
    st.subheader(f'{direction.lower().capitalize()} · {period} · {region}')
    st.altair_chart(chart, width='stretch')
    st.caption(f'{len(frame)} authorities in this slice. Change compares the same area code in {baseline} and {year}; it is not a causal estimate.')
    st.dataframe(format_table(ordered, {'area': 'Local authority', 'region': 'Region',
                                       'baseline_mean_kwh': f'{baseline} mean kWh/meter',
                                       'mean_kwh': f'{year} mean kWh/meter',
                                       'median_kwh': f'{year} median kWh/meter',
                                       'change_kwh': 'Change (kWh/meter)', 'change_pct': 'Change (%)',
                                       'domestic_gwh': 'Domestic GWh', 'non_domestic_gwh': 'Non-domestic GWh'}),
                 hide_index=True, width='stretch')
    region_slug = region.lower().replace(' ', '-')
    download(ordered, f'electricity-{region_slug}-{year}-vs-{baseline}.csv')


def driver_page(db, choices: dict[str, tuple[str, str]]) -> None:
    a, b = st.columns(2)
    year = a.selectbox('End year', YEARS[1:], index=len(YEARS) - 2)
    baseline = b.selectbox('Baseline year', [y for y in YEARS if y < year], index=0)
    region = st.selectbox('Region or nation', ['All Great Britain', *sorted({r for _, r in choices.values()})])
    rows = decomposition.build(driver(db, year, baseline, None if region == 'All Great Britain' else region))
    if not rows:
        st.info('No authorities in this slice.')
        return
    summary = decomposition.totals(rows)
    st.subheader(f'What moved domestic electricity use, {baseline} to {year} · {region}')
    st.write('Total domestic consumption is meters × use per meter. This splits the change in GWh into those two parts, '
             'so a fall from fewer meters is not read as lower use per meter.')
    left, right, last = st.columns(3)
    left.metric('Change in domestic GWh', f'{summary["change_gwh"]:,.0f}')
    right.metric('From the number of meters', f'{summary["meters_effect_gwh"]:,.0f}')
    last.metric('From use per meter', f'{summary["intensity_effect_gwh"]:,.0f}')
    frame = pd.DataFrame(rows)
    direction = st.radio('Show', ('Biggest falls in use per meter', 'Biggest rises in use per meter'), horizontal=True)
    ordered = frame.sort_values(['intensity_effect_gwh', 'area'], ascending=[direction.startswith('Biggest falls'), True])
    chart_data = ordered.head(10).copy()
    chart = alt.Chart(chart_data).mark_bar(cornerRadiusEnd=3).encode(
        y=alt.Y('area:N', sort=chart_data['area'].tolist(), title=None, axis=alt.Axis(labelLimit=210)),
        x=alt.X('intensity_effect_gwh:Q', title='GWh from use per meter',
                axis=alt.Axis(tickCount=7, format=',.0f')),
        color=alt.value(PALETTE[0]),
        tooltip=[alt.Tooltip('area:N', title='Authority'), alt.Tooltip('region:N', title='Region'),
                 alt.Tooltip('change_gwh:Q', title='Total change (GWh)', format=',.1f'),
                 alt.Tooltip('meters_effect_gwh:Q', title='From meters (GWh)', format=',.1f'),
                 alt.Tooltip('intensity_effect_gwh:Q', title='From use per meter (GWh)', format=',.1f'),
                 alt.Tooltip('meters_change_pct:Q', title='Meters change (%)', format='+.1f')],
    ).properties(height=max(150, 28 * len(chart_data)))
    st.altair_chart(chart, width='stretch')
    st.caption('The two parts add up to the change for each authority. A meter effect is not a policy outcome, and neither part is a causal estimate.')
    st.dataframe(format_table(ordered, {'area': 'Local authority', 'region': 'Region',
                                       'main_driver': 'Bigger driver',
                                       'change_gwh': 'Change (GWh)',
                                       'meters_effect_gwh': 'From meters (GWh)',
                                       'intensity_effect_gwh': 'From use per meter (GWh)',
                                       'meters_change_pct': 'Meters change (%)',
                                       'rate_base_kwh': f'{baseline} kWh/meter',
                                       'rate_end_kwh': f'{year} kWh/meter'}),
                 hide_index=True, width='stretch')
    download(ordered[list(decomposition.FIELDS)], f'electricity-drivers-{year}-vs-{baseline}.csv')


def about_page() -> None:
    st.subheader('What the data can tell you')
    st.markdown(f'''
- **Coverage:** {LA_COUNT} local authorities in England, Scotland and Wales, and the published Great Britain benchmark, 2015–2025. Northern Ireland is outside this release.
- **Units:** kWh per meter is not kWh per household. GWh is total consumption; 1 GWh is 1,000,000 kWh. The mean and median are the values published by DESNZ.
- **Benchmark:** the Great Britain series includes unallocated meter records. The national line is not a simple mean of the displayed authorities.
- **Timing:** the electricity year varies by meter type. The 2025 non-half-hourly window ran Feb 2025–Jan 2026; the half-hourly window ran Jan–Dec 2025.
- **Limits:** metered electricity is not all energy use. It does not measure bills, prices, emissions or how efficient the buildings are. A change in an area is not evidence that a particular policy caused it.
- **Release:** [DESNZ subnational electricity consumption statistics]({PUBLICATION}), published 17 December 2026. Data reused under the Open Government Licence v3.0.
''')


st.set_page_config(page_title='GB Electricity Explorer', page_icon='⚡', layout='wide')
st.caption('DESNZ OPEN DATA  /  2015–2025')
st.title('Great Britain Electricity Explorer')
st.write('Explore how metered electricity use has changed across local authorities in England, Scotland and Wales.')
mode = st.radio('Explore', ('Area trends', 'Compare areas', 'What drove the change', 'Data & methods'), horizontal=True)
if mode == 'Data & methods':
    about_page()
else:
    with closing(memory_db()) as db:
        choices = {code: (name, region) for code, name, region in db.execute(
            'SELECT code, area, region FROM areas WHERE code != ? ORDER BY area, code', (GB,))}
        if mode == 'Area trends':
            area_page(db, choices)
        elif mode == 'Compare areas':
            compare_page(db, choices)
        else:
            driver_page(db, choices)
