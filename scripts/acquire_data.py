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
GIBS_DATE = "2026-10-15"   # preferred imagery date (inside the study period)
# Fallback order: the preferred date can be a near-blank cloud tile or contain
# no-data gaps (this actually happened for 2026-10-15 and 2026-10-14), so each
# candidate is fetched and passed through the usability gate until one qualifies.
GIBS_DATE_CANDIDATES = [
    "2026-10-15", "2026-10-14", "2026-10-10", "2026-10-05",
    "2026-10-16", "2026-10-12", "2026-10-01", "2026-10-25",
]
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


def strip_volatile(obj):
    """Drop API self-reported execution timings (POWER returns a fresh
    /times object on every call) so copies can be compared at DATA level."""
    if isinstance(obj, dict):
        return {k: strip_volatile(v) for k, v in obj.items() if k != "times"}
    if isinstance(obj, list):
        return [strip_volatile(v) for v in obj]
    return obj


def write_raw(path: Path, data: bytes) -> tuple[Path, str]:
    """Write a raw artifact WITHOUT ever overwriting an existing file.

    Returns (actual_path, status):
      "written"   - file did not exist, written now
      "kept"      - file exists with identical content, nothing written
      "variant"   - file exists with DIFFERENT content, saved as name_1.suffix
                    (the original is never touched - assignment rule 3)
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(data)
        return path, "written"
    if path.read_bytes() == data:
        return path, "kept"
    n = 1
    while True:
        variant = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not variant.exists():
            variant.write_bytes(data)
            return variant, "variant"
        if variant.read_bytes() == data:
            return variant, "kept"
        n += 1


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

    # Data-level duplicate check: /times execution timings differ on every
    # call, so byte comparison would spawn a new clone on every run. A file
    # is written ONLY when the data itself differs from every stored copy.
    stored_files = sorted(out_dir.glob("*.json"))
    dup = next(
        (p for p in stored_files
         if strip_volatile(json.loads(p.read_text(encoding="utf-8")))
         == strip_volatile(payload)),
        None,
    )
    if dup is None:
        body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        actual, file_status = write_raw(out_path, body)
        result["saved_to"] = actual.relative_to(ROOT).as_posix()
        result["file_status"] = file_status  # written | kept | variant
    else:
        result["saved_to"] = dup.relative_to(ROOT).as_posix()
        result["file_status"] = (
            "kept - identical DATA already stored; only the API's timing "
            "metadata differs, so no new file was written"
        )
    result["status"] = "ok"
    print(f"[POWER] fetched OK ({result['file_status']}) -> {result['saved_to']}")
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
def image_quality(png_bytes: bytes) -> dict:
    """Quality statistics for a downloaded true-color tile.

    The gate below is a DERIVED heuristic (documented as such): usable imagery
    must have (a) no no-data gaps, (b) not be a near-white blank/cloud tile,
    (c) enough spatial variation to show terrain. It only selects a VISUAL
    reference image - no measurement is taken from it.
    """
    import io

    from PIL import Image, ImageStat

    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    stat = ImageStat.Stat(img)
    hist = img.convert("L").histogram()
    total = sum(hist) or 1
    return {
        "size_px": list(img.size),
        "mean_rgb": [round(x, 1) for x in stat.mean],
        "stddev": round(stat.stddev[0], 1),
        "nodata_fraction": round(sum(hist[:10]) / total, 4),   # near-black = no data
        "bright_fraction": round(sum(hist[236:]) / total, 4),  # near-white = blank/cloud
    }


def quality_usable(q: dict) -> bool:
    return (q["nodata_fraction"] < 0.01      # no swath/no-data gaps
            and q["mean_rgb"][0] <= 160      # not a blank or washed-out tile
            and q["stddev"] >= 8)            # has visible terrain structure


def acquire_gibs(skip: bool) -> dict:
    out_dir = RAW / "satellite"
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict = {
        "source": "NASA GIBS (WMS 1.3.0 GetMap)",
        "layer": GIBS_LAYER,
        "preferred_date": GIBS_DATE,
        "date_candidates": GIBS_DATE_CANDIDATES,
        "bbox_minLat_minLon_maxLat_maxLon": list(GIBS_BBOX),
        "crs": "EPSG:4326",
        "purpose": "visual satellite imagery reference only (not NDVI/land-cover/elevation data)",
        "quality_gate": "DERIVED heuristic: nodata_fraction < 0.01 AND "
                        "mean <= 160 AND stddev >= 8 (rejects blank/cloud/no-data tiles)",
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
    rejected: list[dict] = []
    chosen_day = chosen_resp = chosen_q = None

    for day in GIBS_DATE_CANDIDATES:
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
            "TIME": day,
            "STYLES": "",
        }
        try:
            resp = SESSION.get(GIBS_WMS, params=params, timeout=120)
        except requests.RequestException as exc:
            rejected.append({"date": day, "reason": f"request failed: {exc}"})
            continue
        if resp.status_code != 200 or not resp.content.startswith(b"\x89PNG"):
            # GIBS returns an XML ServiceException report on bad requests
            rejected.append({
                "date": day,
                "reason": f"HTTP {resp.status_code}, "
                          f"body starts with: {resp.content[:120]!r}",
            })
            continue
        q = image_quality(resp.content)
        if not quality_usable(q):
            rejected.append({"date": day, "quality": q,
                             "reason": "failed usability gate"})
            print(f"[GIBS] {day} rejected (blank/no-data/hazy tile): {q}")
            continue
        chosen_day, chosen_resp, chosen_q = day, resp, q
        break

    result["rejected_candidates"] = rejected

    if chosen_day is None:
        result["status"] = "FAILED: no usable tile among candidates"
        print(f"[GIBS] {result['status']}: {GIBS_DATE_CANDIDATES}", file=sys.stderr)
        return result

    result.update(
        status="ok",
        observation_date=chosen_day,
        chosen_because=(
            "first candidate date passing the usability gate"
            if chosen_day != GIBS_DATE else "preferred date passed the gate"),
        quality=chosen_q,
        http_status=chosen_resp.status_code,
        access_date=date.today().isoformat(),
        retrieved_at=now_iso(),
        request_url=chosen_resp.url,
        content_type=chosen_resp.headers.get("Content-Type", ""),
        size_bytes=len(chosen_resp.content),
    )

    img_path = out_dir / f"gibs_{GIBS_LAYER}_{chosen_day}.png"
    actual, file_status = write_raw(img_path, chosen_resp.content)
    result["saved_to"] = actual.relative_to(ROOT).as_posix()
    result["file_status"] = file_status  # written | kept | variant (never overwritten)

    meta_path = out_dir / f"gibs_{GIBS_LAYER}_{chosen_day}_metadata.json"
    if file_status != "kept" or not meta_path.exists():
        actual_meta, meta_status = write_raw(
            meta_path,
            json.dumps(result, indent=2, ensure_ascii=False).encode("utf-8"),
        )
        result["metadata_file_status"] = meta_status
        result["metadata_saved_to"] = actual_meta.relative_to(ROOT).as_posix()
    else:
        result["metadata_file_status"] = "kept"
        result["metadata_saved_to"] = meta_path.relative_to(ROOT).as_posix()

    print(f"[GIBS] usable tile {chosen_day} ({result['size_bytes']} bytes, "
          f"mean={chosen_q['mean_rgb']}, stddev={chosen_q['stddev']}) "
          f"-> {result['saved_to']} [{file_status}]; "
          f"{len(rejected)} candidate(s) rejected")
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
    # The acquisition report is OUR log (regenerated every run), not a source
    # file - it lives in data/processed/ so data/raw/ stays append-only.
    out = ROOT / "data" / "processed" / "acquisition_report.json"
    save_json(out, report)
    print(f"\nAcquisition report -> {out.relative_to(ROOT)}")

    failed = [r for r in report["runs"] if r.get("status", "").startswith("FAILED")]
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
