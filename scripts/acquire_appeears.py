"""
acquire_appeears.py
===================
NASA AppEEARS POINT acquisition for the Mataur village-centroid location.

Why this script exists
----------------------
The first AppEEARS task (task_id ebe29700-0033-48f6-879f-613c6627763a,
"Mataur_NDVI_October_2026") was created in the AppEEARS web UI and its bundle
is already stored under data/raw/appeears/. This script makes the acquisition
REPRODUCIBLE from the command line, and is mainly intended for a follow-up
MCD12Q1 land-cover request (the original October-2026 window returned no
LC_Type1 values because MCD12Q1 is an ANNUAL product whose latest publication
year may lie outside that window).

Security rules
--------------
* Credentials are read ONLY from environment variables EARTHDATA_USERNAME and
  EARTHDATA_PASSWORD (see .env.example). They are never written to any file,
  never logged, and must never be committed to git.
* The Earthdata token lives in memory only and is deleted (logout) at the end.

Coordinate safety (assignment rule 11)
--------------------------------------
The point is hard-validated against the Mataur centroid BEFORE the task is
submitted. The script refuses to run if the coordinates do not match
29.137756 / 77.716220 (the incorrect point 21.882 / -111.764 is rejected).

Modes
-----
  --mcd12q1     supplementary land-cover request (LC_Type1 only) over a wide
                date range so AppEEARS can return the LATEST AVAILABLE year.
                Default range 2015-01-01 .. 2026-12-31.
  --full        full October-2026 point request (NDVI + land cover + elevation)
                - equivalent to the bundle you already downloaded.
  --status ID   poll an existing task id until it finishes.
  --download ID download the bundle of a finished task.

Examples (PowerShell):
  $env:EARTHDATA_USERNAME="your_user"; $env:EARTHDATA_PASSWORD="your_pass"
  python scripts/acquire_appeears.py --mcd12q1
  python scripts/acquire_appeears.py --status <task_id> --download <task_id>

Exit codes: 0 ok, 2 missing/invalid credentials, 1 request/API failure.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
RAW_APPEEARS = ROOT / "data" / "raw" / "appeears"

API = "https://appeears.earthdatacloud.nasa.gov/api"

# The ONLY accepted point (assignment rule 11).
EXPECTED_LAT = 29.137756
EXPECTED_LON = 77.716220
FORBIDDEN_POINTS = {(21.882, -111.764)}  # the incorrect point seen on an earlier screen

# Layers exactly as they appear in the successful first request.
LAYERS_FULL = [
    {"product": "MOD13Q1.061", "layer": "_250m_16_days_NDVI"},
    {"product": "MCD12Q1.061", "layer": "LC_Type1"},
    {"product": "SRTMGL1_NC.003", "layer": "SRTMGL1_DEM"},
]
LAYERS_LANDCOVER = [{"product": "MCD12Q1.061", "layer": "LC_Type1"}]

COORDINATE = {
    "id": "MATAUR001",
    "category": "Mataur",
    "latitude": EXPECTED_LAT,
    "longitude": EXPECTED_LON,
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def validate_coordinates(point: dict) -> None:
    """Refuse to submit anything that is not the Mataur point (rule 11)."""
    lat, lon = float(point["latitude"]), float(point["longitude"])
    if (lat, lon) in FORBIDDEN_POINTS:
        raise SystemExit("REFUSED: coordinate is the known-incorrect point (21.882, -111.764).")
    if abs(lat - EXPECTED_LAT) > 1e-6 or abs(lon - EXPECTED_LON) > 1e-6:
        raise SystemExit(
            f"REFUSED: coordinate ({lat}, {lon}) does not match the Mataur centroid "
            f"({EXPECTED_LAT}, {EXPECTED_LON})."
        )


def get_credentials() -> tuple[str, str]:
    user = os.environ.get("EARTHDATA_USERNAME", "").strip()
    pwd = os.environ.get("EARTHDATA_PASSWORD", "").strip()
    if not user or not pwd:
        print(
            "MISSING CREDENTIALS: set EARTHDATA_USERNAME and EARTHDATA_PASSWORD "
            "environment variables (see .env.example). Nothing was submitted.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return user, pwd


def login(session: requests.Session, user: str, pwd: str) -> dict:
    resp = session.post(f"{API}/login", auth=(user, pwd), timeout=60)
    if resp.status_code != 200:
        print(f"LOGIN FAILED: HTTP {resp.status_code}", file=sys.stderr)
        raise SystemExit(2)
    data = resp.json()
    if "token" not in data:
        print(f"LOGIN FAILED: no token in response: {data}", file=sys.stderr)
        raise SystemExit(2)
    print(f"[AppEEARS] login OK, token expires {data.get('expiration')}")
    return data


def logout(session: requests.Session, token: str) -> None:
    try:
        session.delete(f"{API}/login", headers={"Authorization": f"Bearer {token}"}, timeout=30)
        print("[AppEEARS] logout OK (token deleted server-side)")
    except requests.RequestException as exc:  # logout must never mask the real result
        print(f"[AppEEARS] logout failed (non-fatal): {exc}", file=sys.stderr)


def submit_point_task(session: requests.Session, token: str, name: str,
                      layers: list[dict], start: str, end: str) -> str:
    validate_coordinates(COORDINATE)
    body = {
        "task_name": name,
        "task_type": "point",
        "params": {
            "dates": [{"startDate": start, "endDate": end, "recurring": False}],
            "layers": layers,
            "coordinates": [COORDINATE],
            "output": {"format": {"type": "csv"}},
        },
    }
    resp = session.post(
        f"{API}/task", headers={"Authorization": f"Bearer {token}"},
        json=body, timeout=60,
    )
    if resp.status_code != 200:
        print(f"TASK SUBMIT FAILED: HTTP {resp.status_code}: {resp.text[:500]}", file=sys.stderr)
        raise SystemExit(1)
    task_id = resp.json().get("task_id")
    if not task_id:
        print(f"TASK SUBMIT FAILED: no task_id in {resp.text[:500]}", file=sys.stderr)
        raise SystemExit(1)
    print(f"[AppEEARS] task submitted: {name} -> {task_id}")
    # Persist the request exactly as submitted (provenance).
    RAW_APPEEARS.mkdir(parents=True, exist_ok=True)
    (RAW_APPEEARS / f"{name}_request.json").write_text(
        json.dumps(body | {"task_id": task_id, "submitted_at": now_iso()}, indent=2),
        encoding="utf-8",
    )
    return task_id


def poll_task(session: requests.Session, token: str, task_id: str,
              timeout_s: int = 1800, interval_s: int = 20) -> dict:
    """Poll until completed/failed. Never claims success without the API saying so."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = session.get(f"{API}/task/{task_id}",
                           headers={"Authorization": f"Bearer {token}"}, timeout=60)
        if resp.status_code != 200:
            print(f"[AppEEARS] status HTTP {resp.status_code}; retrying...", file=sys.stderr)
        else:
            status = resp.json().get("status")
            print(f"[AppEEARS] task {task_id[:8]}... status={status}")
            if status == "completed":
                return resp.json()
            if status in ("failed", "cancelled", "expired"):
                print(f"TASK {status.upper()}: {resp.json()}", file=sys.stderr)
                raise SystemExit(1)
        time.sleep(interval_s)
    print("TIMEOUT waiting for task", file=sys.stderr)
    raise SystemExit(1)


def download_bundle(session: requests.Session, token: str, task_id: str, name: str) -> Path:
    resp = session.get(f"{API}/bundle/{task_id}",
                       headers={"Authorization": f"Bearer {token}"}, timeout=300)
    if resp.status_code != 200 or not resp.content:
        print(f"BUNDLE DOWNLOAD FAILED: HTTP {resp.status_code}", file=sys.stderr)
        raise SystemExit(1)
    if not zipfile.is_zipfile(__import__("io").BytesIO(resp.content)):
        print("BUNDLE DOWNLOAD FAILED: response is not a zip file", file=sys.stderr)
        raise SystemExit(1)

    out_dir = RAW_APPEEARS / name
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = RAW_APPEEARS / f"{task_id}.zip"
    zip_path.write_bytes(resp.content)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(out_dir)
    print(f"[AppEEARS] bundle saved: {zip_path.relative_to(ROOT)} + extracted to {out_dir.relative_to(ROOT)}")

    # --- validation of what was actually downloaded -------------------------
    issues: list[str] = []
    csvs = list(out_dir.glob("*-results.csv"))
    if not csvs:
        issues.append("bundle contains no results CSV")
    for csv_path in csvs:
        lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
        if len(lines) < 2:
            issues.append(f"{csv_path.name}: header only, no observation rows")
            continue
        header = lines[0].split(",")
        for row in lines[1:]:
            cols = dict(zip(header, row.split(",")))
            lat, lon = float(cols.get("Latitude", 0)), float(cols.get("Longitude", 0))
            if abs(lat - EXPECTED_LAT) > 1e-4 or abs(lon - EXPECTED_LON) > 1e-4:
                issues.append(f"{csv_path.name}: row at ({lat}, {lon}) is NOT the Mataur point")
    validation = {
        "validated_at": now_iso(),
        "task_id": task_id,
        "result_csv_count": len(csvs),
        "issues": issues or None,
        "status": "FAILED" if issues else "OK",
    }
    (out_dir / "bundle_validation.json").write_text(json.dumps(validation, indent=2), encoding="utf-8")
    if issues:
        print("BUNDLE VALIDATION ISSUES: " + "; ".join(issues), file=sys.stderr)
        raise SystemExit(1)
    print("[AppEEARS] bundle validation OK: coordinates match Mataur, observations present")
    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mcd12q1", action="store_true",
                      help="supplementary annual land-cover request (latest available year)")
    mode.add_argument("--full", action="store_true",
                      help="full Oct-2026 point request (NDVI + LC + elevation)")
    mode.add_argument("--status", metavar="TASK_ID", help="poll an existing task")
    mode.add_argument("--download", metavar="TASK_ID", help="download a completed task bundle")
    parser.add_argument("--start", default=None, help="override start date MM-DD-YYYY")
    parser.add_argument("--end", default=None, help="override end date MM-DD-YYYY")
    parser.add_argument("--wait", type=int, default=1800, help="max seconds to poll")
    args = parser.parse_args()

    user, pwd = get_credentials()
    session = requests.Session()
    session.headers.update({"User-Agent": "heuro-land-kg-pipeline/1.0"})
    token_data = login(session, user, pwd)
    token = token_data["token"]
    try:
        if args.status:
            info = poll_task(session, token, args.status, timeout_s=args.wait)
            print(json.dumps(info, indent=2))
        elif args.download:
            name = f"downloaded_{args.download[:8]}"
            download_bundle(session, token, args.download, name)
        elif args.mcd12q1:
            start = args.start or "01-01-2015"
            end = args.end or "12-31-2026"
            task_id = submit_point_task(
                session, token, f"Mataur_LandCover_{date.today().strftime('%Y%m%d')}",
                LAYERS_LANDCOVER, start, end,
            )
            poll_task(session, token, task_id, timeout_s=args.wait)
            download_bundle(session, token, task_id, f"Mataur_LandCover_{date.today().strftime('%Y%m%d')}")
        elif args.full:
            start = args.start or "10-01-2026"
            end = args.end or "10-31-2026"
            task_id = submit_point_task(
                session, token, f"Mataur_Point_{date.today().strftime('%Y%m%d')}",
                LAYERS_FULL, start, end,
            )
            poll_task(session, token, task_id, timeout_s=args.wait)
            download_bundle(session, token, task_id, f"Mataur_Point_{date.today().strftime('%Y%m%d')}")
    finally:
        logout(session, token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
