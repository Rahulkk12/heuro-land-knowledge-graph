"""
acquire_data.py
===============
Reproducible acquisition for the public API sources in this project.

Sources handled here
--------------------
1. NASA POWER daily point API  -> data/raw/nasa_power/
   Re-fetches the assignment endpoint and compares it with the original
   download, so we can prove the stored raw file matches the live API.

2. OpenStreetMap via Overpass   -> data/raw/openstreetmap/
   Runs the assignment's 5 km query against the primary Overpass instance with
   automatic fallback mirrors. Skipped unless --refresh-overpass is given
   (a raw export from 2026-12-14 is already stored).

3. NASA GIBS (WMS GetMap)      -> data/raw/satellite/
   Downloads one MODIS Terra CorrectedReflectance_TrueColor image covering the
   Mataur village centroid for a chosen date, plus a metadata JSON record.
   GIBS is an IMAGERY service - it is not a source of NDVI/land-cover values.

4. NASA AppEEARS                -> see scripts/acquire_appeears.py (needs login)

Design rules (same as the rest of the pipeline):
  * raw responses are never modified, only added;
  * every download records source URL + access date + HTTP status;
  * failures are printed and recorded - never silently swallowed;
  * rerunnable: existing raw files are kept, new fetches are written alongside.

Run:
  python scripts/acquire_data.py                  # POWER + GIBS (safe, read-mostly)
  python scripts/acquire_data.py --refresh-overpass  # also re-run the Overpass query
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"

# --- Study constants (Heuro assignment) -------------------------------------
LAT, LON = 29.1378, 77.7162          # NASA POWER request coordinates
LAT_FULL, LON_FULL = 29.137756, 77.716220  # full-precision village centroid
POWER_URL = (
    "https://power.larc.nasa.gov/api/temporal/daily/point"
    "?parameters=T2M,PRECTOTCORR,ALLSKY_SFC_SW_DWN&community=AG"
    f"&longitude={LON}&latitude={LAT}&start=20261001&end=20261031&format=JSON"
)
OVERPASS_QUERY = """[out:json][timeout:90];
(
  way(around:5000,29.137756,77.716220)["highway"];
  way(around:5000,29.137756,77.716220)["railway"];
  nwr(around:5000,29.137756,77.716220)["railway"~"^(station|halt)$"];
  way(around:5000,29.137756,77.716220)["waterway"];
  relation(around:5000,29.137756,77.716220)["waterway"];
  way(around:5000,29.137756,77.716220)["natural"="water"];
  relation(around:5000,29.137756,77.716220)["natural"="water"];
);
out geom;"""
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
GIBS_WMS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
GIBS_LAYER = "MODIS_Terra_CorrectedReflectance_TrueColor"
GIBS_DATE = "2026-10-15"   # imagery date inside the October 2026 study period
GIBS_BBOX = (28.99, 77.57, 29.29, 77.87)  # minLat, minLon, maxLat, maxLon (~30 km box)
GIBS_ACK = (
    "We acknowledge the use of imagery provided by services from NASA's Global "
    "Imagery Browse Services (GIBS), part of NASA's Earth Science Data and "
    "Information System (ESDIS)."
)

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "heuro-land-kg-pipeline/1.0 (research assessment)"})


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- #
# 1. NASA POWER
# --------------------------------------------------------------------------- #
def acquire_power(skip: bool) -> dict:
    out_dir = RAW / "nasa_power"
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict = {"source": "NASA POWER Daily API", "url": POWER_URL}

    existing = sorted(out_dir.glob("NASA POWER — Climate data.json"))
    if skip:
        result["status"] = "skipped (--skip-power)"
        return result

    try:
        resp = SESSION.get(POWER_URL, timeout=120)
    except requests.RequestException as exc:
        result["status"] = f"FAILED: {exc}"
        print(f"[POWER] FAILED: {exc}", file=sys.stderr)
        return result

    result["http_status"] = resp.status_code
    result["access_date"] = date.today().isoformat()
    result["retrieved_at"] = now_iso()
    if resp.status_code != 200:
        result["status"] = f"FAILED: HTTP {resp.status_code}"
        print(f"[POWER] HTTP {resp.status_code}", file=sys.stderr)
        return result

    payload = resp.json()
    out_path = out_dir / "NASA_POWER_daily_point_20261001_20261031_refetch.json"
    save_json(out_path, payload)
    result["saved_to"] = out_path.relative_to(ROOT).as_posix()

    # Compare parameter values with the original stored download (if present)
    if existing:
        original = json.loads(existing[0].read_text(encoding="utf-8"))
        o_params = original.get("properties", {}).get("parameter", {})
        n_params = payload.get("properties", {}).get("parameter", {})
        diffs = {
            name: sorted(
                set(o_params.get(name, {})) ^ set(n_params.get(name, {}))
                or {d for d in o_params.get(name, {}) if o_params[name][d] != n_params.get(name, {}).get(d)}
            )
            for name in set(o_params) | set(n_params)
        }
        diffs = {k: v for k, v in diffs.items() if v}
        result["matches_original_download"] = not diffs
        result["differences"] = diffs or None
    result["status"] = "ok"
    print(f"[POWER] fetched OK -> {result['saved_to']}")
    return result


# --------------------------------------------------------------------------- #
# 2. OpenStreetMap / Overpass
# --------------------------------------------------------------------------- #
def acquire_overpass(refresh: bool) -> dict:
    out_dir = RAW / "openstreetmap"
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(out_dir.glob("*.geojson")) + sorted(out_dir.glob("overpass_*.json"))
    result: dict = {"source": "OpenStreetMap Overpass API", "query": OVERPASS_QUERY}

    if not refresh and existing:
        result["status"] = "skipped (raw export already present; use --refresh-overpass to re-run)"
        result["existing"] = existing[0].relative_to(ROOT).as_posix()
        print("[Overpass] existing raw export kept; not re-downloaded.")
        return result

    last_error = None
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            resp = SESSION.post(endpoint, data={"data": OVERPASS_QUERY}, timeout=150)
        except requests.RequestException as exc:
            last_error = f"{endpoint}: {exc}"
            print(f"[Overpass] {endpoint} failed: {exc}", file=sys.stderr)
            continue
        if resp.status_code != 200:
            last_error = f"{endpoint}: HTTP {resp.status_code}"
            print(f"[Overpass] {endpoint} -> HTTP {resp.status_code}", file=sys.stderr)
            continue
        payload = resp.json()
        out_path = out_dir / f"overpass_{date.today().strftime('%Y%m%d')}.json"
        save_json(out_path, payload)
        result.update(
            status="ok",
            endpoint=endpoint,
            http_status=resp.status_code,
            access_date=date.today().isoformat(),
            retrieved_at=now_iso(),
            saved_to=out_path.relative_to(ROOT).as_posix(),
            element_count=len(payload.get("elements", [])),
        )
        print(f"[Overpass] fetched {result['element_count']} elements -> {result['saved_to']}")
        return result

    result["status"] = f"FAILED: all mirrors unreachable ({last_error})"
    print(f"[Overpass] FAILED: {last_error}", file=sys.stderr)
    return result


# --------------------------------------------------------------------------- #
# 3. NASA GIBS imagery (WMS GetMap)
# --------------------------------------------------------------------------- #
def acquire_gibs(skip: bool) -> dict:
    out_dir = RAW / "satellite"
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict = {
        "source": "NASA GIBS (WMS 1.3.0 GetMap)",
        "layer": GIBS_LAYER,
        "observation_date": GIBS_DATE,
        "bbox_minLat_minLon_maxLat_maxLon": list(GIBS_BBOX),
        "crs": "EPSG:4326",
        "purpose": "visual satellite imagery reference only (not NDVI/land-cover/elevation data)",
        "acknowledgement": GIBS_ACK,
        "docs": [
            "https://www.earthdata.nasa.gov/engage/open-data-services-software/earthdata-developer-portal/gibs-api",
            "https://nasa-gibs.github.io/gibs-api-docs/",
        ],
    }
    if skip:
        result["status"] = "skipped (--skip-gibs)"
        return result

    min_lat, min_lon, max_lat, max_lon = GIBS_BBOX
    params = {
        "SERVICE": "WMS",
        "REQUEST": "GetMap",
        "VERSION": "1.3.0",
        "LAYERS": GIBS_LAYER,
        "CRS": "EPSG:4326",
        # WMS 1.3.0 + EPSG:4326 uses lat,lon axis order in BBOX
        "BBOX": f"{min_lat},{min_lon},{max_lat},{max_lon}",
        "WIDTH": "1024",
        "HEIGHT": "1024",
        "FORMAT": "image/png",
        "TIME": GIBS_DATE,
        "STYLES": "",
    }
    url = GIBS_WMS
    try:
        resp = SESSION.get(url, params=params, timeout=120)
    except requests.RequestException as exc:
        result["status"] = f"FAILED: {exc}"
        print(f"[GIBS] FAILED: {exc}", file=sys.stderr)
        return result

    result["http_status"] = resp.status_code
    result["access_date"] = date.today().isoformat()
    result["retrieved_at"] = now_iso()
    result["request_url"] = resp.url
    content_type = resp.headers.get("Content-Type", "")
    if resp.status_code != 200 or not resp.content.startswith(b"\x89PNG"):
        # GIBS returns an XML ServiceException report on bad requests
        result["status"] = (
            f"FAILED: HTTP {resp.status_code}, content-type={content_type}, "
            f"body starts with: {resp.content[:200]!r}"
        )
        print(f"[GIBS] {result['status']}", file=sys.stderr)
        return result

    img_path = out_dir / f"gibs_{GIBS_LAYER}_{GIBS_DATE}.png"
    img_path.write_bytes(resp.content)
    result.update(
        status="ok",
        saved_to=img_path.relative_to(ROOT).as_posix(),
        content_type=content_type,
        size_bytes=len(resp.content),
    )
    save_json(out_dir / f"gibs_{GIBS_LAYER}_{GIBS_DATE}_metadata.json", result)
    print(f"[GIBS] image {result['size_bytes']} bytes -> {result['saved_to']}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-overpass", action="store_true",
                        help="re-run the Overpass query even though a raw export exists")
    parser.add_argument("--skip-power", action="store_true")
    parser.add_argument("--skip-gibs", action="store_true")
    args = parser.parse_args()

    report = {
        "generated_at": now_iso(),
        "runs": [
            acquire_power(args.skip_power),
            acquire_overpass(args.refresh_overpass),
            acquire_gibs(args.skip_gibs),
        ],
        "note": "AppEEARS is not handled here - see scripts/acquire_appeears.py",
    }
    out = RAW / "acquisition_report.json"
    save_json(out, report)
    print(f"\nAcquisition report -> {out.relative_to(ROOT)}")

    failed = [r for r in report["runs"] if r.get("status", "").startswith("FAILED")]
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
