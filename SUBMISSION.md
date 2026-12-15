# Submission package — Heuro internship technical assessment

**Project:** Land-record knowledge graph for Khasra 798, Mataur (118661), Sardhana (00732), Meerut (138), Uttar Pradesh (09)
**Repository:** https://github.com/Rahulkk12/heuro-land-knowledge-graph
**Applicant:** Rahul Kumar (GitHub: [Rahulkk12](https://github.com/Rahulkk12))
**Pipeline status:** all 7 stages green · 19/19 tests pass · verified end-to-end 2026-12-15
**Report:** [REPORT.pdf](REPORT.pdf) (41 pages, everything in one document)

---

## 1. GitHub repository — ✅ complete

| Required | Where |
|---|---|
| Python scripts | [`scripts/`](scripts/) — 9 stage scripts + [`run_all.py`](run_all.py) (one-shot runner) |
| Raw data | [`data/raw/`](data/raw/) — 19 files, append-only, SHA-256 inventoried |
| Processed data | [`data/processed/`](data/processed/) — 16 canonical files, rebuildable |
| SQL | [`sql/`](sql/) — `schema.sql`, `indexes.sql`, `queries.sql` |
| Ontology | [`ontology/`](ontology/) — `ontology.md`, `ontology.ttl`, `ontology.mmd` |
| Knowledge graph | [`graph/`](graph/) — JSON, GraphML, PNG, `graph_stats.json` |
| README | [`README.md`](README.md) — 22 sections |
| Tests | [`tests/test_pipeline.py`](tests/test_pipeline.py) — 19 checks |

## 2. Raw and cleaned data files — ✅ complete

Originals in `data/raw/` (never modified), normalized copies in `data/processed/` (kept strictly separate):

| Example from brief | File(s) |
|---|---|
| Bhulekh land records | `data/raw/bhulekh/UP Bhulekh 798.pdf` → `data/processed/parcels/{parcels,owners,parcel_owners}.csv` + `khatauni_798_transcription.json` |
| BhuNaksha parcel geometry | `data/raw/bhunaksha/UP BhuNaksha … 798.pdf` (map image) — geometry itself recorded as **UNAVAILABLE**, never traced (see README §14) |
| GeoDashboard JSON | `data/raw/geodashboard/….json` → `data/processed/administrative/geodashboard_status.json` |
| NASA POWER JSON | `data/raw/nasa_power/….json` (+ verified re-fetch) → `data/processed/climate/climate_observations.csv` (31 days) |
| NASA AppEEARS results | `data/raw/appeears/` (bundle zip, results CSVs, metadata XML, request JSON) → `data/processed/satellite/` |
| OpenStreetMap JSON/GeoJSON | `data/raw/openstreetmap/export.geojson` (373 features) → `data/processed/infrastructure/infrastructure.{csv,geojson}` |
| NASA GIBS imagery + metadata | `data/raw/satellite/gibs_…_2026-10-10.{png,json}` + rejected 2026-10-15 tile retained as labelled evidence |

Integrity: `data/processed/inventory.json` (SHA-256 per file) + `test_raw_files_unmodified_and_present`.

## 3. Database schema / SQL setup — ✅ complete

* **Table definitions + relationships + foreign keys:** [`sql/schema.sql`](sql/schema.sql) — 17 tables, FKs, CHECK constraints, PostGIS `geometry` columns with GiST indexes.
* **Spatial setup instructions:** README §9 and §16 Step 6 — Docker `postgis/postgis:16-3.4`, container `heuro-postgis`, port 5433, connection string included.
* **SQL for the six answers:** [`sql/queries.sql`](sql/queries.sql) (blocks `Q1`–`Q6`, incl. `Q4b`, `Q5a`–`Q5d`).
* Each answer JSON embeds the exact SQL it ran: `outputs/question_1_owner.json` … `question_6_graph.json`.
* Setup is idempotent: `python scripts/load_database.py` drops/recreates and reloads; no manual dump needed.

## 4. Ontology diagram and knowledge graph — ✅ complete

* **Ontology diagram:** rendered in [README §10](README.md#10-stage-5--ontology-design) (Mermaid) and source [`ontology/ontology.mmd`](ontology/ontology.mmd).
* **Entity definitions:** [`ontology/ontology.md`](ontology/ontology.md) — 16 classes with meaning + instance counts.
* **Relationship definitions:** 12 relationships with evidence and confidence labels (same file); machine-readable [`ontology/ontology.ttl`](ontology/ontology.ttl) (RDF/Turtle).
* **Actual graph populated from data:** [`graph/knowledge_graph.json`](graph/knowledge_graph.json) — **434 nodes / 464 edges** with attributes; GraphML for Gephi/yEd: [`graph/knowledge_graph.graphml`](graph/knowledge_graph.graphml).
* **Graph visualization:** [`graph/knowledge_graph.png`](graph/knowledge_graph.png) (also README §11 and screenshot `07`).

## 5. README.md — ✅ complete (22 sections)

| Required topic | README section |
|---|---|
| Project objective | §1 Title and summary, §2 Overview |
| Data sources | §5 Data sources and licenses |
| Data acquisition process | §6 Stage 1 audit, §7 Stage 2 acquisition |
| Normalization rules | §8 Stage 3 (table + `normalization_rules.json`) |
| Database design | §9 Stage 4 (PostGIS schema) |
| Ontology and knowledge graph | §10 Stage 5, §11 Stage 6 |
| Assumptions and limitations | §3 Study area (assumptions), §14 Limitations, §15 Confidence labels, §18 Key decisions |
| How to run | §16 Reproducing step by step (Steps 0–10 + one-shot) |
| AI assistance disclosure | §19 AI usage disclosure |

Plus: §12 how the six answers are generated, §13 auto-generated results, §17 testing, §20 NASA GIBS acknowledgement, §21 licenses, §22 future work.

## 6. Walkthrough screenshots — ✅ complete

12 screenshots in [`screenshots/`](screenshots/) — each rendered from real output files, embedded in the README at the matching section:

| File | Shows |
|---|---|
| `01`–`06` | The six question answers: full page each — question, SQL executed, result rows, confidence labels, interpretation notes |
| `07` | Knowledge graph visualization (434/464) |
| `08` | Validation report — 10/10 gates PASS |
| `09` | Database — 17 tables, row counts, PostGIS geometry columns |
| `10` | Test suite — 19 passed |
| `11` | Full `python run_all.py` run — all 8 stages green |
| `12` | Ontology specification |

Source HTML pages (`screenshots/pages/`) and run logs (`screenshots/logs/`) are committed so every screenshot can be regenerated:
`python scripts/render_evidence.py` → capture → `python scripts/build_report.py` → PDF (README §16 Step 10).

---

## Quick verification for the reviewer

```powershell
git clone https://github.com/Rahulkk12/heuro-land-knowledge-graph.git
cd heuro-land-knowledge-graph
pip install -r requirements.txt
python run_all.py          # 8 stages; step 2 works offline too
# → expect: ALL CHECKS PASSED, 434 nodes/464 edges, 6 outputs, 19 passed
```

No answer value in this repository was hand-typed: every number comes from a
stored raw file, a checked API response, or SQL executed against the database
(README §12, §19).
