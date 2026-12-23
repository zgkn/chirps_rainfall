# Instructions: add CHIRPS v3.0 rainfall to the maps

Written 23 Dec 2026 from what was actually probed and run. "Verified" means a GitHub Actions run read it from CHC's server or
the code was run on it; "inferred" and "not verified" are marked. Do not turn those into facts.

## 1. Task

Use **CHIRPS v3.0 daily rainfall (0.05 degree)** as an extra data source for rainfall maps and statistics over the domain
**84-156E, 12S-50N** (the domain of the GSMaP project `zgkn/sat_rainfall`).

* Do **not** change or disturb the operational GSMaP workflow, branches or Pages site of `zgkn/sat_rainfall`.
* **Reuse the tested code** in `https://github.com/zgkn/chirps_rainfall` (public, branch `main`) instead of rewriting it:
  `chirps_month.py` (functions `url_of`, `download`, `read_crop`, `period_mean`, `domain_mean`, `compare`, `draw`), its tests in
  `tests/`, and the workflows in `.github/workflows/` (`probe-chc.yml`, `plot-month.yml`, `tests.yml`).

## 2. Where the data are (verified)

Base URL: `https://data.chc.ucsb.edu/products/CHIRPS/v3.0/`

No account, key or token. Folder index pages are public HTML listings, so the files that exist can be listed. In the paths
below `{Y}` = yyyy, `{m}` = mm, `{d}` = dd of the day.

| Stream | Path under the base URL | Size / timing (observed) |
|---|---|---|
| final daily, **`sat`** (the stream to use) | `daily/final/sat/{Y}/chirps-v3.0.sat.{Y}.{m}.{d}.tif` | 11-15 MB. A month is complete in the **third week of the next month** (Oct 2026 uploaded 18 Nov, Nov 2026 uploaded 16 Dec) |
| final daily, `rnl` (ERA5 split) | `daily/final/rnl/{Y}/chirps-v3.0.rnl.{Y}.{m}.{d}.tif` | 14-18 MB, same schedule |
| **preliminary** daily | `daily/prelim/sat/{Y}/chirps-v3.0.prelim.{Y}.{m}.{d}.tif` | 11-15 MB. Note `prelim`, not `sat`, in the file name. Newest file uploaded ~2 days after its day |
| official monthly, final | `monthly/global/tifs/chirps-v3.0.{Y}.{m}.tif` | size not recorded (the whole October run, 31 daily files + this one, was 424 MB); used as a cross-check |
| official monthly, preliminary | `prelim/monthly/global/tifs/chirps-v3.0.{Y}.{m}.tif` | path seen in the listing; **not downloaded yet** |
| CHC's own texts | `README-CHIRPSv3.0.txt`, `daily/readme.txt`, `daily/final/readme.txt`, `daily/prelim/readme.txt` | read them; the daily readme explains the daily method |

Example: `https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/sat/2026/chirps-v3.0.sat.2026.10.17.tif`

Also present but **not inspected**: `pentads/`, `dekads/`, `annual/`, `2-monthly/`..`6-monthly/`, `monthly/global/cogs/`, `.../netcdf/`.

**Network.** Some sandboxes block CHC (DNS failure or proxy 403). CHC was reachable from **GitHub Actions runners**. If you are
blocked, run the download in a `workflow_dispatch` workflow and read the result from a branch of the (public) repo; or ask the
user to allow `data.chc.ucsb.edu` and `chc.ucsb.edu`. Do not try to get around a block.

## 3. File format and how to read it (verified)

* GeoTIFF, **global 7200 columns x 2400 rows**, 0.05 degree, EPSG:4326, 180W-180E, **60N-60S**, one band, **float32**.
* The files declare **no no-data value** (`nodata` is null). **Negative values mean no data** (the ocean: CHIRPS is **land
  only**). Treat every negative value as missing. Read the grid, type and no-data from each file; do not hard-code them.
* **Units are not stated** in CHC's README. Treat daily values as mm/day and monthly values as mm/month. Evidence: the sum of the
  31 daily files equals the official monthly file (difference below 0.0005 mm in every cell).
* Crop with rasterio: `from_bounds(84, -12, 156, 50, src.transform)`, rounded to whole cells, gives a window of
  **1240 rows x 1440 columns** = 1,785,600 cells, of which **707,518 (39.6 %) have data**. First cell centre 84.025E, 49.975N.
* The day label is a **UTC calendar day** (about 00:00-24:00 UTC, per CHC's readme).

## 4. What the daily data are (from CHC's readme, read before using)

* CHIRPS is fundamentally a **pentad (5-day) and monthly** product. **Daily values are the pentad total split over the days**
  with IMERG Late V07 (`sat`, available 1998 on) or ERA5 (`rnl`, 1981 on). `sat` and `rnl` therefore **sum to the same pentad and
  monthly totals** and differ only in which day gets the rain.
* Consequences: the mean of the daily files of a whole month **equals the official monthly product / number of days**, so for a
  monthly mean the daily files add nothing; they matter only for timing within the month. The daily files are **not independent**
  daily observations; daily extremes and wet-day counts are redistributed pentad amounts, and an equal split can create
  artificial runs of wet days.
* The preliminary daily product uses the same IMERG-based (`sat`) split and **should be replaced by the final one when it
  appears** (it may be revised). Preliminary uses less quality-controlled station data.
* CHIRPS v2.0 is being retired (last month December 2026): use v3.0 only.

## 5. Algorithm for the mean of a period

1. Input: `start`, `end` (inclusive, UTC days), at most about 93 days.
2. For **each day, in order**: try the **final `sat`** file; if it is not on the server (HTTP 404/403), try the **preliminary**
   file; if neither exists, the day is **missing**. Never take a preliminary file for a day that has a final one.
3. Download one file to a temporary path, crop it (section 3), set negative values to NaN, add it to a running per-cell **sum** and
   a per-cell **count** of days with data, delete the file.
4. **Mean per cell = sum / count** (days with data only). Total per cell = sum. Cells with count 0 stay NaN.
5. **Domain mean** = sum(w*x) / sum(w) over cells with data, with `w = cos(latitude of the cell row centre)`.
6. **Cross-check** (only for a whole calendar month with every day found): crop the official monthly product the same way and
   compare its values with the total of the daily files on cells where both have data (mean, bias %, correlation, max absolute
   difference). Use the final monthly product, or the preliminary one when any preliminary day was used. For any other
   period there is no check.
7. Record which days came from which stream and which were missing. Status is `ok` when no day is missing, `partial` otherwise.

## 6. Be gentle with CHC's server

* One download at a time, at least **0.5 s between requests**, no parallel downloads. Three tries with growing waits, then stop.
* Generic User-Agent without personal details, e.g. `chirps-rainfall-experiment/1.0 (one file at a time, low request rate)`.
* Check the download is complete (compare bytes with `Content-Length`); retry a truncated file.
* Delete files after use; do not commit data files. Do not re-download what you already have.
* The data change at most daily: do not schedule more often than once a day.
* The mixed example in section 9 cost 48 requests and 352 MB. A month costs about 35 requests and 420 MB.

## 7. Plot specification

* `imshow` with `extent=[lon_w, lon_e, lat_s, lat_n]` taken from the cropped window, `origin="upper"`, `interpolation="nearest"`
  (no smoothing), `set_aspect(1/cos(20 degrees))`, longitude and latitude axes, a light grid.
* **No data (ocean) in grey `#e8e8e6`**; values below the first class are transparent.
* Colour classes, one blue ramp (the GSMaP page's), light to dark:
  `#cde2fb #b7d3f6 #9ec5f4 #86b6ef #5598e7 #3987e5 #2a78d6 #1c5cab #184f95 #0d366b`
  * **period mean maps (mm/day)**: class edges `0.5 1 2 3 5 8 12 16 20 30`
  * **single-day maps (mm/day)**, as on the GSMaP page: class edges `1 2 5 10 20 30 50 75 100 150`
* Coastlines: `coastlines.geojson` from the public repo `zgkn/model_forecast` (a GeoJSON; walk it generically:
  FeatureCollection, GeometryCollection, LineString, Polygon rings).
* **The title must say**: "CHIRPS v3.0", the period, `n of N daily files (x final, y PRELIMINARY (may still be revised))`, "land
  only (no ocean data)", and "(incl. preliminary data)" whenever any day is preliminary. **Make sure no text is clipped** (wrap
  the title until it fits; there is a test for this). Colour bar labelled mm/day.
* Optional second panel: the official monthly product / days (whole months only).

## 8. Output

Write `report.json` next to the picture with at least: `period` (start, end, days), `stream`, `status`, `days_used`,
`days_final`, `days_prelim`, `days_missing`, `grid` (shape, resolution, extent, no-data, dtype, CRS), `cells`, `cells_with_data`,
`land_share`, `domain_mean_mm_per_day`, `max_mean_mm_per_day` (value, lat, lon), `total_mm` (max, mean), `per_day` (date, stream,
domain mean), the cross-check, `requests`, `megabytes`, `seconds`. The JSON must be strict (no `NaN`: use null).

## 9. Numbers your implementation must reproduce (same rules, within rounding)

| Run | Result |
|---|---|
| Oct 2026, `sat` only, 31 daily files | cells with data 707,518; **domain mean 2.63 mm/day**; mean total 75.8 mm; max mean cell **46.14 mm/day at 18.175N, 145.875E** (total 1430.5 mm); total vs official monthly: identical (max difference below 0.0005 mm, correlation 1.0) |
| 2026-11-16 to 2026-12-15, `auto` | days 16-30 Nov final (15), 1-15 Dec preliminary (15), none missing; **domain mean 2.573 mm/day**; max mean cell 33.82 mm/day at 3.875S, 134.825E; no cross-check (not a whole month) |

Unverified: the Mariana Islands maximum in October (the daily domain mean also peaks on 17 Oct at 5.2 mm/day) has not been checked
against typhoon records or another dataset.

## 10. Tests

* Use pytest with **synthetic GeoTIFFs (rasterio) served by a local `http.server`**; the tests must **never contact CHC**
  (`tests/conftest.py` points the root at a dead address). Cover: crop placement of a marked cell, no-data handling, mean over days
  with missing days, final-before-preliminary per day, a day in neither stream, period across a year boundary, the cross-check
  choosing the right monthly product, refusal of bad periods before any download, truncated downloads, strict JSON, title fit.
* Prove the tests can fail (break the code on purpose and see them fail), then restore.

## 11. Pitfalls

* Do not assume ocean values, a no-data value, or units: read the file, report what you find.
* Do not present the daily files as independent daily observations (section 4); say when preliminary data are included.
* The newest preliminary days may be **missing in every stream**. Observed: on 23 Dec 02:12 UTC the newest preliminary day was
  15 Dec, uploaded 17 Dec. CHC's readme says preliminary data are available two days after the end of a pentad, so the newest day
  probably advances in 5-day blocks (**inferred, not verified**). Never extrapolate; list such days as missing.
* Mixing final and preliminary days in one mean is allowed only when the output says so (section 7).
* Fix problems found on the way, and say so; do not hide them. Two were found here: a clipped title and `NaN` in JSON.

## 12. Combining or comparing with the GSMaP data (only if asked)

* GSMaP (`zgkn/sat_rainfall`, branch `data`, files `summary.json`, `manifest.json`, `rain.bin.gz`) is **0.1 degree, hourly rate in
  mm/h**, UTC days, domain 84-156E, 12S-50N, row 0 = north. CHIRPS is 0.05 degree, mm/day, land only.
* The grids nest: a 0.1 degree cell is a 2 x 2 block of CHIRPS cells (both start at 84.0E and 50.0N; **inferred from the corner
  coordinates, check it**). Average each 2 x 2 block of CHIRPS and **state the rule for blocks that are partly ocean**. Convert
  GSMaP to mm/day (the mean rate of a complete UTC day x 24) before comparing.
* JAXA's HTTPS service keeps only about a week of GSMaP, so an overlap with CHIRPS exists only for recent days (CHIRPS preliminary)
  unless GSMaP days were stored.

## 13. How to work

* Do the network steps in `workflow_dispatch` workflows on GitHub (the repo is public; read results from the output branch with
  `https://raw.githubusercontent.com/zgkn/chirps_rainfall/<branch>/<file>` or from run annotations via the REST API).
  **Caution:** `raw.githubusercontent.com` serves a cached copy of a branch file for several minutes, even with a cache-busting
  query string, so a re-run can look unchanged. Read the new commit's sha (`GET /repos/zgkn/chirps_rainfall/commits/<branch>`)
  and fetch `https://raw.githubusercontent.com/zgkn/chirps_rainfall/<sha>/<file>`, which is always fresh. **Look at every
  picture you produce** (open the PNG): two defects here (a clipped title, then a map pushed off-centre by a wider figure) were
  only visible in the image.
* Output branches so far: `probe-out` (CHC probe), `plot-out` (October 2026, first run), `plot-2026-11-16_2026-12-15` (mixed run).
  Each run of `plot-month.yml` publishes to its own branch `plot-<period>`.
* Run the tests and the linter (`actionlint`) before pushing; commit small, with the reason in the message.
* Do not ask for or use secrets: nothing here needs one.
