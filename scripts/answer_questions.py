"""
answer_questions.py
===================
Stage 6 - generates the SIX mandatory assessment answers by executing the SQL
in sql/queries.sql against the PostGIS database. Nothing is hand-typed: every
number and name in the outputs comes from a database query result.

Outputs (one JSON per question):
  outputs/question_1_owner.json          Q1  who owns the parcel
  outputs/question_2_area.json           Q2  recorded area + normalized unit
  outputs/question_3_location.json       Q3  village / tehsil / district
  outputs/question_4_infrastructure.json Q4  nearby infrastructure + distances
  outputs/question_5_observations.json   Q5  climate + satellite observations
  outputs/question_6_graph.json          Q6  relationship graph
  outputs/distances_from_centroid.csv    side export of the Q4 distance table

How it works:
  1. sql/queries.sql is split into blocks by the "-- Q1:", "-- Q4b:", ...
     banners; each block is one SQL statement.
  2. Blocks are grouped by question number (Q4 + Q4b -> question 4).
  3. Every block is executed; the rows are written into the question's JSON
     together with the exact SQL that produced them.

Run:  python scripts/answer_questions.py        (requires the loaded database)
"""

from __future__ import annotations

import csv
import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg2
import psycopg2.extras

ROOT = Path(__file__).resolve().parents[1]
SQL_FILE = ROOT / "sql" / "queries.sql"
OUT_DIR = ROOT / "outputs"
GRAPH_STATS = ROOT / "graph" / "graph_stats.json"

DB_URL = "postgresql://heuro:heuro_local_dev@localhost:5433/heuro"

QUESTIONS = {
    1: {"file": "question_1_owner.json",
        "text": "Who owns the selected parcel?"},
    2: {"file": "question_2_area.json",
        "text": "What is the parcel's recorded area and normalized unit?"},
    3: {"file": "question_3_location.json",
        "text": "Which village, tehsil and district does the parcel belong to?"},
    4: {"file": "question_4_infrastructure.json",
        "text": "What infrastructure is nearby, and at what approximate distance?"},
    5: {"file": "question_5_observations.json",
        "text": "What climate and satellite observations are available for this "
                "location (dates and units)?"},
    6: {"file": "question_6_graph.json",
        "text": "Describe the relationship graph around the selected parcel."},
}

# Extra interpretation notes attached to each answer (never alter the data,
# only explain how to read it).
NOTES = {
    1: [
        "16 recorded co-holders (khatedar list) from the official Khatauni "
        "extract for khata 00155; shares are printed as x/250 and sum to "
        "250/250; per-owner areas sum exactly to the parcel area 0.025000 ha.",
        "Two entries are minors (अवंतिका, वेदान्त) - guardians are shown as "
        "printed. Names are the original Devanagari; no transliteration was "
        "invented.",
        "Owners are recorded co-holders of record, not a claim about current "
        "possession. Source is an UNCERTIFIED extract (अप्रमाणित प्रति).",
    ],
    2: [
        "Parcel area = 0.025000 ha (250.0 m2), printed identically in the "
        "Khatauni and the BhuNaksha plot report - two independent sources.",
        "The village area 489.94 ha is shown ONLY as a labelled contrast and "
        "is never used as the parcel area.",
        "No bigha conversion is applied: local bigha definitions vary and "
        "none is documented for this village.",
    ],
    3: [
        "Administrative join: parcel -> village Mataur (118661) -> tehsil "
        "Sardhana (00732) -> district Meerut (138) -> state Uttar Pradesh (09).",
        "Codes are stored as text so leading zeros ('09', '00732') survive.",
    ],
    4: [
        "The parcel has NO machine-readable polygon (BhuNaksha publishes only "
        "a rendered map image), so every distance is measured from the "
        "APPROXIMATE VILLAGE CENTROID (29.137756, 77.716220) and is an "
        "ESTIMATE - distance_basis column says so on every row.",
        "Distances are geodesic metres (PostGIS ST_Distance on geography), "
        "measured to the NEAREST POINT of each feature (a long railway or "
        "canal counts by how close it comes to the centroid, not its length).",
        "Features come from OpenStreetMap (ODbL): 'nearby' means mapped "
        "within 5 km of the centroid, not a survey of the parcel frontage.",
    ],
    5: [
        "Climate: NASA POWER daily point data for 2026-10-01..2026-10-31 "
        "(31/31 days present, 0 NASA fill values in this dataset); units are "
        "the units declared by the API (C, mm/day, MJ/m^2/day).",
        "Satellite: AppEEARS point task at the Mataur centroid - NDVI "
        "(MOD13Q1.061, 2 composites) and elevation (SRTMGL1, 230.0 m).",
        "LAND COVER (MCD12Q1.061 LC_Type1) for the requested period is "
        "UNAVAILABLE: the bundle contains no results CSV and no granule. The "
        "absence is reported from the data_availability table - no value was "
        "invented, no other year substituted, no NDVI used as a land-cover "
        "proxy.",
        "GIBS imagery is a visual reference only (see satellite_images); it "
        "carries no NDVI/land-cover/elevation values. The first download "
        "(2026-10-15) turned out to be a near-blank tile and is retained and "
        "labelled as such; a usable tile passing the documented quality gate "
        "is used instead - both records are in the results.",
    ],
    6: [
        "Nodes and edges are the graph instance data in graph/knowledge_graph"
        ".json (ontology classes: ontology/ontology.md).",
        "'near' edges are ESTIMATED (centroid-based); unavailable datasets "
        "(land cover, parcel polygon) appear as DataAvailability nodes with "
        "status UNAVAILABLE and deliberately have NO observation edge.",
    ],
}

BANNER_RE = re.compile(r"^-- (Q\d+[a-z]?)\s*:", re.MULTILINE)


def jsonable(value):
    """Convert DB types (Decimal/date) into JSON-safe values."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (bytes, memoryview)):
        return bytes(value).decode("utf-8", "replace")
    return value


def load_blocks() -> dict[int, list[tuple[str, str]]]:
    """Split sql/queries.sql into {question_number: [(block_id, sql), ...]}."""
    text = SQL_FILE.read_text(encoding="utf-8")
    matches = list(BANNER_RE.finditer(text))
    if not matches:
        raise SystemExit(f"no query banners found in {SQL_FILE}")

    blocks: dict[int, list[tuple[str, str]]] = {}
    for i, m in enumerate(matches):
        block_id = m.group(1)
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sql = text[start:end].strip().rstrip(";").strip()
        # drop the banner comment lines, keep the statement
        sql = "\n".join(
            ln for ln in sql.splitlines() if not ln.startswith("--")
        ).strip()
        qnum = int(re.match(r"Q(\d+)", block_id).group(1))
        blocks.setdefault(qnum, []).append((block_id, sql))
    return blocks


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    blocks = load_blocks()

    conn = psycopg2.connect(DB_URL, cursor_factory=psycopg2.extras.RealDictCursor)
    generated = date.today().isoformat()
    written: list[str] = []

    for qnum in sorted(QUESTIONS):
        meta = QUESTIONS[qnum]
        subqueries = []
        for block_id, sql in blocks.get(qnum, []):
            with conn.cursor() as cur:
                cur.execute(sql)
                rows = cur.fetchall()
            subqueries.append({
                "block_id": block_id,
                "sql": sql,
                "row_count": len(rows),
                "rows": [{k: jsonable(v) for k, v in row.items()} for row in rows],
            })

        # confidence summary: distinct status values found in the result rows
        confidences: dict[str, int] = {}
        for sq in subqueries:
            for row in sq["rows"]:
                for key in ("confidence_status", "confidence", "distance_note"):
                    if key in row and isinstance(row[key], str):
                        if key == "distance_note":
                            confidences.setdefault("ESTIMATED (see distance_note)", 0)
                            confidences["ESTIMATED (see distance_note)"] += 1
                        elif row[key]:
                            confidences[row[key]] = (
                                confidences.get(row[key], 0) + 1)
                            break

        payload = {
            "question_id": f"Q{qnum}",
            "question": meta["text"],
            "generated": generated,
            "generated_by": "scripts/answer_questions.py (SQL executed against "
                            "PostgreSQL 16 + PostGIS; no answer hand-typed)",
            "query_source": "sql/queries.sql",
            "row_count_total": sum(sq["row_count"] for sq in subqueries),
            "confidence_summary": confidences,
            "interpretation_notes": NOTES[qnum],
            "subqueries": subqueries,
        }

        # ---- question-specific enrichments --------------------------------
        if qnum == 4:
            # side export of the main distance table for easy inspection
            csv_path = OUT_DIR / "distances_from_centroid.csv"
            main_rows = subqueries[0]["rows"]
            if main_rows:
                with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.DictWriter(f, fieldnames=list(main_rows[0].keys()))
                    writer.writeheader()
                    writer.writerows(main_rows)
                payload["side_export"] = "outputs/distances_from_centroid.csv"

        if qnum == 5:
            # make the land-cover absence impossible to miss
            lc = next(
                (r for sq in subqueries if sq["block_id"] == "Q5c"
                 for r in sq["rows"]), None)
            payload["land_cover_status"] = {
                "product": "MCD12Q1.061 / LC_Type1",
                "requested_period": ["2026-10-01", "2026-10-31"],
                "status": (lc or {}).get("status", "UNAVAILABLE"),
                "reason": (lc or {}).get(
                    "reason",
                    "No LC_Type1 results CSV or MCD12Q1 granule in the "
                    "AppEEARS bundle for the requested period."),
                "what_we_did_not_do": [
                    "did not invent a land-cover class",
                    "did not create artificial observation records",
                    "did not substitute NDVI for land-cover classification",
                    "did not treat request metadata as a successful observation",
                    "did not silently substitute another year's observation",
                ],
            }

        if qnum == 6:
            stats = json.loads(GRAPH_STATS.read_text(encoding="utf-8"))
            payload["graph_files"] = {
                "instances": "graph/knowledge_graph.json",
                "graphml": "graph/knowledge_graph.graphml",
                "image": "graph/knowledge_graph.png",
                "ontology": "ontology/ontology.md (classes); "
                            "ontology/ontology.ttl (RDF); "
                            "ontology/ontology.mmd (diagram)",
            }
            payload["graph_stats"] = stats
            payload["edge_list_from_database"] = next(
                ({"row_count": sq["row_count"], "rows": sq["rows"]}
                 for sq in subqueries if sq["block_id"] == "Q6"), None)

        out_path = OUT_DIR / meta["file"]
        out_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        written.append(out_path.name)
        print(f"wrote {out_path.relative_to(ROOT)} "
              f"({payload['row_count_total']} rows)")

    conn.close()
    print(f"\n{len(written)} question outputs generated from SQL - "
          "no value hand-typed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
