"""
validate_data.py
================
Stage 4 - validation gate between normalization and database loading.

Checks (each returns a list of issue strings; empty list = PASS):
  1. required_fields        every processed file has its mandatory columns
  2. administrative_codes   09 / 138 / 00732 / 118661 exactly as the assignment states
  3. coordinates            all lat/lon values inside plausible ranges AND equal to
                            the Mataur centroid where required
  4. dates                  climate = all 31 days of Oct 2026; satellite dates parse
  5. data_types             numeric fields actually numeric, area/share arithmetic exact
  6. missing_values         no NASA -999 sentinels anywhere; land-cover absence is
                            recorded as UNAVAILABLE (never as a value, never as 0)
  7. duplicates             primary keys unique in every processed table
  8. geometries             infrastructure.geojson parses, non-empty, in-range coords
  9. foreign_keys           every reference resolves (parcel->owner, parcel->village, ...)
 10. provenance             every processed row carries a source_id + confidence_status

Run:  python scripts/validate_data.py        (exit 0 = all passed)
      pytest tests/                           (same checks as a test suite)
"""

from __future__ import annotations

import csv
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / "data" / "processed"

EXPECTED_CODES = {"state": "09", "district": "138", "tehsil": "00732", "village": "118661"}
CENTROID = (29.137756, 77.716220)          # lat, lon
LAT_RANGE = (23.5, 31.5)                   # Uttar Pradesh plausible latitude band
LON_RANGE = (77.0, 84.5)                   # Uttar Pradesh plausible longitude band
NASA_FILL = -999.0
CLIMATE_DAYS = 31


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _err(issues: list[str], cond: bool, msg: str) -> None:
    if not cond:
        issues.append(msg)


# --------------------------------------------------------------------------- #
def check_required_fields() -> list[str]:
    issues: list[str] = []
    required = {
        P / "parcels" / "parcels.csv": ["parcel_id", "khasra_no", "khata_no", "area_value",
                                        "area_unit", "original_area_value", "source_id",
                                        "confidence_status"],
        P / "parcels" / "owners.csv": ["owner_id", "owner_name_original",
                                       "owner_name_normalized", "source_id"],
        P / "parcels" / "parcel_owners.csv": ["parcel_id", "owner_id", "share_original",
                                              "share_numerator", "share_area_ha"],
        P / "administrative" / "administrative_units.csv": ["unit_type", "unit_id", "code",
                                                            "parent_id"],
        P / "climate" / "climate_observations.csv": ["observation_date", "temp_c", "precip_mm",
                                                     "solar_mj_m2_day", "source_id"],
        P / "infrastructure" / "infrastructure.csv": ["asset_id", "asset_type", "source_id"],
        P / "satellite" / "satellite_observations.csv": ["product_id", "layer_name",
                                                         "observation_date", "source_id"],
    }
    for path, cols in required.items():
        if not path.exists():
            issues.append(f"missing file: {path.relative_to(ROOT)}")
            continue
        rows = read_csv(path)
        if not rows:
            issues.append(f"{path.name}: no data rows")
            continue
        for col in cols:
            if col not in rows[0]:
                issues.append(f"{path.name}: missing column {col}")
    return issues


def check_administrative_codes() -> list[str]:
    issues: list[str] = []
    rows = read_csv(P / "administrative" / "administrative_units.csv")
    by_type = {r["unit_type"]: r for r in rows}
    for unit, code in EXPECTED_CODES.items():
        _err(issues, unit in by_type, f"administrative unit missing: {unit}")
        if unit in by_type:
            _err(issues, by_type[unit]["code"] == code,
                 f"{unit} code = {by_type[unit]['code']!r}, expected {code!r}")
    # parent chain: village -> tehsil -> district -> state
    chain = [("village", "TH_00732"), ("tehsil", "DT_138"), ("district", "ST_09")]
    for unit, parent in chain:
        if unit in by_type:
            _err(issues, by_type[unit]["parent_id"] == parent,
                 f"{unit} parent = {by_type[unit]['parent_id']!r}, expected {parent!r}")
    gd = json.loads((P / "administrative" / "geodashboard_status.json").read_text(encoding="utf-8"))
    _err(issues, gd["village_code_matches_assignment"], "GeoDashboard village code mismatch")
    _err(issues, gd["metrics_match_assignment_table"],
         f"GeoDashboard metrics mismatch: {gd['mismatches']}")
    return issues


def check_coordinates() -> list[str]:
    issues: list[str] = []
    clm = read_csv(P / "climate" / "climate_observations.csv")
    for r in clm:
        lat, lon = float(r["lat"]), float(r["lon"])
        _err(issues, LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LON_RANGE[0] <= lon <= LON_RANGE[1],
             f"climate coord out of UP range: {lat},{lon}")
        _err(issues, abs(lat - CENTROID[0]) < 0.01 and abs(lon - CENTROID[1]) < 0.01,
             f"climate coord not at Mataur centroid: {lat},{lon}")
    val = json.loads((P / "satellite" / "appeears_request_validation.json").read_text(encoding="utf-8"))
    _err(issues, val["coordinate_check"]["matches_mataur_centroid"],
         "AppEEARS request coordinate is not the Mataur centroid")
    _err(issues, "21.882" not in json.dumps(val["coordinate_check"]["latitude"]),
         "known incorrect point leaked into validation record")
    sat = read_csv(P / "satellite" / "satellite_observations.csv")
    for r in sat:
        _err(issues, r["observation_date"] != "", f"satellite row without date: {r['observation_id']}")
    return issues


def check_dates() -> list[str]:
    issues: list[str] = []
    clm = read_csv(P / "climate" / "climate_observations.csv")
    expected = [(date(2026, 10, 1) + timedelta(days=i)).isoformat() for i in range(CLIMATE_DAYS)]
    got = sorted(r["observation_date"] for r in clm)
    _err(issues, got == expected,
         f"climate dates mismatch: got {len(got)} days, missing={sorted(set(expected) - set(got))}")
    for r in clm:
        try:
            date.fromisoformat(r["observation_date"])
        except ValueError:
            issues.append(f"bad date: {r['observation_date']}")
    sat = read_csv(P / "satellite" / "satellite_observations.csv")
    for r in sat:
        try:
            date.fromisoformat(r["observation_date"])
        except ValueError:
            issues.append(f"bad satellite date: {r['observation_date']}")
    return issues


def check_data_types() -> list[str]:
    issues: list[str] = []
    parcels = read_csv(P / "parcels" / "parcels.csv")
    _err(issues, len(parcels) == 1, f"expected exactly 1 primary parcel, got {len(parcels)}")
    if parcels:
        p0 = parcels[0]
        _err(issues, p0["khasra_no"] == "798", f"khasra_no = {p0['khasra_no']!r}")
        try:
            area = float(p0["area_value"])
            _err(issues, area > 0, "parcel area must be > 0")
            _err(issues, abs(float(p0["area_m2"]) - area * 10000) < 0.01,
                 "area_m2 != area_ha * 10000")
            _err(issues, area != 489.94, "parcel area must NOT be the village area (489.94)")
        except ValueError as exc:
            issues.append(f"parcel area not numeric: {exc}")
    po = read_csv(P / "parcels" / "parcel_owners.csv")
    den = int(po[0]["share_denominator"]) if po else 0
    total = sum(int(r["share_numerator"]) for r in po)
    _err(issues, den > 0 and total == den, f"share sum {total}/{den} does not balance")
    area_sum = round(sum(float(r["share_area_ha"]) for r in po), 6)
    if parcels:
        _err(issues, area_sum == float(parcels[0]["area_value"]),
             f"owner area sum {area_sum} != parcel area {parcels[0]['area_value']}")
    return issues


def check_missing_values() -> list[str]:
    issues: list[str] = []
    # no NASA sentinel may survive normalization
    for path in P.rglob("*.csv"):
        with path.open(encoding="utf-8-sig") as f:
            for i, line in enumerate(f, start=1):
                if line.strip() in ("-999", "-999.0") or ",-999," in line or ",-999.0," in line:
                    issues.append(f"{path.name} line {i}: NASA sentinel -999 survived normalization")
    # land cover must be ABSENT as a value, PRESENT as an availability record
    avail = json.loads((P / "satellite" / "land_cover_availability.json").read_text(encoding="utf-8"))
    _err(issues, avail["status"] == "UNAVAILABLE", f"land cover status = {avail['status']}")
    _err(issues, avail["normalization"]["land_cover_class"] is None,
         "land_cover_class must be null while UNAVAILABLE")
    _err(issues, avail["data_integrity"]["fabricated_values"] is False,
         "fabricated_values flag must be false")
    sat = read_csv(P / "satellite" / "satellite_observations.csv")
    lc_rows = [r for r in sat if r["product_id"] == "MCD12Q1.061"]
    _err(issues, not lc_rows,
         f"{len(lc_rows)} MCD12Q1 observation rows exist although no observation was returned")
    # climate: a missing value must be an EMPTY cell, not 0-by-default
    clm = read_csv(P / "climate" / "climate_observations.csv")
    zeros = sum(1 for r in clm if r["temp_c"] == "0" and r["precip_mm"] == "0"
                and r["solar_mj_m2_day"] == "0")
    _err(issues, zeros == 0, f"{zeros} climate rows look like zero-filled missing data")
    return issues


def check_duplicates() -> list[str]:
    issues: list[str] = []
    for path, key in [
        (P / "parcels" / "parcels.csv", "parcel_id"),
        (P / "parcels" / "owners.csv", "owner_id"),
        (P / "climate" / "climate_observations.csv", "observation_id"),
        (P / "infrastructure" / "infrastructure.csv", "asset_id"),
        (P / "satellite" / "satellite_observations.csv", "observation_id"),
        (P / "administrative" / "administrative_units.csv", "unit_id"),
    ]:
        rows = read_csv(path)
        seen, dups = set(), 0
        for r in rows:
            if r[key] in seen:
                dups += 1
            seen.add(r[key])
        _err(issues, dups == 0, f"{path.name}: {dups} duplicate {key} value(s)")
    return issues


def check_geometries() -> list[str]:
    issues: list[str] = []
    path = P / "infrastructure" / "infrastructure.geojson"
    data = json.loads(path.read_text(encoding="utf-8"))
    _err(issues, data.get("type") == "FeatureCollection", "infrastructure.geojson: not a FeatureCollection")
    feats = data.get("features", [])
    _err(issues, len(feats) > 0, "infrastructure.geojson has no features")
    csv_ids = {r["asset_id"] for r in read_csv(P / "infrastructure" / "infrastructure.csv")}
    geo_ids = set()
    for ft in feats:
        geom = ft.get("geometry") or {}
        coords = geom.get("coordinates")
        _err(issues, bool(coords), f"empty geometry for {ft.get('id')}")
        # walk coordinates, check range
        stack = [coords]
        while stack:
            node = stack.pop()
            if isinstance(node, (int, float)):
                continue
            if node and isinstance(node[0], (int, float)):
                lon, lat = node[0], node[1]
                _err(issues, LON_RANGE[0] - 1 <= lon <= LON_RANGE[1] + 1
                     and LAT_RANGE[0] - 1 <= lat <= LAT_RANGE[1] + 1,
                     f"coord out of region: {lon},{lat} in {ft.get('id')}")
            else:
                stack.extend(node)
        props = ft.get("properties", {})
        if "asset_id" in props:
            geo_ids.add(props["asset_id"])
    _err(issues, geo_ids == csv_ids,
         f"geojson/csv id mismatch: only-geo={len(geo_ids - csv_ids)}, only-csv={len(csv_ids - geo_ids)}")
    return issues


def check_foreign_keys() -> list[str]:
    issues: list[str] = []
    units = {r["unit_id"] for r in read_csv(P / "administrative" / "administrative_units.csv")}
    owners = {r["owner_id"] for r in read_csv(P / "parcels" / "owners.csv")}
    parcels = {r["parcel_id"] for r in read_csv(P / "parcels" / "parcels.csv")}
    for r in read_csv(P / "parcels" / "parcels.csv"):
        _err(issues, r["village_id"] in units, f"parcel village_id {r['village_id']} not found")
    for r in read_csv(P / "parcels" / "parcel_owners.csv"):
        _err(issues, r["owner_id"] in owners, f"owner {r['owner_id']} not found")
        _err(issues, r["parcel_id"] in parcels, f"parcel {r['parcel_id']} not found")
    for r in read_csv(P / "administrative" / "administrative_units.csv"):
        if r["parent_id"]:
            _err(issues, r["parent_id"] in units, f"parent {r['parent_id']} not found")
    return issues


def check_provenance() -> list[str]:
    issues: list[str] = []
    for name in ["parcels/parcels.csv", "parcels/owners.csv", "parcels/parcel_owners.csv",
                 "climate/climate_observations.csv", "infrastructure/infrastructure.csv",
                 "satellite/satellite_observations.csv"]:
        for r in read_csv(P / name):
            _err(issues, r.get("source_id", "") != "", f"{name}: row without source_id")
            _err(issues, r.get("confidence_status", "") != "",
                 f"{name}: row without confidence_status")
    for f in ["normalization_rules.json", "inventory.json"]:
        _err(issues, (P / f).exists(), f"missing provenance artifact {f}")
    return issues


CHECKS = {
    "required_fields": check_required_fields,
    "administrative_codes": check_administrative_codes,
    "coordinates": check_coordinates,
    "dates": check_dates,
    "data_types": check_data_types,
    "missing_values": check_missing_values,
    "duplicates": check_duplicates,
    "geometries": check_geometries,
    "foreign_keys": check_foreign_keys,
    "provenance": check_provenance,
}


def run_all() -> dict[str, list[str]]:
    return {name: fn() for name, fn in CHECKS.items()}


def main() -> int:
    results = run_all()
    failed = 0
    print(f"{'CHECK':<25} {'RESULT'}")
    print("-" * 60)
    for name, issues in results.items():
        status = "PASS" if not issues else f"FAIL ({len(issues)})"
        failed += len(issues)
        print(f"{name:<25} {status}")
        for issue in issues:
            print(f"    - {issue}")
    report = {"generated": date.today().isoformat(),
              "passed": failed == 0,
              "total_issues": failed,
              "checks": results}
    out = P / "validation_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{'ALL CHECKS PASSED' if failed == 0 else f'{failed} ISSUE(S) FOUND'} "
          f"-> {out.relative_to(ROOT)}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
