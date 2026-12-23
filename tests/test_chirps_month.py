"""chirps_month.py against synthetic GeoTIFFs served by a local web server (nothing here contacts CHC)."""
import calendar
import datetime as dt
import http.server
import json
import threading
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

import chirps_month as cm

D = 0.5                                                  # a coarse global grid keeps the files small: 720 x 240
W, H = 720, 240                                          # -180..180E, 60N..60S, like CHIRPS v3.0 but at 0.5 degree


def lonlat_index(lon, lat):
    return int((60 - lat) / D), int((lon + 180) / D)


def make_tif(path, land_value, *, special=None, nodata_cells=(), slope=0.0):
    """A global field: no data (-9999) everywhere except a land block at 100-110E, 20-30N with `land_value`."""
    a = np.full((H, W), -9999.0, "float32")
    r0, c0 = lonlat_index(100, 30)
    r1, c1 = lonlat_index(110, 20)
    a[r0:r1, c0:c1] = land_value + slope * np.arange(c1 - c0)[None, :]      # a slope makes the field vary in space
    if special:
        a[lonlat_index(special[0], special[1])] = special[2]
    for lon, lat in nodata_cells:
        a[lonlat_index(lon, lat)] = -9999.0
    with rasterio.open(path, "w", driver="GTiff", height=H, width=W, count=1, dtype="float32", crs="EPSG:4326",
                       transform=from_origin(-180, 60, D, D), nodata=-9999.0, compress="deflate") as dst:
        dst.write(a, 1)
    return Path(path).read_bytes()


class Site:
    def __init__(self, files, flaky=()):
        outer = self
        self.files, self.log, self.cut = files, [], set(flaky)

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.log.append({"path": self.path, "agent": self.headers.get("User-Agent"), "auth": self.headers.get("Authorization")})
                body = outer.files.get(self.path)
                if body is None:
                    return self.send_response(404), self.end_headers()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.path in outer.cut:                       # the connection dies half way, once
                    outer.cut.discard(self.path)
                    self.wfile.write(body[: len(body) // 2])
                    self.wfile.flush()
                    self.connection.close()
                    return
                self.wfile.write(body)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.root = f"http://127.0.0.1:{self.server.server_address[1]}/chirps/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(autouse=True)
def local(monkeypatch):
    for k in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(k, "127.0.0.1,localhost")
    monkeypatch.setattr(cm.time, "sleep", lambda s: None)
    yield


@pytest.fixture
def site(tmp_path):
    sites = []

    def make(days, stream="sat", year=2026, month=2, monthly=True, flaky=(), prelim=(), prelim_monthly=None, **kw):
        """days: days with a final file (value = the day number); prelim: days with a preliminary file (value = 100 + day)."""
        files = {}
        for d in days:
            p = tmp_path / f"src{d}.tif"
            files["/chirps/" + cm.STREAMS[stream].format(Y=year, m=f"{month:02d}", d=f"{d:02d}")] = make_tif(p, float(d), **kw)
        for d in prelim:
            p = tmp_path / f"pre{d}.tif"
            files["/chirps/" + cm.STREAMS["prelim"].format(Y=year, m=f"{month:02d}", d=f"{d:02d}")] = make_tif(p, 100.0 + d, **kw)
        if monthly:                                          # the final monthly product is the total of the final days
            files["/chirps/" + cm.MONTHLY.format(Y=year, m=f"{month:02d}")] = make_tif(
                tmp_path / "monthly.tif", float(sum(days)), slope=kw.get("slope", 0.0) * len(days))
        if prelim_monthly is not None:
            files["/chirps/" + cm.PRELIM_MONTHLY.format(Y=year, m=f"{month:02d}")] = make_tif(tmp_path / "pm.tif", float(prelim_monthly))
        s = Site(files, flaky=["/chirps/" + f for f in flaky])
        sites.append(s)
        return s
    yield make
    for s in sites:
        s.close()


def test_the_crop_puts_a_marked_cell_where_it_belongs(tmp_path):
    make_tif(tmp_path / "a.tif", 5.0, special=(103.75, 1.25, 77.0))      # the cell around 103.75E, 1.25N
    a, meta = cm.read_crop(tmp_path / "a.tif")
    assert a.shape == (124, 144) and (meta["lon_w"], meta["lon_e"], meta["lat_s"], meta["lat_n"]) == (84, 156, -12, 50)
    j, i = np.argwhere(a == 77.0)[0]
    assert (meta["lat_n"] - (j + 0.5) * meta["d"], meta["lon_w"] + (i + 0.5) * meta["d"]) == (1.25, 103.75)
    assert np.isnan(a[0, 0]) and (a == 5.0).sum() == 20 * 20 - 0                  # 10 x 10 degrees of land, minus nothing
    assert meta["nodata"] == -9999.0 and meta["dtype"] == "float32" and "4326" in meta["crs"]


def test_no_data_and_negative_values_become_nan(tmp_path):
    make_tif(tmp_path / "a.tif", 3.0)
    a, _ = cm.read_crop(tmp_path / "a.tif")
    assert np.isnan(a).sum() == a.size - 400 and np.nanmin(a) == 3.0


def test_the_domain_mean_weights_by_latitude():
    a = np.array([[1.0], [3.0]], "float32")
    meta = {"lat_n": 60.0, "d": 60.0}                                              # cell centres at 30N and 30S: equal weights
    assert cm.domain_mean(a, meta) == pytest.approx(2.0)
    meta = {"lat_n": 90.0, "d": 90.0}                                              # centres at 45N and 45S... still equal
    assert cm.domain_mean(np.array([[2.0], [np.nan]], "float32"), meta) == pytest.approx(2.0)
    assert cm.domain_mean(np.full((1, 1), np.nan, "float32"), meta) is None


def test_urls():
    assert cm.url_of(cm.STREAMS["sat"], dt.date(2026, 10, 3), "https://h/v3.0/") == \
        "https://h/v3.0/daily/final/sat/2026/chirps-v3.0.sat.2026.10.03.tif"
    assert cm.url_of(cm.STREAMS["prelim"], dt.date(2026, 12, 15), "https://h/v3.0") == \
        "https://h/v3.0/daily/prelim/sat/2026/chirps-v3.0.prelim.2026.12.15.tif"
    assert cm.url_of(cm.MONTHLY, dt.date(2026, 10, 1), "https://h/v3.0/") == "https://h/v3.0/monthly/global/tifs/chirps-v3.0.2026.10.tif"


def test_the_month_mean_is_the_mean_of_the_days(site, tmp_path):
    s = site(range(1, 29))
    r = cm.month_mean(s.root, "sat", 2026, 2, tmp_path)
    assert r["used"] == 28 and r["missing"] == []
    land = np.isfinite(r["mean"])
    assert land.sum() == 400 and np.allclose(r["mean"][land], 14.5) and np.allclose(r["total"][land], 406.0)
    assert r["count"][land].min() == 28 and [p["day"] for p in r["per_day"]][:2] == ["2026-02-01", "2026-02-02"]
    assert r["per_day"][2]["domain_mean_mm"] == pytest.approx(3.0)


def test_days_that_are_not_on_the_server_are_listed_and_left_out(site, tmp_path):
    s = site(range(1, 26))                                                           # days 26-28 are missing
    r = cm.month_mean(s.root, "sat", 2026, 2, tmp_path)
    assert r["used"] == 25 and r["missing"] == ["2026-02-26", "2026-02-27", "2026-02-28"]
    assert np.allclose(r["mean"][np.isfinite(r["mean"])], 13.0)


def test_a_cell_without_data_on_one_day_is_averaged_over_the_other_days(site, tmp_path):
    s = site(range(1, 29))
    # day 3 is served again, but with no data at one land cell
    p = tmp_path / "x.tif"
    s.files["/chirps/" + cm.STREAMS["sat"].format(Y=2026, m="02", d="03")] = make_tif(p, 3.0, nodata_cells=[(105.25, 25.25)])
    r = cm.month_mean(s.root, "sat", 2026, 2, tmp_path)
    a, meta = cm.read_crop(p)
    j, i = np.argwhere(np.isnan(a) & np.isfinite(r["mean"]))[0]
    assert r["count"][j, i] == 27 and r["mean"][j, i] == pytest.approx((406 - 3) / 27)


def test_a_download_that_dies_half_way_is_tried_again(site, tmp_path):
    key = cm.STREAMS["sat"].format(Y=2026, m="02", d="02")
    s = site(range(1, 4), flaky=[key])
    r = cm.month_mean(s.root, "sat", 2026, 2, tmp_path)
    assert "2026-02-02" in [p["day"] for p in r["per_day"]]
    assert sum(1 for q in s.log if q["path"].endswith("2026.02.02.tif")) == 2          # one cut, one good


def test_the_whole_run_draws_the_map_and_checks_against_the_monthly_product(site, tmp_path):
    s = site(range(1, 29), slope=0.01)                                              # the field varies from west to east
    out = tmp_path / "out"
    assert cm.main(["--month", "2026-02", "--root", s.root, "--out", str(out)]) == 0
    r = json.loads((out / "report.json").read_text())                                # strict JSON: no NaN anywhere
    assert r["status"] == "ok" and r["days_used"] == 28 and r["days_missing"] == [] and r["days_prelim"] == []
    assert r["land_share"] == pytest.approx(400 / (124 * 144), abs=1e-4)
    assert r["max_mean_mm_per_day"]["value"] == pytest.approx(14.5 + 0.01 * 19, abs=0.01)
    cc = r["crosscheck_vs_official_monthly"]
    assert cc["cells"] == 400 and cc["relative_bias_percent"] == 0 and cc["correlation"] == 1.0 and cc["max_abs_diff"] < 1e-3
    assert (out / "chirps_2026-02_mean.png").stat().st_size > 20000 and r["period"] == {"start": "2026-02-01", "end": "2026-02-28", "days": 28}
    assert {q["agent"] for q in s.log} == {cm.USER_AGENT} and all(q["auth"] is None for q in s.log)


def test_a_month_without_files_says_so_and_draws_nothing(site, tmp_path):
    s = site([], monthly=False)
    out = tmp_path / "out"
    assert cm.main(["--month", "2026-02", "--root", s.root, "--out", str(out)]) == 2
    r = json.loads((out / "report.json").read_text())
    assert r["status"] == "no-files" and not list(out.glob("*.png"))


def test_a_partial_month_is_flagged(site, tmp_path):
    s = site(range(1, 20))
    out = tmp_path / "out"
    assert cm.main(["--month", "2026-02", "--root", s.root, "--out", str(out), "--no-crosscheck"]) == 0
    r = json.loads((out / "report.json").read_text())
    assert r["status"] == "partial" and r["days_missing"] == [f"2026-02-{d}" for d in range(20, 29)]
    assert "crosscheck_vs_official_monthly" not in r                                 # --no-crosscheck


def test_the_requests_are_one_per_file_and_spaced(site, tmp_path, monkeypatch):
    s = site(range(1, 4))
    seen = []
    monkeypatch.setattr(cm, "INTERVAL", 0.25)
    t = {"now": 10.0}
    monkeypatch.setattr(cm.time, "monotonic", lambda: t["now"])
    monkeypatch.setattr(cm.time, "sleep", lambda x: (seen.append(x), t.update(now=t["now"] + x)))
    cm._last[0] = 0.0
    cm.month_mean(s.root, "sat", 2026, 2, tmp_path)
    assert all(x == pytest.approx(0.25) for x in seen) and len(seen) >= 27            # 28 days, 25 of them 404s, all spaced


def test_the_correlation_of_flat_fields_is_none_not_nan():
    a = np.full((20, 20), 2.0, "float32")
    c = cm.compare(a, a * 2)
    assert c["correlation"] is None and c["relative_bias_percent"] == -50.0
    assert "NaN" not in json.dumps(c)
    assert cm.compare(np.full((2, 2), np.nan, "float32"), a[:2, :2]) == {"cells": 0}


def test_an_http_error_that_is_not_a_missing_file_is_retried_then_raised(tmp_path, monkeypatch):
    calls = []

    class Boom(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            calls.append(1)
            self.send_response(503)
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Boom)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(Exception):
            cm.download(f"http://127.0.0.1:{srv.server_address[1]}/x.tif", tmp_path / "x.tif")
        assert len(calls) == 3                                                       # three tries, then the error is raised
    finally:
        srv.shutdown()
        srv.server_close()


# ---- final first, preliminary for the days that have no final file yet ----

def test_final_is_preferred_and_prelim_fills_the_days_without_a_final_file(site, tmp_path):
    s = site(range(1, 21), prelim=range(15, 29))                       # final 1-20, preliminary 15-28 (15-20 exist in both)
    r = cm.month_mean(s.root, "auto", 2026, 2, tmp_path)
    assert r["used"] == 28 and r["missing"] == []
    streams = {p["day"][-2:]: p["stream"] for p in r["per_day"]}
    assert [streams[f"{d:02d}"] for d in (1, 20)] == ["sat", "sat"] and [streams[f"{d:02d}"] for d in (21, 28)] == ["prelim", "prelim"]
    land = np.isfinite(r["mean"])
    expect = (sum(range(1, 21)) + sum(100 + d for d in range(21, 29))) / 28            # days 15-20 are taken from the final files
    assert np.allclose(r["mean"][land], expect)
    asked = [q["path"] for q in s.log]
    assert not [p for p in asked if "prelim.2026.02.1" in p or "prelim.2026.02.20" in p]          # no preliminary file where there is a final one
    assert sum(1 for p in asked if "/daily/final/sat/" in p) == 28                   # the final stream was tried for every day first


def test_a_day_that_is_in_neither_stream_is_missing(site, tmp_path):
    s = site(range(1, 11), prelim=range(12, 29))
    r = cm.month_mean(s.root, "auto", 2026, 2, tmp_path)
    assert r["used"] == 27 and r["missing"] == ["2026-02-11"]


def test_stream_sat_alone_never_falls_back(site, tmp_path):
    s = site(range(1, 11), prelim=range(1, 29))
    r = cm.month_mean(s.root, "sat", 2026, 2, tmp_path)
    assert r["used"] == 10 and len(r["missing"]) == 18
    assert not [q for q in s.log if "prelim" in q["path"]]


def test_any_period_works_also_across_a_year_boundary(site, tmp_path):
    s = site([], monthly=False, year=2025, month=12, prelim=[30, 31])
    s.files.update(site([1], year=2026, month=1, monthly=False).files)            # final file of 1 Jan 2026 (a second site's files)
    s.files.update({"/chirps/" + cm.STREAMS["prelim"].format(Y=2026, m="01", d="02"): make_tif(tmp_path / "x.tif", 102.0)})
    r = cm.period_mean(s.root, cm.ORDER["auto"], dt.date(2025, 12, 30), dt.date(2026, 1, 2), tmp_path)
    assert [(p["day"], p["stream"]) for p in r["per_day"]] == [("2025-12-30", "prelim"), ("2025-12-31", "prelim"),
                                                                 ("2026-01-01", "sat"), ("2026-01-02", "prelim")]
    assert r["missing"] == [] and np.allclose(r["mean"][np.isfinite(r["mean"])], (130 + 131 + 1 + 102) / 4)


def run_main(tmp_path, s, *args):
    out = tmp_path / "out"
    code = cm.main(["--root", s.root, "--out", str(out), *args])
    return code, out, json.loads((out / "report.json").read_text())


def test_the_report_says_which_days_were_preliminary(site, tmp_path):
    s = site(range(1, 21), prelim=range(21, 29), prelim_monthly=0.0)
    code, out, r = run_main(tmp_path, s, "--month", "2026-02", "--no-crosscheck")
    assert code == 0 and r["status"] == "ok" and r["days_used"] == 28
    assert r["days_final"] == [f"2026-02-{d:02d}" for d in range(1, 21)] and r["days_prelim"] == [f"2026-02-{d:02d}" for d in range(21, 29)]
    assert (out / "chirps_2026-02_mean.png").stat().st_size > 20000
    assert "preliminary" in r["message"]


def test_the_crosscheck_uses_the_preliminary_monthly_product_when_preliminary_days_were_used(site, tmp_path):
    total = sum(range(1, 21)) + sum(100 + d for d in range(21, 29))
    s = site(range(1, 21), prelim=range(21, 29), prelim_monthly=total)         # the final monthly product is a different number
    code, out, r = run_main(tmp_path, s, "--month", "2026-02")
    cc = r["crosscheck_vs_official_monthly"]
    assert cc["relative_bias_percent"] == 0 and "preliminary" in cc["compared_with"]
    assert any("/prelim/monthly/" in q["path"] for q in s.log)
    assert not any(q["path"] == "/chirps/monthly/global/tifs/chirps-v3.0.2026.02.tif" for q in s.log)       # the final one is not used


def test_the_crosscheck_uses_the_final_monthly_product_when_every_day_is_final(site, tmp_path):
    s = site(range(1, 29), prelim=range(1, 29), prelim_monthly=12345.0)
    code, out, r = run_main(tmp_path, s, "--month", "2026-02")
    assert r["crosscheck_vs_official_monthly"]["relative_bias_percent"] == 0 and "final" in r["crosscheck_vs_official_monthly"]["compared_with"]
    assert not any("/daily/prelim/sat/" in q["path"] or "/prelim/monthly/" in q["path"] for q in s.log)       # not even asked for


def test_the_crosscheck_is_skipped_for_a_period_that_is_not_a_whole_month(site, tmp_path):
    s = site(range(1, 29))
    code, out, r = run_main(tmp_path, s, "--start", "2026-02-05", "--end", "2026-02-20")
    assert code == 0 and r["period"] == {"start": "2026-02-05", "end": "2026-02-20", "days": 16}
    assert "skipped" in r["crosscheck_vs_official_monthly"]
    assert (out / "chirps_2026-02-05_2026-02-20_mean.png").exists()
    assert not any("monthly" in q["path"] for q in s.log)


def test_bad_periods_are_refused_before_anything_is_downloaded(site, tmp_path):
    s = site(range(1, 29))
    for args in (["--start", "2026-02-10"], ["--start", "2026-02-10", "--end", "2026-02-01"],
                 ["--start", "2025-01-01", "--end", "2026-12-31"]):
        with pytest.raises(SystemExit):
            cm.main(["--root", s.root, "--out", str(tmp_path / "o"), *args])
    assert s.log == []


def test_a_long_title_is_wrapped_so_that_nothing_is_cut_off(tmp_path):
    a = np.full((124, 144), 2.0, "float32")
    meta = {"lon_w": 84.0, "lon_e": 156.0, "lat_s": -12.0, "lat_n": 50.0, "d": 0.5}
    long = ("30 of 30 daily files (15 final, 15 PRELIMINARY (may still be revised)); land only (no ocean data); "
            "domain 84-156E, 12S-50N, and some more words to make it longer than any figure is wide")
    # a single panel is the narrowest figure: this is where the subtitle used to be clipped
    assert cm.draw(a, None, meta, "CHIRPS v3.0: mean daily rainfall, 2026-11-16 to 2026-12-15 (incl. preliminary data)", long,
                   "mean (mm/day)", None, [], tmp_path / "a.png") is True
    assert (tmp_path / "a.png").stat().st_size > 10000
