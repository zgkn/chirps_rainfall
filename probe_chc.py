#!/usr/bin/env python3
"""Probe CHC's CHIRPS v3.0 server: which folders and files exist, how new is the newest daily file, are the files of a month there?

Standard library only. Polite: one request every 0.3 s and at most --max-requests requests. Writes to --out:
  summary.txt                  what was found, in words
  report.json                  the same, with every page visited
  README-CHIRPSv3.0.txt        CHC's own README (file names, latency, units, missing value), if it can be read
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/"
USER_AGENT = "chirps-rainfall-probe/1.0 (few requests, low rate)"
INTERVAL = 0.3
DESCEND = re.compile(r"^(daily|final|prelim|sat|rnl|tifs|global|netcdf|p05|monthly|pentads|dekads|[a-z0-9_]*daily[a-z0-9_]*)/$", re.I)
YEAR = re.compile(r"^\d{4}/$")
_last = [0.0]


def pace():
    wait = _last[0] + INTERVAL - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.monotonic()


def get(url, limit=400_000, timeout=30):
    """(status, headers, text); status None when the server cannot be reached."""
    pace()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout) as r:
            return r.status, dict(r.headers), r.read(limit).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), ""
    except (urllib.error.URLError, OSError) as e:
        return None, {}, str(e)


def head(url, timeout=30):
    pace()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT}), timeout=timeout) as r:
            return r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {})
    except (urllib.error.URLError, OSError):
        return None, {}


def links(text, base_url):
    """Relative links of an index page (folders end with /)."""
    base = urllib.parse.urlparse(base_url).path
    out = []
    for h in re.findall(r'href="([^"]+)"', text):
        h = h.split("#")[0]
        if h.startswith(base) and h != base:
            h = h[len(base):]
        if not h or "?" in h or h.startswith(("/", "http", "mailto", "..", ".")):
            continue
        out.append(urllib.parse.unquote(h))
    return list(dict.fromkeys(out))


def date_of(name):
    m = re.search(r"(\d{4})\.(\d{2})\.(\d{2})", name) or re.search(r"(\d{4})(\d{2})(\d{2})", name)
    if not m:
        return None
    try:
        return dt.date(int(m[1]), int(m[2]), int(m[3])), m.span(), m[0]
    except ValueError:
        return None


def crawl(root, cap):
    pages, queue, n = [], [(root, 0)], 0
    while queue and n < cap:
        url, depth = queue.pop(0)
        status, hdr, text = get(url)
        n += 1
        ls = links(text, url)
        dirs = [x for x in ls if x.endswith("/")]
        files = [x for x in ls if not x.endswith("/")]
        pages.append({"url": url, "status": status, "dirs": dirs[:40], "n_dirs": len(dirs), "n_files": len(files),
                      "files_first": files[:4], "files_last": files[-4:]})
        if status != 200 or depth >= 5:
            continue
        years = sorted(d for d in dirs if YEAR.match(d))
        for d in [d for d in dirs if DESCEND.match(d)] + years[-1:]:
            queue.append((url + d, depth + 1))
    return pages, n


def october_checks(pages, year, month):
    """For each folder of daily files: ask (HEAD) for the first, middle and last day of the month in the same naming."""
    out = []
    for p in pages:
        dated = [(date_of(f), f) for f in p["files_last"] + p["files_first"] if date_of(f)]
        if not dated:
            continue
        (d, span, token), name = max(dated, key=lambda x: x[0][0])
        sep = "." if "." in token else ""
        folder = re.sub(r"/%d/$" % d.year, "/%d/" % year, p["url"])
        for day in (1, 15, 31):
            try:
                target = dt.date(year, month, day)
            except ValueError:
                continue
            token2 = sep.join([f"{target.year:04d}", f"{target.month:02d}", f"{target.day:02d}"])
            url = folder + name[:span[0]] + token2 + name[span[1]:]
            code, h = head(url)
            out.append({"url": url, "status": code, "bytes": h.get("Content-Length"), "last_modified": h.get("Last-Modified")})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--out", type=Path, default=Path("probe_out"))
    ap.add_argument("--max-requests", type=int, default=60)
    ap.add_argument("--month", default="2026-10", help="month whose daily files are checked, YYYY-MM")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    root = a.root if a.root.endswith("/") else a.root + "/"
    y, mth = (int(x) for x in a.month.split("-"))
    now = dt.datetime.now(dt.timezone.utc)
    lines = [f"probe at {now:%Y-%m-%dT%H:%MZ} of {root}"]

    pages, n = crawl(root, a.max_requests)
    reach = [p for p in pages if p["status"] == 200]
    lines.append(f"{n} index pages asked, {len(reach)} answered 200 ({', '.join(str(p['status']) for p in pages[:6])} ...)")
    for p in pages:
        shown = " ".join(p["dirs"][:14]) + (" ..." if p["n_dirs"] > 14 else "")
        files = f" | files({p['n_files']}): {' '.join(p['files_first'][:2])} ... {' '.join(p['files_last'][-2:])}" if p["n_files"] else ""
        lines.append(f"[{p['status']}] {p['url']}  dirs({p['n_dirs']}): {shown}{files}")

    # newest daily file per folder: how old is it, and when was it uploaded?
    for p in pages:
        dated = [(date_of(f), f) for f in p["files_last"] if date_of(f)]
        if not dated:
            continue
        (d, _, _), name = max(dated, key=lambda x: x[0][0])
        code, h = head(p["url"] + name)
        lm = h.get("Last-Modified")
        late = ""
        if lm:
            up = parsedate_to_datetime(lm)
            late = f", uploaded {up:%Y-%m-%d %H:%M}Z = {(up.date() - d).days} days after the observed day"
        lines.append(f"NEWEST in {p['url']}: {name} (day {d}, {(now.date() - d).days} days before today) "
                     f"[{code}] {h.get('Content-Length')} bytes{late}")

    checks = october_checks(pages, y, mth)
    for c in checks:
        lines.append(f"{a.month} check [{c['status']}] {c['bytes']} bytes, modified {c['last_modified']}: {c['url']}")

    status, _, readme = get(root + "README-CHIRPSv3.0.txt", limit=300_000)
    lines.append(f"README [{status}] {len(readme)} characters")
    if status == 200:
        (a.out / "README-CHIRPSv3.0.txt").write_text(readme)

    (a.out / "summary.txt").write_text("\n".join(lines) + "\n")
    (a.out / "report.json").write_text(json.dumps({"root": root, "at": f"{now:%Y-%m-%dT%H:%MZ}", "pages": pages,
                                                   "month_checks": checks, "readme_status": status}, indent=1))
    print("\n".join(lines))
    if os.environ.get("GITHUB_ACTIONS"):                                        # readable from outside without the job log
        text = "\n".join(lines)
        for k in range(0, min(len(text), 12000), 3000):
            print("::notice title=chc-probe::" + text[k:k + 3000].replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
    return 0 if reach else 1


if __name__ == "__main__":
    sys.exit(main())
