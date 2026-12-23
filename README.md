# chirps_rainfall

An experiment: rainfall maps and area statistics for **southeast Asia and Japan** (84-156E, 12S-50N, the same domain as the
GSMaP-based [sat_rainfall](https://github.com/zgkn/sat_rainfall) project) from **CHIRPS v3.0**, daily `sat` stream, 0.05
degree. This repository is separate on purpose: nothing here touches that project's workflows, branches or Pages site.

## What was found out about CHC's server (probe of 23 Dec 2026, `probe_chc.py`, branch `probe-out`)

Base: `https://data.chc.ucsb.edu/products/CHIRPS/v3.0/`. Folder index pages are public and browsable; no account.

| What | Path | Notes |
|---|---|---|
| final daily, `sat` | `daily/final/sat/<yyyy>/chirps-v3.0.sat.<yyyy>.<mm>.<dd>.tif` | 11-15 MB each; the files of October 2026 were uploaded on 18 Nov |
| final daily, `rnl` (ERA5 split) | `daily/final/rnl/<yyyy>/chirps-v3.0.rnl.<yyyy>.<mm>.<dd>.tif` | |
| preliminary daily | `daily/prelim/sat/<yyyy>/chirps-v3.0.prelim.<yyyy>.<mm>.<dd>.tif` | newest file was uploaded 2 days after its day |
| official monthly | `monthly/global/tifs/chirps-v3.0.<yyyy>.<mm>.tif` (also `cogs/`, `netcdf/`) | used as the check |
| pentads, dekads, annual, 2-6 monthly | `pentads/`, `dekads/`, `annual/`, `N-monthly/` | not used yet |

* Coverage 60N-60S, 180W-180E at 0.05 degree, **land only** (the ocean has no data). Final data are "typically complete during the
  third week of the following month"; the preliminary stream is the one that is close to real time.
* The README of CHC does not state the units or the missing-data value, so `chirps_month.py` reads them from the files and
  reports them (`report.json`).

## Monthly mean map

`chirps_month.py` averages the daily files of a month over the domain (one file at a time, spaced out, each deleted after use),
and draws the map beside the official monthly product / days as a check. Workflow *CHIRPS monthly mean* (manual); the
picture and `report.json` go to the branch `plot-out`.

```
pip install -r requirements.txt pytest
python -m pytest -q                       # synthetic GeoTIFFs and a local server; nothing contacts CHC
python chirps_month.py --month 2026-10 --assets ../model_forecast --out out
```
