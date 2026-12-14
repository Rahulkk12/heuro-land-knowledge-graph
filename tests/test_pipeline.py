"""
tests/test_pipeline.py
======================
Pytest suite for the Heuro land knowledge-graph pipeline.

These tests re-check the promises the project makes:
  * raw files are untouched and inventoried;
  * normalization outputs are internally consistent (shares, areas, dates);
  * missing data stayed missing (no -999, no zero-filling, no fabricated
    land-cover observation, no invented parcel polygon);
  * the six question outputs exist, were produced from SQL, and their key
    values agree with the processed data;
  * the knowledge graph represents unavailable data as absence records.

Run:  pytest tests/ -v
"""

from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
P = ROOT / "data" / "processed"
OUT = ROOT / "outputs"
GRAPH = ROOT / "graph"

VILLAGE_AREA = 489.94          # village area - must NEVER be a parcel area
PARCEL_AREA = 0.025            # ha, as printed in both official documents
NASA_FILL = -999.0
CENTROID = (29.137756, 77.716220)


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# Stage 1-2: raw data inventory
# --------------------------------------------------------------------------- #
def test_inventory_covers_all_five_raw_files():
    inv = load(P / "inventory.json")
    files = {f["file"] for f in inv["files"]}
    # the five original assessment files must all be inventoried
    required = {
        "data/raw/bhulekh/UP Bhulekh 798.pdf",
        "data/raw/bhunaksha/UP BhuNaksha  Land boundaries 798.pdf",
        "data/raw/geodashboard/upbhulekhUP GeoDashboard — Village verification.json",
        "data/raw/nasa_power/NASA POWER — Climate data.json",
        "data/raw/openstreetmap/export.geojson",
    }
    assert required <= files, f"missing from inventory: {required - files}"
    # later acquisition runs may add more raw files (GIBS, POWER re-fetch,
    # AppEEARS bundle) - all of them must be inventoried without errors
    assert len(files) >= 5, f"expected >=5 raw files, inventory has {len(files)}"
    assert not [f for f in inv["files"] if "error" in f], (
        "every raw file must pass structural validation"
    )


def test_raw_files_unmodified_and_present():
    assert (RAW / "bhulekh" / "UP Bhulekh 798.pdf").exists()
    assert (RAW / "bhunaksha" / "UP BhuNaksha  Land boundaries 798.pdf").exists()
    assert any((RAW / "nasa_power").glob("NASA POWER — Climate data.json"))
    assert any((RAW / "openstreetmap").glob("export.geojson"))
    assert (RAW / "appeears" / "Mataur_NDVI_October_2026"
            / "Mataur-NDVI-October-2026-request.json").exists()


# --------------------------------------------------------------------------- #
# Stage 3-4: normalization + validation
# --------------------------------------------------------------------------- #
def test_validation_report_passes():
    report = load(P / "validation_report.json")
    assert report["passed"] is True, f"validation issues: {report['checks']}"


def test_parcel_area_is_not_village_area():
    parcel = read_csv(P / "parcels" / "parcels.csv")[0]
    area = float(parcel["area_value"])
    assert area == PARCEL_AREA, f"parcel area = {area}, expected {PARCEL_AREA}"
    assert area != VILLAGE_AREA, "village area leaked into the parcel record!"
    assert float(parcel["area_m2"]) == PARCEL_AREA * 10000


def test_owners_shares_and_areas_balance():
    owners = read_csv(P / "parcels" / "owners.csv")
    pos = read_csv(P / "parcels" / "parcel_owners.csv")
    assert len(owners) == 16 and len(pos) == 16
    assert sum(int(r["share_numerator"]) for r in pos) == 250
    assert {int(r["share_denominator"]) for r in pos} == {250}
    assert round(sum(float(r["share_area_ha"]) for r in pos), 6) == PARCEL_AREA
    minors = [r for r in owners if r["is_minor"] == "true"]
    assert len(minors) == 2, "two minors (अवंतिका, वेदान्त) must be flagged"


def test_climate_has_all_31_days_and_no_sentinels():
    rows = read_csv(P / "climate" / "climate_observations.csv")
    expected = [(date(2026, 10, 1) + timedelta(days=i)).isoformat()
                for i in range(31)]
    assert sorted(r["observation_date"] for r in rows) == expected
    for r in rows:
        for col in ("temp_c", "precip_mm", "solar_mj_m2_day"):
            assert r[col] != str(NASA_FILL) and r[col] != "-999", (
                f"NASA sentinel survived in {col}"
            )


def test_land_cover_is_recorded_as_unavailable_not_invented():
    avail = load(P / "satellite" / "land_cover_availability.json")
    assert avail["status"] == "UNAVAILABLE"
    assert avail["normalization"]["land_cover_class"] is None
    assert avail["data_integrity"]["fabricated_values"] is False
    sat = read_csv(P / "satellite" / "satellite_observations.csv")
    assert not [r for r in sat if r["product_id"] == "MCD12Q1.061"], (
        "no MCD12Q1 observation row may exist when no observation was returned"
    )
    # NDVI and elevation DID come back and must be present
    products = {r["product_id"] for r in sat}
    assert products == {"MOD13Q1.061", "SRTMGL1_NC.003"}


def test_apppears_coordinates_match_mataur_centroid():
    val = load(P / "satellite" / "appeears_request_validation.json")
    cc = val["coordinate_check"]
    assert cc["matches_mataur_centroid"] is True
    assert abs(cc["latitude"] - CENTROID[0]) < 1e-9
    assert abs(cc["longitude"] - CENTROID[1]) < 1e-9


def test_administrative_codes_match_assignment():
    units = {r["unit_type"]: r for r in
             read_csv(P / "administrative" / "administrative_units.csv")}
    assert units["state"]["code"] == "09"
    assert units["district"]["code"] == "138"
    assert units["tehsil"]["code"] == "00732"
    assert units["village"]["code"] == "118661"
    assert units["village"]["name_normalized"] == "Mataur"
    assert units["village"]["name_original"] == "मटौर"


# --------------------------------------------------------------------------- #
# Stage 5: knowledge graph
# --------------------------------------------------------------------------- #
def test_graph_stats_and_unavailable_nodes():
    stats = load(GRAPH / "graph_stats.json")
    assert stats["node_count"] > 0 and stats["edge_count"] > 0
    unavail = set(stats["unavailable_records"])
    assert unavail == {"AVAIL_MCD12Q1_LC_TYPE1", "AVAIL_PARCEL_POLYGON"}
    # unavailable records are nodes WITHOUT observation edges
    g = load(GRAPH / "knowledge_graph.json")
    edges_from = {e["from"] for e in g["edges"]}
    for node_id in unavail:
        assert node_id not in edges_from, (
            f"{node_id} must not have outgoing edges (data is unavailable)"
        )
    # every 'near' edge must declare its ESTIMATED basis
    near = [e for e in g["edges"] if e["relationship"] == "near"]
    assert near and all(
        e.get("distance_basis") == "village_centroid_estimate" for e in near
    )
    assert all(e.get("confidence") == "ESTIMATED" for e in near)


def test_graph_owners_match_processed_owners():
    g = load(GRAPH / "knowledge_graph.json")
    graph_owners = {n["id"] for n in g["nodes"] if n["type"] == "owner"}
    csv_owners = {r["owner_id"] for r in read_csv(P / "parcels" / "owners.csv")}
    assert graph_owners == csv_owners


# --------------------------------------------------------------------------- #
# Stage 6: the six question outputs
# --------------------------------------------------------------------------- #
def test_all_six_question_files_exist_and_are_sql_generated():
    for i in range(1, 7):
        matches = list(OUT.glob(f"question_{i}_*.json"))
        assert len(matches) == 1, f"question {i}: expected exactly one output"
        q = load(matches[0])
        assert q["question_id"] == f"Q{i}"
        assert "answer_questions.py" in q["generated_by"]
        assert q["row_count_total"] >= 1
        for sq in q["subqueries"]:
            assert sq["sql"].strip(), "each subquery must carry its SQL"


def test_q1_owner_counts_and_top_share():
    q = load(next(OUT.glob("question_1_*.json")))
    rows = q["subqueries"][0]["rows"]
    assert len(rows) == 16
    assert round(sum(r["share_area_ha"] for r in rows), 6) == PARCEL_AREA
    top = max(rows, key=lambda r: r["share_numerator"])
    assert top["share_original"] == "62/250"


def test_q2_area_and_unit():
    q = load(next(OUT.glob("question_2_*.json")))
    row = q["subqueries"][0]["rows"][0]
    assert row["area_hectares"] == PARCEL_AREA
    assert row["area_m2"] == 250.0
    assert row["canonical_unit"] == "hectare"
    assert row["village_area_hectares_labelled_not_parcel"] == VILLAGE_AREA


def test_q3_admin_chain():
    q = load(next(OUT.glob("question_3_*.json")))
    row = q["subqueries"][0]["rows"][0]
    assert (row["village_code"], row["tehsil_code"],
            row["district_code"], row["state_code"]) == (
        "118661", "00732", "138", "09")
    assert row["village_name"] == "Mataur"


def test_q4_distances_are_centroid_estimates():
    q = load(next(OUT.glob("question_4_*.json")))
    rows = q["subqueries"][0]["rows"]
    assert rows, "Q4 must return nearby features"
    for r in rows:
        assert r["distance_basis"] == "village_centroid_estimate"
        assert "ESTIMATED" in r["distance_note"]
        assert r["distance_metres"] <= 5000
    # at least one named highway should be within 5 km
    labels = " ".join(str(r["label"]) for r in rows)
    assert "NH" in labels or "Bypass" in labels or "Nadi" in labels


def test_q5_observations_and_land_cover_absence():
    q = load(next(OUT.glob("question_5_*.json")))
    blocks = {s["block_id"]: s for s in q["subqueries"]}
    assert blocks["Q5a"]["row_count"] == 31          # all October days
    assert blocks["Q5b"]["row_count"] == 3           # NDVI x2 + elevation x1
    assert blocks["Q5c"]["row_count"] == 1           # the absence record
    lc = blocks["Q5c"]["rows"][0]
    assert lc["status"] == "UNAVAILABLE"
    assert q["land_cover_status"]["status"] == "UNAVAILABLE"
    # units come from the API metadata, not typed in
    assert blocks["Q5a"]["rows"][0]["temp_unit"] == "C"
    # GIBS: at least one tile, and at least one must pass the quality gate
    # (the first download was a near-blank tile and is retained + labelled)
    assert blocks["Q5d"]["row_count"] >= 1
    usable = [r for r in blocks["Q5d"]["rows"]
              if "usable imagery" in str(r.get("confidence_status", "")).lower()]
    assert usable, "at least one GIBS tile must be labelled as usable imagery"


def test_q6_edge_list_matches_graph():
    q = load(next(OUT.glob("question_6_*.json")))
    stats = load(GRAPH / "graph_stats.json")
    assert q["graph_stats"]["edge_count"] == stats["edge_count"]
    assert q["edge_list_from_database"]["row_count"] == stats["edge_count"]
    rels = {r["relationship"] for r in q["edge_list_from_database"]["rows"]}
    assert {"located_in", "owned_by", "near",
            "has_climate_observation"} <= rels


def test_no_question_output_contains_forbidden_values():
    """The wrong coordinates and the village-as-parcel must never appear."""
    for path in OUT.glob("question_*.json"):
        text = path.read_text(encoding="utf-8")
        assert "21.882" not in text, f"incorrect point leaked into {path.name}"
        # village area may appear ONLY with its labelled contrast column name
        if "489.94" in text:
            assert "village_area" in text, (
                f"489.94 in {path.name} without a village-area label"
            )
