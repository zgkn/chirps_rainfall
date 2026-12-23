#!/usr/bin/env python3
"""Mean daily rainfall of one month from CHIRPS v3.0 daily files, over the domain of the sat_rainfall project.

    python chirps_month.py --month 2026-10 --out out --assets ../model_forecast

For every day of the month the global daily GeoTIFF of the chosen stream is downloaded (one at a time, spaced out, deleted
after use), cropped to 84-156E, 12S-50N and averaged. As a check the official CHC monthly product of the same month is cropped
the same way and compared. Writes <out>/chirps_<month>_mean.png and <out>/report.json.

Streams (folders of https://data.chc.ucsb.edu/products/CHIRPS/v3.0/):
  sat      daily/final/sat/<yyyy>/chirps-v3.0.sat.<yyyy>.<mm>.<dd>.tif        final, complete in the 3rd week of the next month
  rnl      daily/final/rnl/<yyyy>/chirps-v3.0.rnl.<yyyy>.<mm>.<dd>.tif        final, ERA5-based daily split
  prelim   daily/prelim/sat/<yyyy>/chirps-v3.0.prelim.<yyyy>.<mm>.<dd>.tif    preliminary, about 2 days after the day
The grid, the missing-data value and the data type are read from the files, not assumed.
"""
import argparse
import calendar
import datetime as dt
import http.client
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

ROOT = os.environ.get("CHIRPS_ROOT", "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/")
USER_AGENT = "chirps-rainfall-experiment/1.0 (one file at a time, low request rate)"
INTERVAL = 0.5                                                            # seconds between two requests
DOMAIN = (84.0, -12.0, 156.0, 50.0)                                       # west, south, east, north: as sat_rainfall
STREAMS = {"sat": "daily/final/sat/{Y}/chirps-v3.0.sat.{Y}.{m}.{d}.tif",
           "rnl": "daily/final/rnl/{Y}/chirps-v3.0.rnl.{Y}.{m}.{d}.tif",
           "prelim": "daily/prelim/sat/{Y}/chirps-v3.0.prelim.{Y}.{m}.{d}.tif"}
MONTHLY = "monthly/global/tifs/chirps-v3.0.{Y}.{m}.tif"
TEXTS = ["daily/readme.txt", "daily/final/readme.txt", "daily/prelim/readme.txt"]
# mean daily rain (mm/day) classes, in the blue ramp of the sat_rainfall page
BINS = [0.5, 1, 2, 3, 5, 8, 12, 16, 20, 30]
COLORS = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#5598e7", "#3987e5", "#2a78d6", "#1c5cab", "#184f95", "#0d366b"]
STATS = {"requests": 0, "bytes": 0}
_last = [0.0]


def pace():
    wait = _last[0] + INTERVAL - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.monotonic()
    STATS["requests"] += 1


def url_of(pattern, day, root=None):
    return (root or ROOT).rstrip("/") + "/" + pattern.format(Y=f"{day.year:04d}", m=f"{day.month:02d}", d=f"{day.day:02d}")


def download(url, dest, timeout=180):
    """Save a URL to `dest`; None when the server says 404/403 (the file is not there); raises after 3 failed tries."""
    last = None
    for i in range(3):
        pace()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout) as r, \
                    open(dest, "wb") as f:
                n = 0
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    n += len(chunk)
                want = r.headers.get("Content-Length")
            if want and int(want) != n:
                raise OSError(f"truncated download: {n} of {want} bytes")
            STATS["bytes"] += n
            return n
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            last = e
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            last = e
        time.sleep(2 * (i + 1))
    raise last


def read_crop(path, bounds=DOMAIN):
    """(array float32 with NaN where there is no data, meta) of the part of a GeoTIFF inside bounds (west, south, east, north)."""
    import rasterio
    from rasterio.windows import Window, from_bounds, transform as window_transform
    with rasterio.open(path) as src:
        w = from_bounds(*bounds, transform=src.transform)
        win = Window(int(round(w.col_off)), int(round(w.row_off)), int(round(w.width)), int(round(w.height)))
        a = src.read(1, window=win).astype("float32")
        t = window_transform(win, src.transform)
        nodata, dtype, crs, shape = src.nodata, src.dtypes[0], str(src.crs), src.shape
    if nodata is not None:
        a[a == np.float32(nodata)] = np.nan
    a[a < 0] = np.nan                                                    # rain cannot be negative: any other flag value
    meta = {"nodata": nodata, "dtype": dtype, "crs": crs, "global_shape": list(shape), "d": round(t.a, 6),
            "lon_w": round(t.c, 6), "lat_n": round(t.f, 6), "lon_e": round(t.c + a.shape[1] * t.a, 6),
            "lat_s": round(t.f + a.shape[0] * t.e, 6)}
    return a, meta


def domain_mean(a, meta):
    """Mean over the cells with data, weighted by cos(latitude)."""
    lat = meta["lat_n"] - (np.arange(a.shape[0]) + 0.5) * meta["d"]
    w = np.cos(np.radians(lat))[:, None] * np.ones((1, a.shape[1]))
    ok = np.isfinite(a)
    return float((a[ok] * w[ok]).sum() / w[ok].sum()) if ok.any() else None


def month_mean(root, stream, year, month, work, bounds=DOMAIN):
    """Mean of the daily files of a month. Returns a dict: mean/total/count fields, per-day numbers, days that were missing."""
    s = c = meta = None
    per_day, missing = [], []
    for d in range(1, calendar.monthrange(year, month)[1] + 1):
        day = dt.date(year, month, d)
        tif = Path(work) / f"day{d:02d}.tif"
        if download(url_of(STREAMS[stream], day, root), tif) is None:
            missing.append(d)
            continue
        a, m = read_crop(tif, bounds)
        tif.unlink()
        if s is None:
            s, c, meta = np.zeros(a.shape, "float64"), np.zeros(a.shape, "int16"), m
        elif a.shape != s.shape:
            raise ValueError(f"{day}: the cropped grid changed from {s.shape} to {a.shape}")
        ok = np.isfinite(a)
        s[ok] += a[ok]
        c[ok] += 1
        per_day.append({"day": d, "domain_mean_mm": None if not ok.any() else round(domain_mean(a, m), 3),
                        "cells_with_data": int(ok.sum())})
    if s is None:
        return {"used": 0, "missing": missing}
    return {"used": len(per_day), "missing": missing, "per_day": per_day, "meta": meta, "count": c,
            "mean": np.where(c > 0, s / np.maximum(c, 1), np.nan).astype("float32"),
            "total": np.where(c > 0, s, np.nan).astype("float32")}


def lines_of(gj):
    out = []

    def walk(o):
        if not isinstance(o, dict):
            return
        t = o.get("type")
        if t == "FeatureCollection":
            [walk(f) for f in o.get("features", [])]
        elif t == "Feature":
            walk(o.get("geometry"))
        elif t == "GeometryCollection":
            [walk(g) for g in o.get("geometries", [])]
        elif t == "LineString":
            out.append(np.asarray(o["coordinates"], float))
        elif t in ("MultiLineString", "Polygon"):
            out.extend(np.asarray(c, float) for c in o["coordinates"])
        elif t == "MultiPolygon":
            out.extend(np.asarray(r, float) for poly in o["coordinates"] for r in poly)

    walk(gj)
    return [l for l in out if l.ndim == 2 and len(l) > 1]


def draw(left, right, meta, title, subtitle, left_label, right_label, coast, out_png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap
    cmap = ListedColormap(["#ffffff00"] + COLORS)
    cmap.set_bad("#ffffff00")
    norm = BoundaryNorm([0] + BINS + [1e9], cmap.N)
    extent = [meta["lon_w"], meta["lon_e"], meta["lat_s"], meta["lat_n"]]
    panels = [(left, left_label)] + ([(right, right_label)] if right is not None else [])
    fig, axes = plt.subplots(1, len(panels), figsize=(7.6 * len(panels), 6.0), constrained_layout=True, squeeze=False)
    for ax, (field, label) in zip(axes[0], panels):
        ax.set_facecolor("#e8e8e6")                                      # the ocean has no CHIRPS data: it stays grey
        im = ax.imshow(field, extent=extent, origin="upper", cmap=cmap, norm=norm, interpolation="nearest", aspect="auto")
        for line in coast:
            ax.plot(line[:, 0], line[:, 1], color="#1a1a19", lw=0.5, alpha=0.8)
        ax.set_xlim(extent[0], extent[1])
        ax.set_ylim(extent[2], extent[3])
        ax.set_aspect(1 / np.cos(np.radians(20)))
        ax.set_title(label, fontsize=11)
        ax.set_xlabel("longitude (E)")
        ax.set_ylabel("latitude (N)")
        ax.grid(color="white", lw=0.4, alpha=0.6)
        fig.colorbar(im, ax=ax, shrink=0.8, pad=0.01, ticks=BINS).ax.set_title("mm/day", fontsize=8)
    fig.suptitle(f"{title}\n{subtitle}", fontsize=12)
    fig.savefig(out_png, dpi=110)
    plt.close(fig)


def compare(a, b):
    """Agreement of two fields on the cells where both have data."""
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 10:
        return {"cells": int(ok.sum())}
    x, y = a[ok].astype("float64"), b[ok].astype("float64")
    flat = x.std() == 0 or y.std() == 0                                  # the correlation of a constant field is undefined
    return {"cells": int(ok.sum()), "mean_a": round(float(x.mean()), 3), "mean_b": round(float(y.mean()), 3),
            "relative_bias_percent": round(100 * float((x.mean() - y.mean()) / y.mean()), 2) if y.mean() else None,
            "correlation": None if flat else round(float(np.corrcoef(x, y)[0, 1]), 5),
            "mean_abs_diff": round(float(np.abs(x - y).mean()), 4),
            "max_abs_diff": round(float(np.abs(x - y).max()), 3)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", default="2026-10", help="YYYY-MM")
    ap.add_argument("--stream", choices=list(STREAMS), default="sat")
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--out", type=Path, default=Path("out"))
    ap.add_argument("--assets", type=Path, help="folder with coastlines.geojson (a model_forecast checkout)")
    ap.add_argument("--no-crosscheck", action="store_true", help="skip the official monthly product")
    a = ap.parse_args(argv)
    year, month = (int(x) for x in a.month.split("-"))
    a.out.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    report = {"month": a.month, "stream": a.stream, "root": a.root, "domain_west_south_east_north": list(DOMAIN), "status": None}

    def finish(status, code, message):
        report.update(status=status, message=message, requests=STATS["requests"], megabytes=round(STATS["bytes"] / 1e6, 1),
                      seconds=round(time.monotonic() - t0))
        (a.out / "report.json").write_text(json.dumps(report, indent=1))
        line = f"chirps {a.month} {a.stream}: {status}: {message}"
        print(line)
        if os.environ.get("GITHUB_ACTIONS"):
            print("::notice title=chirps::" + line.replace("%", "%25").replace("\n", "%0A"))
        return code

    with tempfile.TemporaryDirectory(prefix="chirps_") as work:
        for rel in TEXTS:                                                # CHC's own words on units, missing values and latency
            if download(a.root.rstrip("/") + "/" + rel, Path(work) / "t.txt"):
                (a.out / rel.replace("/", "_")).write_text((Path(work) / "t.txt").read_text(errors="replace"))
        r = month_mean(a.root, a.stream, year, month, work)
        report.update(days_in_month=calendar.monthrange(year, month)[1], days_used=r["used"], days_missing=r["missing"])
        if not r["used"]:
            return finish("no-files", 2, f"no daily file of {a.month} in the {a.stream} stream is on the server")
        meta, mean, ndays = r["meta"], r["mean"], r["used"]
        ok = np.isfinite(mean)
        j, i = np.unravel_index(np.nanargmax(mean), mean.shape)
        report.update(grid=meta, cells=int(mean.size), cells_with_data=int(ok.sum()), land_share=round(float(ok.mean()), 4),
                      days_per_cell={"min": int(r["count"][ok].min()), "max": int(r["count"][ok].max())},
                      domain_mean_mm_per_day=round(domain_mean(mean, meta), 3), per_day=r["per_day"],
                      max_mean_mm_per_day={"value": round(float(np.nanmax(mean)), 2),
                                           "lat": round(meta["lat_n"] - (j + 0.5) * meta["d"], 3),
                                           "lon": round(meta["lon_w"] + (i + 0.5) * meta["d"], 3)},
                      total_mm={"max": round(float(np.nanmax(r["total"])), 1), "mean": round(float(np.nanmean(r["total"])), 1)})
        other, other_label = None, None
        if not a.no_crosscheck:
            tif = Path(work) / "monthly.tif"
            if download(url_of(MONTHLY, dt.date(year, month, 1), a.root), tif):
                official, _ = read_crop(tif)
                days = calendar.monthrange(year, month)[1]
                other, other_label = official / days, f"official CHC monthly product / {days} days (mm/day)"
                if official.shape == mean.shape:
                    report["crosscheck_vs_official_monthly"] = compare(r["total"], official) | {"note": "total of the daily files vs "
                                                                                                "the monthly product, mm/month"}
                else:
                    report["crosscheck_vs_official_monthly"] = {"error": f"grid differs: {official.shape} vs {mean.shape}"}
                    other = None
            else:
                report["crosscheck_vs_official_monthly"] = {"error": "monthly product not on the server"}
        coast = []
        if a.assets and (a.assets / "coastlines.geojson").exists():
            coast = lines_of(json.loads((a.assets / "coastlines.geojson").read_text()))
        miss = f", {len(r['missing'])} day(s) missing" if r["missing"] else ""
        draw(mean, other, meta, f"CHIRPS v3.0 ({a.stream}): mean daily rainfall, {calendar.month_name[month]} {year}",
             f"{ndays} of {report['days_in_month']} daily files{miss}; land only (CHIRPS has no ocean data); domain {DOMAIN[0]:g}-{DOMAIN[2]:g}E, "
             f"{-DOMAIN[1]:g}S-{DOMAIN[3]:g}N", f"mean of the daily {a.stream} files (mm/day)", other_label, coast,
             a.out / f"chirps_{a.month}_mean.png")
    status = "ok" if not r["missing"] else "partial"
    return finish(status, 0, f"{ndays} daily files averaged, domain mean {report['domain_mean_mm_per_day']} mm/day over land "
                             f"({report['land_share']:.0%} of the cells)")


if __name__ == "__main__":
    sys.exit(main())
