# Instructions: download CHIRPS v3.0 daily rainfall files

Written 23 Dec 2026 from what was actually probed and run. "Verified" means a GitHub Actions run read it from CHC's server.
"Inferred" and "not verified" are marked: do not turn them into facts.

## 1. Task (downloading only)

Write a downloader. **Input:** a period `start`..`end` (UTC days, both inclusive, at most about 93 days), an output directory, and
optionally the stream order. **Output:** for every day of the period, the CHIRPS v3.0 **daily GeoTIFF** saved unchanged in the
output directory, plus a `manifest.json` that says what was saved. **Nothing else:** no cropping, scaling, averaging, plotting or
comparison; other scripts do that. Save the bytes exactly as received.

A tested reference for the download part is in `https://github.com/zgkn/chirps_rainfall` (public, branch `main`), file
`chirps_month.py`: functions `url_of`, `download` (retries, completeness check, polite spacing) and the per-day choice inside
`period_mean`. Reuse the idea, not the rest of that file (it also crops and averages).

## 2. Where the files are (verified)

Base URL: `https://data.chc.ucsb.edu/products/CHIRPS/v3.0/`. No account, key or token. In the paths `{Y}` = yyyy, `{m}` = mm,
`{d}` = dd of the day.

| Stream | Path under the base URL | Observed |
|---|---|---|
| **final**, `sat` (first choice) | `daily/final/sat/{Y}/chirps-v3.0.sat.{Y}.{m}.{d}.tif` | 11-15 MB. A month is complete in the **third week of the next month** (Oct 2026 uploaded 18 Nov; Nov 2026 uploaded 16 Dec) |
| **preliminary** (second choice) | `daily/prelim/sat/{Y}/chirps-v3.0.prelim.{Y}.{m}.{d}.tif` | 11-15 MB. The file name says `prelim`, not `sat`. Newest file uploaded about 2 days after its day |
| final, `rnl` (ERA5-based split, only if asked) | `daily/final/rnl/{Y}/chirps-v3.0.rnl.{Y}.{m}.{d}.tif` | 14-18 MB, same schedule as `sat` |
| official monthly, final (optional) | `monthly/global/tifs/chirps-v3.0.{Y}.{m}.tif` | for a whole calendar month; size not recorded |
| official monthly, preliminary (optional) | `prelim/monthly/global/tifs/chirps-v3.0.{Y}.{m}.tif` | path seen in the listing, **not downloaded yet** |
| CHC's texts (optional, small) | `README-CHIRPSv3.0.txt`, `daily/readme.txt`, `daily/final/readme.txt`, `daily/prelim/readme.txt` | explain the products |

Example: `https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/sat/2026/chirps-v3.0.sat.2026.10.17.tif`

Check values (HEAD, as of 23 Dec 2026), to test your URLs: `daily/final/sat/2026/chirps-v3.0.sat.2026.10.01.tif` = 14,734,584 bytes;
`...10.15.tif` = 13,181,362; `...10.31.tif` = 11,677,588. Preliminary `chirps-v3.0.prelim.2026.10.01.tif` = 14,547,642 bytes.

Folder index pages are public HTML listings (verified): `daily/final/sat/2026/` listed 334 files, `daily/prelim/sat/2026/` 349.

## 3. Which file for which day

For **each day, in order**: use the **final `sat`** file if it exists; otherwise the **preliminary** file; if neither exists the
day is **missing** (report it, never invent or extrapolate). Never take a preliminary file for a day that has a final one.

* **Finding out what exists** (choose one): (a) fetch the index page of each stream and year once (`daily/final/sat/{Y}/`,
  `daily/prelim/sat/{Y}/`), read the file names from the `href="..."` links, and decide every day from that: about 2 requests per
  year instead of one probe per day; or (b) try the final URL and treat **HTTP 404 and 403 as "not there"** (not as an error), then
  try the preliminary URL. The reference implementation uses (b): the 30-day example below cost 15 wasted 404 requests.
* A month's final files normally appear **all at once** (third week of the next month), so a period that reaches into the
  current or previous month usually has final days first and preliminary days at the end.
* **Newest days may exist in no stream.** On 23 Dec 02:12 UTC the newest preliminary day was 15 Dec (uploaded 17 Dec). CHC's readme
  says preliminary data come two days after the end of a pentad (5-day block), so the newest available day probably advances in
  5-day steps (**inferred, not verified**). Just report such days as missing.
* Preliminary files **may be revised and are replaced by the final ones**. If a day was saved as preliminary earlier and the final
  file now exists, download the final one and update the manifest (say so in the manifest).

## 4. How to download (be gentle: the server is shared)

* **One file at a time**, at least **0.5 s between any two requests**, no parallel downloads.
* Generic User-Agent without personal details, e.g. `chirps-rainfall-experiment/1.0 (one file at a time, low request rate)`.
* Plain HTTPS GET, stream to disk in chunks (do not hold 15 MB files in memory if avoidable). Write to `name.part`, check, then
  rename to the final name, so a broken file never has the right name.
* **Completeness:** compare the bytes received with the `Content-Length` header; a mismatch is a failure. Optionally check that
  the file starts with a TIFF signature (`II*\x00`, `MM\x00*`, or BigTIFF `II+\x00`) and, if rasterio is available, that it opens
  as 7200 x 2400 float32.
* **Retries:** up to 3 tries with growing waits (2, 4, 6 s) for timeouts, connection errors, truncated bodies, 5xx and 429 (wait
  longer after 429). 404/403 are not retried. After the last failure, stop with the error; do not loop.
* **Do not download what you already have:** skip a day whose local file exists and whose size equals the server's
  `Content-Length`; do not re-run more than about once a day (CHC publishes at most daily).
* Do not commit the data files to git; they are 12-15 MB each. Keep ~15 MB of disk per day.
* Cost to expect: 31 daily files plus the monthly file and 3 small texts = 424 MB, 35 requests; the 30-day example in section 9
  (15 final + 15 preliminary, found by probing 404s) = 352 MB, 48 requests, 48 s.

## 5. What to write

Files: the server's own file name, unchanged, flat in the output directory (it already says the stream:
`chirps-v3.0.sat.2026.10.17.tif`, `chirps-v3.0.prelim.2026.12.01.tif`).

`manifest.json` (strict JSON, no `NaN`), at least these fields (the values below are illustrative):

```json
{
  "period": {"start": "2026-11-16", "end": "2026-12-15", "days": 30},
  "stream_order": ["sat", "prelim"],
  "generated_at": "2026-12-23T02:30:00Z",
  "days": [
    {"date": "2026-11-30", "stream": "sat", "url": "https://.../chirps-v3.0.sat.2026.11.30.tif",
     "file": "chirps-v3.0.sat.2026.11.30.tif", "bytes": 11433944, "last_modified": "Wed, 16 Dec 2026 21:21:00 GMT",
     "sha256": "...", "downloaded_now": true},
    {"date": "2026-12-01", "stream": "prelim", "url": "...", "file": "chirps-v3.0.prelim.2026.12.01.tif", "bytes": 0,
     "last_modified": "...", "sha256": "...", "downloaded_now": false, "replaced_prelim_by_final": false}
  ],
  "days_missing": [],
  "days_final": 15, "days_prelim": 15,
  "requests": 48, "megabytes_downloaded": 352.2, "seconds": 48
}
```

`last_modified` (from the response headers) tells when a file was produced and lets later runs notice a revised preliminary
file. The status is "complete" only when no day is missing; otherwise say which days are missing and why (404 in both streams).

## 6. What the files are (reference for the scripts that read them; do not process them here)

* GeoTIFF, **global 7200 columns x 2400 rows**, 0.05 degree, EPSG:4326, 180W-180E, **60N-60S**, one band, **float32**.
* **No no-data value is declared**; **negative values mean no data** (ocean: CHIRPS is **land only**).
* **Units are not stated** in CHC's README: treat daily values as mm/day (the sum of the 31 daily files of a month equals the official
  monthly file to within 0.0005 mm, which supports this).
* The day label is a UTC calendar day. The daily values are the CHIRPS pentad totals split over the days (with IMERG for `sat`,
  ERA5 for `rnl`), so they are not independent daily observations; the preliminary ones are less quality-controlled.
* CHIRPS v2.0 is being retired (last month December 2026): use v3.0 only.

## 7. Network

Some sandboxes block CHC (DNS failure or proxy 403). CHC was reachable from **GitHub Actions runners**. If you are blocked, run the
download in a `workflow_dispatch` workflow and publish the manifest (not the data) to a branch; or ask the user to allow
`data.chc.ucsb.edu` and `chc.ucsb.edu`. Do not try to get around a block.

## 8. Tests for the downloader

Use pytest and a **local `http.server`** serving small fake files; the tests must **never contact CHC** (make the base URL
configurable and point it at a dead address by default in `tests/conftest.py`). Cover: final preferred over preliminary on the
same day; preliminary used when the final is 404; a day in neither stream is reported missing; a 404 is not retried but a 503 is
(3 tries); a truncated body (server closes early) is retried and no `.part` file is left behind; existing complete files are
skipped (no request); a preliminary day is replaced when the final appears; a period across a year boundary uses the right year
folder; bad periods (end before start, more than the limit) are refused before any request; requests are at least 0.5 s apart
and carry the User-Agent. Break the code on purpose to see that the tests can fail, then restore it.

## 9. Example to reproduce

`2026-11-16` to `2026-12-15`, order `sat`, `prelim`: days 16-30 Nov come from `daily/final/sat/2026/` (15 files), days 1-15 Dec
from `daily/prelim/sat/2026/` (15 files), none missing, 352 MB. For `2026-10-01` to `2026-10-31` all 31 files come from the final
`sat` folder (424 MB with the monthly file and three small texts).
