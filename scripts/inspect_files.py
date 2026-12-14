"""
inspect_files.py
================
Stage 1 (project audit) script.

Walks data/raw/ and validates every file WITHOUT modifying it:
  - JSON / GeoJSON  -> must parse; report structure, feature counts, geometry
                       types, bounding box, empty/invalid geometries.
  - PDF             -> must open; report page count and whether each page has a
                       text layer or is a scanned image (text length == 0).
  - Other files     -> recorded as uninspected.

Also runs source-specific sanity checks (NASA POWER date coverage and NASA
sentinel values, GeoDashboard metric count, OSM tag summary).

Outputs:
  data/processed/inventory.json   machine-readable inventory
  stdout                          human-readable inventory table

Run:  python scripts/inspect_files.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed"

# Expected administrative / study constants (from the Heuro assignment brief).
EXPECTED_VILLAGE_CODE = "118661"
EXPECTED_POWER_START = date(2026, 10, 1)
EXPECTED_POWER_END = date(2026, 10, 31)
NASA_FILL_VALUE = -999.0


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_coords(coords):
    """Recursively yield (lon, lat) pairs from a nested GeoJSON coordinate array."""
    if not coords:
        return
    if isinstance(coords[0], (int, float)):
        yield coords[0], coords[1]
    else:
        for part in coords:
            yield from iter_coords(part)


def inspect_geojson(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)

    info: dict = {"json_valid": True, "geojson_type": data.get("type")}

    if data.get("type") == "FeatureCollection":
        features = data.get("features", [])
    elif data.get("type") == "Feature":
        features = [data]
    else:
        features = []

    info["feature_count"] = len(features)
    info["generator"] = data.get("generator")
    info["copyright"] = data.get("copyright")
    info["timestamp"] = data.get("timestamp")

    geom_types: dict[str, int] = {}
    empty_geoms: list[str] = []
    bad_coords: list[str] = []
    lons: list[float] = []
    lats: list[float] = []
    tag_counts: dict[str, int] = {}

    for ft in features:
        fid = ft.get("id") or ft.get("properties", {}).get("@id", "?")
        geom = ft.get("geometry")
        if not geom or not geom.get("coordinates"):
            empty_geoms.append(str(fid))
            continue
        gtype = geom.get("type", "?")
        geom_types[gtype] = geom_types.get(gtype, 0) + 1
        for lon, lat in iter_coords(geom["coordinates"]):
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                bad_coords.append(str(fid))
            lons.append(lon)
            lats.append(lat)
        props = ft.get("properties", {})
        for key in ("highway", "railway", "waterway", "natural", "ref", "name"):
            if key in props:
                tag = f"{key}={props[key]}"
                tag_counts[tag] = tag_counts.get(tag, 0) + 1

    info["geometry_types"] = geom_types
    info["empty_geometries"] = empty_geoms
    info["out_of_range_coordinates"] = sorted(set(bad_coords))
    if lons:
        info["bbox"] = [min(lons), min(lats), max(lons), max(lats)]
    info["notable_tags"] = dict(sorted(tag_counts.items(), key=lambda kv: -kv[1])[:25])
    return info


def inspect_nasa_power(path: Path) -> dict:
    """Semantic checks specific to the NASA POWER daily point response."""
    with path.open(encoding="utf-8") as f:
        data = json.load(f)

    params = data.get("properties", {}).get("parameter", {})
    header = data.get("header", {})
    expected = [
        (EXPECTED_POWER_START + timedelta(days=i)).strftime("%Y%m%d")
        for i in range((EXPECTED_POWER_END - EXPECTED_POWER_START).days + 1)
    ]

    per_param = {}
    for name, series in params.items():
        missing = sorted(set(expected) - set(series))
        sentinels = sorted(d for d, v in series.items() if v == NASA_FILL_VALUE)
        nulls = sorted(d for d, v in series.items() if v is None)
        values = [v for v in series.values() if v is not None and v != NASA_FILL_VALUE]
        per_param[name] = {
            "n_values": len(series),
            "missing_dates": missing,
            "sentinel_-999_dates": sentinels,
            "null_dates": nulls,
            "min": min(values) if values else None,
            "max": max(values) if values else None,
            "units": data.get("parameters", {}).get(name, {}).get("units"),
        }

    coords = data.get("geometry", {}).get("coordinates", [])
    return {
        "json_valid": True,
        "api_version": header.get("api", {}).get("version"),
        "sources": header.get("sources"),
        "declared_fill_value": header.get("fill_value"),
        "period": [header.get("start"), header.get("end")],
        "coordinates": coords,
        "expected_days": len(expected),
        "parameters": per_param,
        "all_31_days_present": all(
            p["n_values"] == 31 and not p["missing_dates"] for p in per_param.values()
        ),
        "sentinels_found": any(p["sentinel_-999_dates"] for p in per_param.values()),
    }


def inspect_geodashboard(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    village = data.get("village", {})
    return {
        "json_valid": True,
        "record_type": data.get("record_type"),
        "village_code": village.get("village_code"),
        "village_code_matches_assignment": village.get("village_code") == EXPECTED_VILLAGE_CODE,
        "dashboard_metric_count": len(data.get("dashboard_metrics", {})),
        "has_provenance": "provenance" in data,
        "limitations_documented": bool(data.get("limitations")),
    }


def inspect_pdf(path: Path) -> dict:
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return {"pdf_valid": None, "error": "PyMuPDF not installed; PDF not inspected"}

    doc = fitz.open(path)
    pages = []
    for i, page in enumerate(doc):
        text = page.get_text().strip()
        pages.append(
            {
                "page": i + 1,
                "text_chars": len(text),
                "has_text_layer": bool(text),
                "kind": "text" if text else "scanned-image",
            }
        )
    info = {
        "pdf_valid": True,
        "page_count": len(doc),
        "pages": pages,
        "image_only": all(p["text_chars"] == 0 for p in pages),
        "note": (
            "Scanned/image-only PDF: content must be extracted by visual reading "
            "or OCR, not by text extraction."
            if all(p["text_chars"] == 0 for p in pages)
            else "Text layer present."
        ),
    }
    doc.close()
    return info


def main() -> int:
    if not RAW.exists():
        print(f"ERROR: {RAW} not found. Run this script from the project root.", file=sys.stderr)
        return 1

    inventory = []
    for path in sorted(RAW.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        suffix = path.suffix.lower()
        entry: dict = {
            "file": rel,
            "format": suffix.lstrip(".").upper() or "unknown",
            "size_bytes": path.stat().st_size,
            "sha256": sha256(path),
        }
        try:
            if suffix == ".json":
                entry.update(inspect_nasa_power(path) if "NASA POWER" in path.name
                             else inspect_geodashboard(path) if "GeoDashboard" in path.name
                             else inspect_geojson(path))
            elif suffix == ".geojson":
                entry.update(inspect_geojson(path))
            elif suffix == ".pdf":
                entry.update(inspect_pdf(path))
            else:
                entry["inspected"] = False
        except Exception as exc:  # noqa: BLE001 - audit must never crash on one bad file
            entry["error"] = f"{type(exc).__name__}: {exc}"
        inventory.append(entry)

    OUT.mkdir(parents=True, exist_ok=True)
    report = {"generated": date.today().isoformat(), "raw_root": str(RAW), "files": inventory}
    out_path = OUT / "inventory.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # Human-readable summary
    print(f"{'FILE':<70} {'FORMAT':<9} {'STATUS'}")
    print("-" * 110)
    for e in inventory:
        if "error" in e:
            status = f"INVALID: {e['error']}"
        elif e.get("json_valid") or e.get("pdf_valid"):
            status = "OK"
        else:
            status = "recorded"
        print(f"{e['file']:<70} {e['format']:<9} {status}")
    print(f"\nWrote {out_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
