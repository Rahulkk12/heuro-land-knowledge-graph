"""
load_database.py
================
Stage 4 - creates the canonical PostGIS database and loads the validated,
normalized records.

What it does (all idempotent / re-runnable):
  1. Ensures the local PostGIS Docker container `heuro-postgis` is running
     (creates it on first run from postgis/postgis:16-3.4).
  2. Waits until PostgreSQL accepts connections.
  3. Recreates the schema (sql/schema.sql) and applies sql/indexes.sql.
  4. Loads: sources, administrative hierarchy (+ village centroid),
     GeoDashboard status, parcels, owners, parcel_owners, infrastructure
     (GeoJSON geometries), observation locations, climate observations,
     satellite observations, data_availability (transparent absences),
     the GIBS satellite image record, and provenance rows.
  5. Prints row counts as a sanity check.

Database connection: DATABASE_URL environment variable, default
  postgresql://heuro:heuro_local_dev@localhost:5433/heuro
(the password above is a LOCAL-ONLY development password for a throwaway
Docker container - it is not a service credential).

Run:  python scripts/load_database.py
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import psycopg2
import psycopg2.extras

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / "data" / "processed"
SQL = ROOT / "sql"
RAW = ROOT / "data" / "raw"

CONTAINER = "heuro-postgis"
IMAGE = "postgis/postgis:16-3.4"
DB_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://heuro:heuro_local_dev@localhost:5433/heuro",
)

CENTROID = (77.716220, 29.137756)  # lon, lat (GeoJSON axis order)


def sh(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, check=check)


def ensure_container() -> None:
    running = sh("docker", "ps", "-q", f"--filter", f"name={CONTAINER}", check=False).stdout.strip()
    if running:
        print(f"[db] container {CONTAINER} already running")
        return
    exists = sh("docker", "ps", "-aq", "--filter", f"name={CONTAINER}", check=False).stdout.strip()
    if exists:
        sh("docker", "start", CONTAINER)
        print(f"[db] started existing container {CONTAINER}")
        return
    sh("docker", "run", "-d", "--name", CONTAINER,
       "-e", "POSTGRES_USER=heuro",
       "-e", "POSTGRES_PASSWORD=heuro_local_dev",
       "-e", "POSTGRES_DB=heuro",
       "-p", "5433:5432",
       IMAGE)
    print(f"[db] created container {CONTAINER} from {IMAGE}")


def wait_for_postgres(timeout_s: int = 90) -> None:
    deadline = time.time() + timeout_s
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            conn = psycopg2.connect(DB_URL)
            conn.close()
            print("[db] PostgreSQL is ready")
            return
        except psycopg2.OperationalError as exc:
            last_err = exc
            time.sleep(2)
    raise SystemExit(f"[db] PostgreSQL did not become ready: {last_err}")


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def num(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def maybe_int(value: str | None) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


# --------------------------------------------------------------------------- #
def insert_sources(cur) -> None:
    rows = [
        ("SRC_BHULEKH_798", "UP Bhulekh - Khatauni extract for Khasra 798 (uncertified copy)",
         "https://upbhulekh.gov.in/", "2026-12-14",
         "Interactive portal lookup (Meerut 138 / Sardhana 00732 / Mataur 118661), "
         "print-to-PDF saved, content transcribed visually",
         "Government of UP / NIC; original content in Hindi is sacrosanct for legal purposes",
         "data/raw/bhulekh/UP Bhulekh 798.pdf"),
        ("SRC_BHUNAKSHA_798", "UP BhuNaksha - plot report for Khasra 798 (map image + owner list)",
         "https://upbhunaksha.gov.in/plotreport/13800732118661/798", "2026-12-14",
         "Interactive portal plot report, print-to-PDF saved",
         "Government of UP / NRSC",
         "data/raw/bhunaksha/UP BhuNaksha  Land boundaries 798.pdf"),
        ("SRC_GEODASHBOARD", "UP Bhulekh GeoDashboard - village digitisation status",
         "https://upbhulekh.gov.in/GeoDashboard/public_report?distCode=138&tehsilCode=00732",
         "2026-12-14", "Manually transcribed from user-provided screenshots (row 96, Mataur)",
         "Government of UP / NIC",
         "data/raw/geodashboard/upbhulekhUP GeoDashboard — Village verification.json"),
        ("SRC_ASSIGNMENT_BRIEF", "Heuro assignment brief - fixed study area constants",
         "heuro-assignment-brief", "2026-12-14",
         "Supplied with the assessment (village area 489.94 ha, centroid, admin codes)",
         "Heuro internship assessment", "administrative hierarchy + village area"),
        ("SRC_NASA_POWER", "NASA POWER Daily API v2.10.5 (MERRA-2 / FLASHFLUX)",
         "https://power.larc.nasa.gov/api/temporal/daily/point", "2026-12-14",
         "GET request saved as raw JSON; re-fetch on 2026-12-14 matched byte-for-byte in values",
         "NASA POWER data are provided freely; cite NASA POWER",
         "data/raw/nasa_power/NASA POWER — Climate data.json"),
        ("SRC_OSM_OVERPASS", "OpenStreetMap via Overpass Turbo (5 km query)",
         "https://overpass-turbo.eu/", "2026-12-14",
         "Overpass query saved as GeoJSON export",
         "© OpenStreetMap contributors, ODbL 1.0",
         "data/raw/openstreetmap/export.geojson"),
        ("SRC_APPEEARS_MOD13Q1", "NASA AppEEARS point task - MOD13Q1.061 NDVI",
         "https://appeears.earthdatacloud.nasa.gov/", "2026-12-14",
         "Point task Mataur_NDVI_October_2026 (task_id ebe29700-0033-48f6-879f-613c6627763a); "
         "bundle downloaded and validated (coordinates = Mataur centroid)",
         "NASA LP DAAC / MODIS land cover citation in bundle metadata",
         "data/raw/appeears/Mataur_NDVI_October_2026/"),
        ("SRC_APPEEARS_SRTMGL1", "NASA AppEEARS point task - SRTMGL1_NC.003 elevation",
         "https://appeears.earthdatacloud.nasa.gov/", "2026-12-14",
         "Same point task as SRC_APPEEARS_MOD13Q1",
         "NASA LP DAAC / NASA EOSDIS", "data/raw/appeears/Mataur_NDVI_October_2026/"),
        ("SRC_APPEEARS_MCD12Q1", "NASA AppEEARS point task - MCD12Q1.061 LC_Type1 (REQUESTED)",
         "https://appeears.earthdatacloud.nasa.gov/", "2026-12-14",
         "Layer requested in the same task; bundle contains metadata but NO results CSV "
         "and NO granule for the requested period - recorded as UNAVAILABLE",
         "NASA LP DAAC", "data/raw/appeears/Mataur_NDVI_October_2026/"),
        ("SRC_GIBS", "NASA GIBS - MODIS Terra CorrectedReflectance_TrueColor (imagery)",
         "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi", "2026-12-14",
         "WMS 1.3.0 GetMap PNG (2026-10-15) + metadata JSON",
         "We acknowledge the use of imagery provided by services from NASA's Global Imagery "
         "Browse Services (GIBS), part of NASA's Earth Science Data and Information System (ESDIS).",
         "data/raw/satellite/"),
    ]
    cur.executemany(
        """INSERT INTO sources (source_id, source_name, source_url, access_date,
                                acquisition_method, license_or_attribution, notes)
           VALUES (%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (source_id) DO UPDATE SET source_name = EXCLUDED.source_name""",
        rows,
    )


def insert_admin(cur) -> None:
    units = read_csv(P / "administrative" / "administrative_units.csv")
    for u in units:
        if u["unit_type"] == "state":
            cur.execute("INSERT INTO states VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (u["unit_id"], u["name_normalized"], u["name_original"], u["code"]))
        elif u["unit_type"] == "district":
            cur.execute("INSERT INTO districts VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (u["unit_id"], u["name_normalized"], u["name_original"], u["code"],
                         u["parent_id"]))
        elif u["unit_type"] == "tehsil":
            cur.execute("INSERT INTO tehsils VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (u["unit_id"], u["name_normalized"], u["name_original"], u["code"],
                         u["parent_id"]))
        elif u["unit_type"] == "village":
            cur.execute(
                """INSERT INTO villages (village_id, village_name, village_name_original,
                                         village_code, tehsil_id, recorded_area_hectares,
                                         centroid, centroid_confidence, source_id)
                   VALUES (%s,%s,%s,%s,%s,%s,
                           ST_SetSRID(ST_MakePoint(%s,%s),4326), %s, 'SRC_ASSIGNMENT_BRIEF')
                   ON CONFLICT DO NOTHING""",
                (u["unit_id"], u["name_normalized"], u["name_original"], u["code"],
                 u["parent_id"], 489.94, CENTROID[0], CENTROID[1],
                 "ESTIMATED - approximate village centroid supplied by the assignment; "
                 "not a parcel boundary"),
            )

    gd = json.loads((P / "administrative" / "geodashboard_status.json").read_text(encoding="utf-8"))
    cur.execute(
        """INSERT INTO village_digitization (village_id, metrics, interpretation, source_id,
                                             confidence_status)
           VALUES ('VL_118661', %s, %s, 'SRC_GEODASHBOARD', %s)
           ON CONFLICT (village_id) DO UPDATE SET metrics = EXCLUDED.metrics""",
        (json.dumps(gd["dashboard_metrics"]), gd["interpretation"], gd["confidence_status"]),
    )


def insert_parcel_data(cur) -> None:
    parcels = read_csv(P / "parcels" / "parcels.csv")
    for p in parcels:
        cur.execute(
            """INSERT INTO parcels (parcel_id, khasra_no, khata_no, gata_unique_code, village_id,
                                    area_value, area_unit, area_m2, original_area_value,
                                    original_area_unit, revenue_rupees, geometry,
                                    geometry_status, source_id, confidence_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL,%s,%s,%s)""",
            (p["parcel_id"], p["khasra_no"], p["khata_no"], p["gata_unique_code"],
             p["village_id"], float(p["area_value"]), p["area_unit"], float(p["area_m2"]),
             float(p["original_area_value"]), p["original_area_unit"],
             num(p["revenue_rupees"]), p["geometry_status"], p["source_id"],
             p["confidence_status"]),
        )

    owners = read_csv(P / "parcels" / "owners.csv")
    for o in owners:
        cur.execute(
            """INSERT INTO owners (owner_id, owner_name_original, owner_name_normalized,
                                   owner_name_script, title, is_minor, age_years,
                                   guardian_or_relation_original, residence_original,
                                   owner_type, source_id, confidence_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (o["owner_id"], o["owner_name_original"], o["owner_name_normalized"],
             o["owner_name_script"], o["title"] or None, o["is_minor"] == "true",
             maybe_int(o["age_years"]), o["guardian_or_relation_original"],
             o["residence_original"], o["owner_type"], o["source_id"], o["confidence_status"]),
        )

    pos = read_csv(P / "parcels" / "parcel_owners.csv")
    for po in pos:
        cur.execute(
            """INSERT INTO parcel_owners (parcel_id, owner_id, share_original, share_numerator,
                                          share_denominator, share_fraction, share_area_ha,
                                          ownership_source, ownership_details, source_id,
                                          confidence_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (po["parcel_id"], po["owner_id"], po["share_original"],
             int(po["share_numerator"]), int(po["share_denominator"]),
             float(po["share_fraction"]), float(po["share_area_ha"]),
             po["ownership_source"], po["ownership_details"], po["source_id"],
             po["confidence_status"]),
        )


def insert_infrastructure(cur) -> None:
    geo = json.loads((P / "infrastructure" / "infrastructure.geojson").read_text(encoding="utf-8"))
    for ft in geo["features"]:
        props = ft["properties"]
        cur.execute(
            """INSERT INTO infrastructure (asset_id, osm_id, asset_type, name, alt_name, ref,
                                           ref_original, alias_source, highway, railway, waterway,
                                           geometry, source_id, confidence_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                       ST_SetSRID(ST_GeomFromGeoJSON(%s),4326), %s, %s)""",
            (props["asset_id"], props["osm_id"], props["asset_type"],
             props.get("name") or None, props.get("alt_name") or None,
             props.get("ref") or None, props.get("ref_original") or None,
             props.get("alias_source") or None, props.get("highway") or None,
             props.get("railway") or None, props.get("waterway") or None,
             json.dumps(ft["geometry"]), props.get("source_id"),
             props.get("confidence_status")),
        )


def insert_observations(cur) -> None:
    cur.execute(
        """INSERT INTO locations (location_id, name, location_type, geom, confidence_status)
           VALUES ('LOC_MATAUR_CENTROID', 'Mataur village centroid', 'village_centroid',
                   ST_SetSRID(ST_MakePoint(%s,%s),4326),
                   'ESTIMATED - approximate centroid from the assignment brief, not a parcel corner')
           ON CONFLICT DO NOTHING""",
        (CENTROID[0], CENTROID[1]),
    )

    for r in read_csv(P / "climate" / "climate_observations.csv"):
        cur.execute(
            """INSERT INTO climate_observations (observation_id, location_id, observation_date,
                                                 temp_c, precip_mm, solar_mj_m2_day,
                                                 temp_unit_original, precip_unit_original,
                                                 solar_unit_original, lat, lon, elevation_m_grid,
                                                 source_id, confidence_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'SRC_NASA_POWER',%s)""",
            (r["observation_id"], r["location_id"], r["observation_date"],
             num(r["temp_c"]), num(r["precip_mm"]), num(r["solar_mj_m2_day"]),
             r["temp_unit_original"], r["precip_unit_original"], r["solar_unit_original"],
             float(r["lat"]), float(r["lon"]), num(r["elevation_m_grid"]),
             r["confidence_status"]),
        )

    for r in read_csv(P / "satellite" / "satellite_observations.csv"):
        source = {"MOD13Q1.061": "SRC_APPEEARS_MOD13Q1",
                  "SRTMGL1_NC.003": "SRC_APPEEARS_SRTMGL1",
                  "MCD12Q1.061": "SRC_APPEEARS_MCD12Q1"}.get(r["product_id"], "SRC_APPEEARS_MOD13Q1")
        cur.execute(
            """INSERT INTO satellite_observations (observation_id, location_id, product_id,
                                                   layer_name, observation_date, observation_period,
                                                   ndvi, land_cover_class, elevation_m,
                                                   quality_value, quality_description,
                                                   source_id, confidence_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (r["observation_id"], r["location_id"], r["product_id"], r["layer_name"],
             r["observation_date"] or None, r["observation_period"] or None,
             num(r["ndvi"]), r["land_cover_class"] or None, num(r["elevation_m"]),
             r["quality_value"] or None, r["quality_description"] or None,
             source, r["confidence_status"]),
        )

    # --- transparent ABSENCES (never fabricated rows) ------------------------
    lc = json.loads((P / "satellite" / "land_cover_availability.json").read_text(encoding="utf-8"))
    cur.execute(
        """INSERT INTO data_availability (availability_id, dataset, source, product_id, layer,
                                          requested_start, requested_end, status, reason, record,
                                          source_id, confidence_status)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (availability_id) DO UPDATE SET status = EXCLUDED.status, record = EXCLUDED.record""",
        ("AVAIL_MCD12Q1_LC_TYPE1", lc["dataset"], lc["source"], lc["product_id"], lc["layer"],
         lc["requested_period"]["start_date"], lc["requested_period"]["end_date"],
         lc["status"], lc["reason"], json.dumps(lc, ensure_ascii=False),
         "SRC_APPEEARS_MCD12Q1", lc["confidence_status"]),
    )
    cur.execute(
        """INSERT INTO data_availability (availability_id, dataset, source, product_id, layer,
                                          requested_start, requested_end, status, reason, record,
                                          source_id, confidence_status)
           VALUES ('AVAIL_PARCEL_POLYGON', 'parcel_geometry', 'UP BhuNaksha', NULL, NULL,
                   NULL, NULL, 'UNAVAILABLE',
                   'BhuNaksha publishes only a rendered map image for the plot report; no '
                   'machine-readable polygon coordinates are available, so parcels.geometry '
                   'is NULL and all distances are centroid-based estimates.',
                   %s, 'SRC_BHUNAKSHA_798', 'UNAVAILABLE')
           ON CONFLICT DO NOTHING""",
        (json.dumps({
            "plot_report_url": "https://upbhunaksha.gov.in/plotreport/13800732118661/798",
            "map_scale": "1:1785",
            "adjacent_khasra_visible": ["796", "797", "799", "800", "803"],
            "fabricated_geometry": False,
        }, ensure_ascii=False),),
    )

    # --- GIBS imagery reference --------------------------------------------
    # Quality is re-measured from the PNG at load time (never trusted blindly):
    # a near-blank or no-data tile is kept in the table but labelled, so the
    # first (unusable) download stays visible as evidence instead of being
    # silently deleted or passed off as good imagery.
    from acquire_data import image_quality, quality_usable

    for meta_path in sorted((RAW / "satellite").glob("gibs_*_metadata.json")):
        m = json.loads(meta_path.read_text(encoding="utf-8"))
        png = ROOT / m["saved_to"] if m.get("saved_to") else None
        q = None
        if png and png.exists():
            try:
                q = image_quality(png.read_bytes())
            except Exception:  # noqa: BLE001 - never fail the load on one image
                q = None
        if q is None:
            status = "DOWNLOADED (file listed in metadata; quality not re-measurable)"
        elif quality_usable(q):
            status = (f"VERIFIED usable imagery: mean={q['mean_rgb']}, "
                      f"stddev={q['stddev']}, nodata={q['nodata_fraction']}")
        else:
            status = (f"DOWNLOADED_OK_BUT_UNUSABLE - near-blank/no-data tile "
                      f"(mean={q['mean_rgb']}, stddev={q['stddev']}, "
                      f"nodata={q['nodata_fraction']}); retained as evidence, "
                      f"superseded by a tile passing the quality gate")
        cur.execute(
            """INSERT INTO satellite_images (image_id, layer_identifier, observation_date, crs,
                                             bbox, image_url, file_path, access_date,
                                             acknowledgement, source_id, confidence_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'SRC_GIBS',%s)
               ON CONFLICT DO NOTHING""",
            (f"GIBS_{m['layer']}_{m['observation_date']}", m["layer"], m["observation_date"],
             m["crs"], m["bbox_minLat_minLon_maxLat_maxLon"], m.get("request_url"),
             m.get("saved_to"), m.get("access_date", date.today().isoformat()),
             m.get("acknowledgement"), status),
        )


def insert_provenance(cur) -> None:
    rules = json.loads((P / "normalization_rules.json").read_text(encoding="utf-8"))
    for i, r in enumerate(rules["rules"], start=1):
        cur.execute(
            """INSERT INTO provenance (source_name, source_url, access_date, source_record_id,
                                       entity_type, entity_id, original_field, original_value,
                                       normalized_value, normalization_rule, confidence_status)
               VALUES (%s,%s,%s,%s,'normalization_rule',%s,%s,%s,%s,%s,%s)""",
            ("normalization_rules.json", "project:scripts/normalize_data.py",
             date.today().isoformat(), f"RULE_{i:02d}", r["field"], r["field"],
             str(r["original_example"]), str(r["normalized_example"]), r["rule"],
             r["confidence"]),
        )

    specific = [
        # (entity_type, entity_id, field, original, normalized, rule, confidence, source_name, source_url)
        ("parcel", "P_118661_798", "area",
         "0.025000 हे० (printed in Khatauni + BhuNaksha plot report)",
         "0.025 ha = 250.0 m2",
         "Canonical unit hectare; m2 = ha x 10,000 exactly. No bigha conversion applied.",
         "DERIVED", "UP Bhulekh / UP BhuNaksha", "https://upbhulekh.gov.in/"),
        ("village", "VL_118661", "village_name",
         "मटौर (Hindi) / MATAUR (Latin, assignment)", "Mataur",
         "NFC normalization + official English spelling from the assignment brief; "
         "original preserved in village_name_original.",
         "VERIFIED", "Heuro assignment brief + UP portals", "heuro-assignment-brief"),
        ("village", "VL_118661", "recorded_area_hectares",
         "489.94 ha (assignment)", "489.94 ha stored on the VILLAGE row only",
         "Village area is never used as parcel area (critical separation).",
         "VERIFIED", "Heuro assignment brief", "heuro-assignment-brief"),
        ("village", "VL_118661", "centroid",
         "29.137756, 77.716220 (approximate centroid)",
         "geometry POINT(77.716220 29.137756) tagged ESTIMATED",
         "Approximate village centroid used as the reference point for ALL distances; "
         "never described as a parcel boundary.",
         "ESTIMATED", "Heuro assignment brief", "heuro-assignment-brief"),
        ("climate", "CLM_*", "missing_values",
         "-999.0 (NASA POWER declared fill value)", "NULL (empty cell / SQL NULL)",
         "Sentinel converted to NULL, never to 0; 0 sentinels actually occurred in "
         "this dataset (93/93 observations present).",
         "VERIFIED", "NASA POWER", "https://power.larc.nasa.gov/"),
        ("geodashboard", "VL_118661", "dashboard_metrics",
         "14 displayed count/status values from screenshots",
         "identical 14 values stored in village_digitization.metrics (jsonb)",
         "Displayed values retained verbatim; boolean interpretation not inferred.",
         "VERIFIED", "UP GeoDashboard", "https://upbhulekh.gov.in/GeoDashboard/"),
        ("satellite_observation", "AVAIL_MCD12Q1_LC_TYPE1", "land_cover_class",
         "MCD12Q1.061 LC_Type1 requested for 2026-10-01..2026-10-31",
         "NULL + data_availability row with status UNAVAILABLE",
         "Bundle contains no results CSV and no granule for the requested period: "
         "absence recorded; no value invented; no other year silently substituted.",
         "UNAVAILABLE", "NASA AppEEARS", "https://appeears.earthdatacloud.nasa.gov/"),
        ("parcel", "P_118661_798", "geometry",
         "BhuNaksha rendered map image (scale 1:1785)",
         "NULL geometry + geometry_status UNAVAILABLE",
         "No polygon traced or invented from a picture; distances fall back to the "
         "centroid and are labelled ESTIMATED.",
         "UNAVAILABLE", "UP BhuNaksha",
         "https://upbhunaksha.gov.in/plotreport/13800732118661/798"),
        ("request_validation", "ebe29700-0033-48f6-879f-613c6627763a", "coordinates",
         "latitude 29.137756 / longitude 77.71622 (in the submitted task)",
         "matches Mataur centroid; known incorrect point 21.882/-111.764 absent",
         "Coordinates validated against the assignment constant BEFORE accepting the bundle.",
         "VERIFIED", "NASA AppEEARS", "https://appeears.earthdatacloud.nasa.gov/"),
        ("infrastructure", "INF_road_*", "ref",
         "NH334 (OSM tag)", "NH-334 (alt_name NH-58, alias from assignment brief)",
         "Highway ref formatted to NH-XXX; alias source recorded, not claimed as verified.",
         "DERIVED", "OpenStreetMap", "https://www.openstreetmap.org/"),
        ("distance", "Q4", "distance_metres",
         "n/a (no parcel polygon)", "geodesic metres from village centroid",
         "PostGIS ST_Distance on geography type from villages.centroid; every result "
         "carries distance_basis='village_centroid_estimate'.",
         "ESTIMATED", "derived from OSM + assignment centroid", "project:sql/queries.sql"),
    ]
    for (etype, eid, field, orig, norm, rul, conf, sname, surl) in specific:
        cur.execute(
            """INSERT INTO provenance (source_name, source_url, access_date, source_record_id,
                                       entity_type, entity_id, original_field, original_value,
                                       normalized_value, normalization_rule, confidence_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (sname, surl, date.today().isoformat(), None, etype, eid, field,
             orig, norm, rul, conf),
        )


def main() -> int:
    print("== load_database.py ==")
    ensure_container()
    wait_for_postgres()

    conn = psycopg2.connect(DB_URL)
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            print("[db] applying sql/schema.sql ...")
            cur.execute((SQL / "schema.sql").read_text(encoding="utf-8"))
            print("[db] applying sql/indexes.sql ...")
            cur.execute((SQL / "indexes.sql").read_text(encoding="utf-8"))

            insert_sources(cur)
            insert_admin(cur)
            insert_parcel_data(cur)
            insert_infrastructure(cur)
            insert_observations(cur)
            insert_provenance(cur)

        conn.commit()
        print("[db] commit OK")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    # sanity counts
    conn = psycopg2.connect(DB_URL)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT 'states' t, count(*) n FROM states UNION ALL
            SELECT 'districts', count(*) FROM districts UNION ALL
            SELECT 'tehsils', count(*) FROM tehsils UNION ALL
            SELECT 'villages', count(*) FROM villages UNION ALL
            SELECT 'village_digitization', count(*) FROM village_digitization UNION ALL
            SELECT 'parcels', count(*) FROM parcels UNION ALL
            SELECT 'owners', count(*) FROM owners UNION ALL
            SELECT 'parcel_owners', count(*) FROM parcel_owners UNION ALL
            SELECT 'infrastructure', count(*) FROM infrastructure UNION ALL
            SELECT 'locations', count(*) FROM locations UNION ALL
            SELECT 'climate_observations', count(*) FROM climate_observations UNION ALL
            SELECT 'satellite_observations', count(*) FROM satellite_observations UNION ALL
            SELECT 'data_availability', count(*) FROM data_availability UNION ALL
            SELECT 'satellite_images', count(*) FROM satellite_images UNION ALL
            SELECT 'sources', count(*) FROM sources UNION ALL
            SELECT 'provenance', count(*) FROM provenance
            ORDER BY 1
        """)
        rows = cur.fetchall()
        print(f"\n{'TABLE':<25} ROWS")
        print("-" * 35)
        for r in rows:
            print(f"{r['t']:<25} {r['n']}")
    conn.close()
    print("== done ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
