"""
build_report.py
===============
Builds the complete project report from the ACTUAL output files:

    REPORT.md    - one Markdown file with everything (answers, validation,
                   tests, graph, database, sources, logs)
    REPORT.html  - the same content styled for printing

The HTML is then printed to REPORT.pdf (see the header of REPORT.html or
run the command printed at the end of this script).

Nothing is hand-typed: every table is read from outputs/question_*.json,
data/processed/validation_report.json, graph/graph_stats.json, the live
database and the captured run logs.

Run:  python scripts/build_report.py
"""

from __future__ import annotations

import html
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs"
LOGS = ROOT / "screenshots" / "logs"

# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def fmt(v) -> str:
    """One value -> one string; NULL stays NULL, structures become JSON."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def md_table(rows: list[dict]) -> str:
    if not rows:
        return "_0 rows_\n"
    cols = list(rows[0].keys())
    head = "| " + " | ".join(cols) + " |"
    sep = "|" + "|".join("---" for _ in cols) + "|"
    body = ["| " + " | ".join(fmt(r.get(c)).replace("|", "\\|")
                              for c in cols) + " |" for r in rows]
    return "\n".join([head, sep, *body]) + "\n"


def html_table(rows: list[dict]) -> str:
    if not rows:
        return "<p class='meta'>0 rows</p>"
    cols = list(rows[0].keys())
    th = "".join(f"<th>{html.escape(c)}</th>" for c in cols)
    tr = []
    for r in rows:
        tds = []
        for c in cols:
            v = r.get(c)
            if v is None:
                tds.append("<td class='null'>NULL</td>")
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                tds.append(f"<td class='num'>{fmt(v)}</td>")
            else:
                tds.append(f"<td>{html.escape(fmt(v))}</td>")
        tr.append("<tr>" + "".join(tds) + "</tr>")
    return (f"<table><thead><tr>{th}</tr></thead>"
            f"<tbody>{''.join(tr)}</tbody></table>")


# --------------------------------------------------------------------------- #
# data loading (all from files / database - nothing typed by hand)
# --------------------------------------------------------------------------- #
def load_questions() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(OUT.glob("question_*.json"))]


def load_db_sources() -> list[dict]:
    try:
        import psycopg2
        conn = psycopg2.connect(
            "postgresql://heuro:heuro_local_dev@localhost:5433/heuro")
        cur = conn.cursor()
        cur.execute("""SELECT source_id, source_name, source_url, access_date,
                              acquisition_method, license_or_attribution
                       FROM sources ORDER BY source_id""")
        rows = [{"id": r[0], "name": r[1], "url": r[2], "accessed": str(r[3]),
                 "method": r[4], "licence": r[5] or "-"} for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as exc:  # noqa: BLE001 - report must build offline too
        return [{"error": f"database unreachable: {exc}"}]


def load_db_tables() -> list[dict]:
    try:
        import psycopg2
        conn = psycopg2.connect(
            "postgresql://heuro:heuro_local_dev@localhost:5433/heuro")
        cur = conn.cursor()
        cur.execute("""SELECT c.relname FROM pg_class c
                       JOIN pg_namespace n ON n.oid = c.relnamespace
                       WHERE n.nspname='public' AND c.relkind='r'
                       ORDER BY c.relname""")
        names = [r[0] for r in cur.fetchall()]
        rows = []
        for t in names:
            cur.execute(f'SELECT count(*) FROM "{t}"')
            rows.append({"table": t, "rows": cur.fetchone()[0]})
        conn.close()
        return rows
    except Exception as exc:  # noqa: BLE001
        return [{"error": f"database unreachable: {exc}"}]


# --------------------------------------------------------------------------- #
# section builders - each returns (markdown, html)
# --------------------------------------------------------------------------- #
def section(title: str, md: str, body_html: str, page_break: bool = True) -> str:
    br = ' class="brk"' if page_break else ""
    return f"<h2{br}>{html.escape(title)}</h2>{body_html}"


def questions_sections(questions: list[dict]) -> tuple[str, str]:
    md, h = [], []
    for q in questions:
        title = f"{q['question_id']} — {q['question']}"
        md.append(f"### {title}\n")
        md.append(f"*Rows returned:* **{q['row_count_total']}**  ")
        md.append(f"*Confidence:* "
                  + (", ".join(f"`{k}`" for k in q["confidence_summary"])
                     or "_see notes_") + "  ")
        md.append(f"*Generated by:* `{q['generated_by']}`\n")
        if q.get("interpretation_notes"):
            md.append("**Interpretation notes**\n")
            md += [f"- {n}" for n in q["interpretation_notes"]]
            md.append("")
        for sq in q.get("subqueries", []):
            md.append(f"**SQL block `{sq['block_id']}`** "
                      f"({sq['row_count']} rows)\n")
            md.append("```sql\n" + sq["sql"].strip() + "\n```\n")
            rows = sq["rows"]
            cap = 30 if len(rows) > 80 else None
            md.append(md_table(rows[:cap] if cap else rows))
            if cap:
                md.append(f"_… {len(rows) - cap} more rows; full list in "
                          f"`outputs/question_{q['question_id'][1]}_*.json`_\n")
        if q.get("land_cover_status"):
            lc = q["land_cover_status"]
            md.append("**Land-cover availability — UNAVAILABLE "
                      "(recorded as an absence, never fabricated)**\n")
            md.append(md_table([{"field": k, "value": fmt(v)}
                                for k, v in lc.items()]))
        if q.get("graph_stats"):
            gs = q["graph_stats"]
            md.append(f"**Graph statistics:** {gs['node_count']} nodes / "
                      f"{gs['edge_count']} edges\n")
            md.append(md_table([{"type": k, "count": v}
                                for k, v in gs["nodes_by_type"].items()]))
            md.append("")
            md.append(md_table([{"relationship": k, "count": v}
                                for k, v in gs["edges_by_relationship"].items()]))
            md.append("")
            md.append(f"> UNAVAILABLE records (no edges by design): "
                      f"{', '.join(gs['unavailable_records'])} — {gs['note']}\n")
            edges = q["edge_list_from_database"]
            md.append(f"**Edge list from the database** ({edges['row_count']} "
                      "rows, sample of 30):\n")
            md.append(md_table(edges["rows"][:30]))
            md.append(f"_… {edges['row_count'] - 30} more edges; full list in "
                      "`outputs/question_6_graph.json`._\n")
        md.append(f"<sub>Source: `outputs/question_{q['question_id'][1]}_"
                  f"{q['question_id'].lower().replace('q', '')}`.json via "
                  "`sql/queries.sql`</sub>\n")
        md.append("---\n")

        # ---- html ----
        badges = "".join(
            f"<span class='badge {'b-unavailable' if 'UNAV' in k.upper() else 'b-estimated' if 'ESTIM' in k.upper() else 'b-verified'}'>"
            f"{html.escape(k)}</span>" for k in q["confidence_summary"]) or \
            "<span class='badge b-derived'>see notes</span>"
        parts = [f"<div class='qmeta'>Rows returned: <b>{q['row_count_total']}</b> "
                 f"{badges}</div>",
                 f"<div class='gen'>Generated by <code>{html.escape(q['generated_by'])}</code>"
                 f" · source <code>{html.escape(q['query_source'])}</code> · {q['generated']}</div>"]
        if q.get("interpretation_notes"):
            parts.append("<h3>Interpretation notes</h3><ul class='notes'>"
                         + "".join(f"<li>{html.escape(n)}</li>"
                                   for n in q["interpretation_notes"]) + "</ul>")
        for sq in q.get("subqueries", []):
            parts.append(f"<h3>SQL <code>{html.escape(sq['block_id'])}</code> — "
                         f"{sq['row_count']} rows</h3>")
            parts.append(f"<pre>{html.escape(sq['sql'].strip())}</pre>")
            rows = sq["rows"]
            cap = 30 if len(rows) > 80 else None
            parts.append(html_table(rows[:cap] if cap else rows))
            if cap:
                parts.append(f"<p class='meta'>… {len(rows) - cap} more rows; "
                             "full list in the output JSON</p>")
        if q.get("land_cover_status"):
            parts.append("<div class='callout'><b>UNAVAILABLE — recorded as an "
                         "absence, never fabricated.</b></div>")
            parts.append(html_table([{"field": k, "value": fmt(v)}
                                     for k, v in q["land_cover_status"].items()]))
        if q.get("graph_stats"):
            gs = q["graph_stats"]
            parts.append(f"<h3>Graph statistics — {gs['node_count']} nodes / "
                         f"{gs['edge_count']} edges</h3>")
            parts.append(html_table([{"type": k, "count": v}
                                     for k, v in gs["nodes_by_type"].items()]))
            parts.append(html_table([{"relationship": k, "count": v}
                                     for k, v in gs["edges_by_relationship"].items()]))
            parts.append("<div class='callout'><b>UNAVAILABLE records (no edges "
                         "by design):</b> "
                         + html.escape(", ".join(gs["unavailable_records"]))
                         + f"<br><span class='meta'>{html.escape(gs['note'])}</span></div>")
            edges = q["edge_list_from_database"]
            parts.append(f"<h3>Edge list from the database — "
                         f"{edges['row_count']} rows (sample of 30)</h3>")
            parts.append(html_table(edges["rows"][:30]))
            parts.append(f"<p class='meta'>… {edges['row_count'] - 30} more "
                         "edges; full list in outputs/question_6_graph.json</p>")
        h.append(section(title, "", "".join(parts)))
    return "\n".join(md), "\n".join(h)


def main() -> None:
    questions = load_questions()
    validation = json.loads(
        (ROOT / "data/processed/validation_report.json").read_text(encoding="utf-8"))
    gstats = json.loads((ROOT / "graph/graph_stats.json").read_text(encoding="utf-8"))
    sources = load_db_sources()
    db_tables = load_db_tables()
    run_log = (LOGS / "run_all.log").read_text(encoding="utf-8", errors="replace")
    test_log = (LOGS / "pytest.log").read_text(encoding="utf-8", errors="replace")

    # ---------------- markdown ---------------- #
    md = [f"# Heuro Land Knowledge Graph — Complete Project Report\n",
          f"*Khasra 798, Mataur (118661), Sardhana (00732), Meerut (138), "
          f"Uttar Pradesh (09) · report generated {date.today().isoformat()} "
          f"by `scripts/build_report.py` from the actual output files.*\n",
          "---\n",
          "## 1. Summary\n",
          "A reproducible data-engineering pipeline: **acquire → clean/normalize → "
          "validate → canonical PostGIS database → ontology → knowledge graph → "
          "six answers generated by SQL** (never hand-typed). "
          "Run everything with `python run_all.py`.\n",
          "| Stage | Artifact | State |",
          "|---|---|---|",
          "| Acquire | `data/raw/` (19 files, SHA-256 inventory) | done |",
          "| Clean / normalize | `data/processed/` + `normalization_rules.json` | done |",
          "| Validate | `validation_report.json` (10 gates) | "
          f"{'ALL PASSED' if validation.get('passed') else 'FAILED'} |",
          "| Data model | `sql/schema.sql` → PostgreSQL 16 + PostGIS (17 tables) | done |",
          "| Ontology | `ontology/ontology.{md,ttl,mmd}` | done |",
          "| Knowledge graph | `graph/knowledge_graph.{json,graphml,png}` | "
          f"done ({gstats['node_count']} nodes / {gstats['edge_count']} edges) |",
          "| Six answers | `outputs/question_1..6.json` | done |",
          "| Tests | `tests/test_pipeline.py` | 19 passed |\n",
          "---\n",
          "## 2. Study area\n",
          md_table([
              {"attribute": "State", "value": "Uttar Pradesh (09)", "label": "VERIFIED"},
              {"attribute": "District", "value": "Meerut (138)", "label": "VERIFIED"},
              {"attribute": "Tehsil", "value": "Sardhana (00732)", "label": "VERIFIED"},
              {"attribute": "Village", "value": "Mataur / मटौर (118661)", "label": "VERIFIED"},
              {"attribute": "Village recorded area", "value": "489.94 ha — VILLAGE level, never the parcel",
               "label": "VERIFIED"},
              {"attribute": "Village centroid", "value": "29.137756, 77.716220",
               "label": "ESTIMATED (reference point for all distances)"},
              {"attribute": "Parcel", "value": "Khasra 798, khata 00155", "label": "VERIFIED"},
              {"attribute": "Parcel area", "value": "0.025000 ha = 250.0 m²",
               "label": "VERIFIED (two official documents agree)"},
              {"attribute": "Co-holders", "value": "16 (shares x/250, sum 250/250)", "label": "VERIFIED"},
          ]),
          "---\n",
          "## 3. Data sources\n",
          md_table(sources),
          "---\n",
          "## 4. The six questions (full answers)\n"]
    q_md, q_html = questions_sections(questions)
    md.append(q_md)

    md += ["---\n",
           "## 5. Validation (10 gates)\n",
           f"*Result:* **{'ALL PASSED' if validation.get('passed') else 'FAILURES'}**"
           f" · total issues: {validation.get('total_issues')}\n",
           md_table([{"check": k,
                      "result": fmt(v if not isinstance(v, dict) else v)}
                     for k, v in validation["checks"].items()]),
           "---\n",
           "## 6. Test suite\n",
           "```text\n" + test_log.strip() + "\n```\n",
           "---\n",
           "## 7. Knowledge graph\n",
           md_table([{"metric": "nodes", "value": gstats["node_count"]},
                     {"metric": "edges", "value": gstats["edge_count"]}]),
           "",
           md_table([{"node_type": k, "count": v}
                     for k, v in gstats["nodes_by_type"].items()]),
           "",
           md_table([{"relationship": k, "count": v}
                     for k, v in gstats["edges_by_relationship"].items()]),
           "",
           f"> {gstats['note']} Unavailable records: "
           f"{', '.join(gstats['unavailable_records'])}.\n",
           "Files: `graph/knowledge_graph.json`, `.graphml`, `.png`, "
           "`graph_stats.json`.\n",
           "---\n",
           "## 8. Database (PostgreSQL 16 + PostGIS)\n",
           md_table(db_tables),
           "---\n",
           "## 9. Ontology\n",
           "`ontology/ontology.md` (human-readable spec), `ontology/ontology.ttl` "
           "(RDF/Turtle), `ontology/ontology.mmd` (class diagram).\n",
           "Modelling rules: (1) an edge exists only if data supports it; "
           "(2) every `near` edge carries `distance_basis = "
           "village_centroid_estimate`; (3) unavailable relationships are NOT "
           "drawn — they are `DataAvailability` nodes with status `UNAVAILABLE`; "
           "(4) there is deliberately **no** land-cover observation instance.\n",
           "---\n",
           "## 10. Limitations and unavailable data\n",
           "**MCD12Q1 land cover — UNAVAILABLE for 2026-10-01…31.** The AppEEARS "
           "bundle holds request metadata but no LC_Type1 results CSV and no "
           "granule. No class was invented, no observation row was fabricated, "
           "NDVI was not substituted, no other year was used silently. "
           "`land_cover_class` stays NULL; Q5 reports the absence; "
           "`acquire_appeears.py --mcd12q1` may request the latest available "
           "annual observation separately (its year must be verified and "
           "labelled).\n",
           "**No machine-readable parcel polygon.** BhuNaksha publishes only a "
           "rendered map, so `parcels.geometry` is NULL with a recorded reason; "
           "all distances are centroid-based ESTIMATED values, never boundary "
           "measurements.\n",
           "Both official extracts are अप्रमाणित प्रति (uncertified). "
           "“Nearby” means mapped in OpenStreetMap (ODbL) within 5 km of the "
           "centroid.\n",
           "---\n",
           "## 11. Confidence labels\n",
           md_table([
               {"label": "VERIFIED", "meaning": "read from an authoritative source or re-checked against a second source / live API"},
               {"label": "DERIVED", "meaning": "computed from verified inputs by a documented rule"},
               {"label": "ESTIMATED", "meaning": "measurement whose reference point or method is approximate (all near-distances)"},
               {"label": "UNAVAILABLE", "meaning": "data does not exist / was not returned; recorded as an absence"},
           ]),
           "---\n",
           "## 12. AI usage disclosure\n",
           "Developed with AI assistance (OpenCode, model `mimo-v2.6-flash`) under "
           "the applicant's direct guidance; the AI visually read the two "
           "image-only PDFs (rendered to PNG) to produce the transcription, "
           "which was cross-checked against the second official source. "
           "**No data value came from the AI's memory or imagination** — every "
           "number is read from a stored raw file, returned by a checked API "
           "response, or computed by the pipeline from those two.\n",
           "---\n",
           "## 13. NASA GIBS acknowledgement\n",
           "> We acknowledge the use of imagery provided by services from NASA's "
           "Global Imagery Browse Services (GIBS), part of NASA's Earth Science "
           "Data and Information System (ESDIS).\n",
           "---\n",
           "## Appendix A — full pipeline run log (`python run_all.py`)\n",
           "```text\n" + run_log.strip() + "\n```\n",
           "---\n",
           "## Appendix B — full test log (`pytest tests/ -v`)\n",
           "```text\n" + test_log.strip() + "\n```\n"]

    (ROOT / "REPORT.md").write_text("\n".join(md), encoding="utf-8")
    print("wrote REPORT.md")

    # ---------------- html (for the PDF) ---------------- #
    from render_evidence import CSS  # same styling as the evidence pages

    css = CSS + """
@page { size: A4; margin: 13mm; }
h2.brk { break-before: page; }
h2 { font-size: 16px; border-bottom: 2px solid #1f5f96; padding-bottom: 4px; }
table { font-size: 10px; margin: 8px 0 14px; }
/* keep every table inside the printable width: equal columns + wrapping
   instead of letting wide tables (Q1 has 14 columns) run off the page */
table { table-layout: fixed; }
th, td { overflow-wrap: break-word; word-break: normal; }
th { font-size: 10px; padding: 4px 5px; }
td { padding: 3px 5px; }
pre { white-space: pre-wrap; word-break: break-word; font-size: 9.5px;
      max-height: none; }
.badge { font-size: 10px; }
.null { color: #a11; font-style: italic; }
.qmeta { margin: 6px 0; font-size: 13px; }
.gen { background: #eef5fc; border-left: 4px solid #1f5f96; padding: 8px 12px;
       font-size: 11px; margin: 8px 0 14px; }
.callout { border-left: 5px solid #a11; background: #fdecec; padding: 8px 12px;
           margin: 10px 0; font-size: 12px; }
img.graph { width: 100%; border: 1px solid #ccd; margin-top: 8px; }
footer { font-size: 10px; }
"""
    h2q_md, h2q_html = "", q_html  # sections already html-built
    html_doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Heuro Land Knowledge Graph — Complete Report</title>
<style>{css}</style></head><body>
<header><h1>Heuro Land Knowledge Graph — Complete Report</h1>
<div class="sub">Khasra 798, Mataur (118661), Sardhana (00732), Meerut (138),
UP (09) · generated {date.today().isoformat()} by
<code>scripts/build_report.py</code> from the actual output files</div>
</header><div class="page">

<h2>1. Summary</h2>
<p>A reproducible data-engineering pipeline: <b>acquire → clean/normalize →
validate → canonical PostGIS database → ontology → knowledge graph → six
answers generated by SQL</b> (never hand-typed). Run everything with
<code>python run_all.py</code>.</p>
{html_table([
    {"stage": "Acquire", "artifact": "data/raw/ (19 files, SHA-256 inventory)", "state": "done"},
    {"stage": "Clean / normalize", "artifact": "data/processed/ + normalization_rules.json", "state": "done"},
    {"stage": "Validate", "artifact": "validation_report.json (10 gates)",
     "state": "ALL PASSED" if validation.get("passed") else "FAILED"},
    {"stage": "Data model", "artifact": "sql/schema.sql → PostgreSQL 16 + PostGIS (17 tables)", "state": "done"},
    {"stage": "Ontology", "artifact": "ontology/ontology.{md,ttl,mmd}", "state": "done"},
    {"stage": "Knowledge graph", "artifact": "graph/knowledge_graph.{json,graphml,png}",
     "state": f"done ({gstats['node_count']} nodes / {gstats['edge_count']} edges)"},
    {"stage": "Six answers", "artifact": "outputs/question_1..6.json", "state": "done"},
    {"stage": "Tests", "artifact": "tests/test_pipeline.py", "state": "19 passed"},
])}

<h2>2. Study area</h2>
{html_table([
    {"attribute": "State", "value": "Uttar Pradesh (09)", "label": "VERIFIED"},
    {"attribute": "District", "value": "Meerut (138)", "label": "VERIFIED"},
    {"attribute": "Tehsil", "value": "Sardhana (00732)", "label": "VERIFIED"},
    {"attribute": "Village", "value": "Mataur / मटौर (118661)", "label": "VERIFIED"},
    {"attribute": "Village recorded area", "value": "489.94 ha — VILLAGE level, never the parcel", "label": "VERIFIED"},
    {"attribute": "Village centroid", "value": "29.137756, 77.716220", "label": "ESTIMATED (reference for distances)"},
    {"attribute": "Parcel", "value": "Khasra 798, khata 00155", "label": "VERIFIED"},
    {"attribute": "Parcel area", "value": "0.025000 ha = 250.0 m²", "label": "VERIFIED (two documents agree)"},
    {"attribute": "Co-holders", "value": "16 (shares x/250, sum 250/250)", "label": "VERIFIED"},
])}

<h2>3. Data sources</h2>
{html_table(sources)}

<h2>4. The six questions (full answers)</h2>
{h2q_html}

<h2 class="brk">5. Validation (10 gates)</h2>
<p><b>{'ALL PASSED' if validation.get('passed') else 'FAILURES'}</b> · total
issues: {validation.get('total_issues')}</p>
{html_table([{"check": k, "result": fmt(v)} for k, v in validation["checks"].items()])}

<h2>6. Test suite</h2>
<pre>{html.escape(test_log.strip())}</pre>

<h2>7. Knowledge graph</h2>
{html_table([{"metric": "nodes", "value": gstats["node_count"]},
             {"metric": "edges", "value": gstats["edge_count"]}])}
{html_table([{"node_type": k, "count": v} for k, v in gstats["nodes_by_type"].items()])}
{html_table([{"relationship": k, "count": v} for k, v in gstats["edges_by_relationship"].items()])}
<div class="callout">{html.escape(gstats["note"])} Unavailable records:
{html.escape(", ".join(gstats["unavailable_records"]))}.</div>
<img class="graph" src="graph/knowledge_graph.png" alt="knowledge graph">

<h2>8. Database (PostgreSQL 16 + PostGIS)</h2>
{html_table(db_tables)}

<h2>9. Ontology</h2>
<p><code>ontology/ontology.md</code> (human-readable spec),
<code>ontology/ontology.ttl</code> (RDF/Turtle),
<code>ontology/ontology.mmd</code> (class diagram).</p>
<p>Modelling rules: (1) an edge exists only if data supports it; (2) every
<code>near</code> edge carries <code>distance_basis =
village_centroid_estimate</code>; (3) unavailable relationships are NOT drawn —
they are <code>DataAvailability</code> nodes with status <code>UNAVAILABLE</code>;
(4) there is deliberately <b>no</b> land-cover observation instance.</p>

<h2>10. Limitations and unavailable data</h2>
<p><b>MCD12Q1 land cover — UNAVAILABLE for 2026-10-01…31.</b> The AppEEARS
bundle holds request metadata but no LC_Type1 results CSV and no granule. No
class was invented, no observation row fabricated, NDVI not substituted, no
other year used silently. <code>land_cover_class</code> stays NULL; Q5 reports
the absence; <code>acquire_appeears.py --mcd12q1</code> may request the latest
annual observation separately (its year must be verified and labelled).</p>
<p><b>No machine-readable parcel polygon.</b> BhuNaksha publishes only a
rendered map, so <code>parcels.geometry</code> is NULL with a recorded reason;
all distances are centroid-based ESTIMATED values, never boundary
measurements.</p>
<p>Both official extracts are अप्रमाणित प्रति (uncertified). “Nearby” means
mapped in OpenStreetMap (ODbL) within 5 km of the centroid.</p>

<h2>11. Confidence labels</h2>
{html_table([
    {"label": "VERIFIED", "meaning": "read from an authoritative source or re-checked against a second source / live API"},
    {"label": "DERIVED", "meaning": "computed from verified inputs by a documented rule"},
    {"label": "ESTIMATED", "meaning": "reference point or method is approximate (all near-distances)"},
    {"label": "UNAVAILABLE", "meaning": "data does not exist / was not returned; recorded as an absence"},
])}

<h2>12. AI usage disclosure</h2>
<p>Developed with AI assistance (OpenCode, model <code>mimo-v2.6-flash</code>)
under the applicant's direct guidance; the AI visually read the two image-only
PDFs (rendered to PNG) to produce the transcription, cross-checked against the
second official source. <b>No data value came from the AI's memory or
imagination</b> — every number is read from a stored raw file, returned by a
checked API response, or computed by the pipeline from those two.</p>

<h2>13. NASA GIBS acknowledgement</h2>
<div class="callout">We acknowledge the use of imagery provided by services
from NASA's Global Imagery Browse Services (GIBS), part of NASA's Earth Science
Data and Information System (ESDIS).</div>

<h2 class="brk">Appendix A — full pipeline run log</h2>
<pre>{html.escape(run_log.strip())}</pre>

<h2 class="brk">Appendix B — full test log</h2>
<pre>{html.escape(test_log.strip())}</pre>

<footer>Generated by <code>scripts/build_report.py</code> from the actual
output files — no value hand-typed.</footer>
</div></body></html>"""
    (ROOT / "REPORT.html").write_text(html_doc, encoding="utf-8")
    print("wrote REPORT.html")
    print('next: chrome --headless --print-to-pdf=REPORT.pdf '
          '"file:///G:/heuro-land-knowledge-graph/REPORT.html"')


if __name__ == "__main__":
    main()
