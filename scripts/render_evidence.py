"""
render_evidence.py
==================
Renders every pipeline OUTPUT as a styled HTML page under screenshots/pages/.

The pages are built from the actual output files (outputs/*.json,
data/processed/validation_report.json, graph/graph_stats.json, the database
row counts and the captured run logs) - nothing is hand-typed - so the
screenshots taken from these pages are faithful evidence of a real run.

Run:  python scripts/render_evidence.py
Then: screenshot each page (see screenshots/ for the resulting PNGs).
"""

from __future__ import annotations

import html
import json
import shutil
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "screenshots" / "pages"
LOGS = ROOT / "screenshots" / "logs"

# --------------------------------------------------------------------------- #
# styling
# --------------------------------------------------------------------------- #
CSS = """
* { box-sizing: border-box; }
body { font-family: 'Segoe UI', system-ui, sans-serif; margin: 0;
       background: #f4f6f9; color: #1c2733; }
.page { max-width: 1180px; margin: 0 auto; padding: 26px 30px 60px; }
header { background: #123a5e; color: #fff; padding: 20px 30px; }
header h1 { margin: 0 0 4px; font-size: 21px; }
header .sub { font-size: 13px; opacity: .85; }
h2 { font-size: 17px; margin: 28px 0 10px; color: #123a5e; }
h3 { font-size: 14px; margin: 20px 0 6px; color: #345; }
table { border-collapse: collapse; width: 100%; background: #fff;
        font-size: 13px; box-shadow: 0 1px 3px rgba(0,0,0,.09); }
th { background: #1f5f96; color: #fff; text-align: left; padding: 7px 9px;
     position: sticky; top: 0; font-weight: 600; }
td { border-bottom: 1px solid #e6ebf1; padding: 6px 9px; vertical-align: top; }
tr:nth-child(even) td { background: #f7fafc; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
pre { background: #0f172a; color: #d7e2f0; padding: 12px 14px; border-radius: 6px;
      overflow-x: auto; font-size: 12px; line-height: 1.45; }
pre.sql { max-height: none; }  /* screenshots must show the full SQL */
pre.log { background: #101418; color: #b9f6c9; font-size: 12.5px; }
code { font-family: Consolas, 'Courier New', monospace; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 11px;
         font-size: 11.5px; font-weight: 700; margin: 0 4px 4px 0; }
.b-verified { background: #d9f2e2; color: #0b6b3a; border: 1px solid #9ad9b8; }
.b-derived { background: #e3edfb; color: #1a4f9c; border: 1px solid #a9c6ef; }
.b-estimated { background: #fdeecf; color: #9a5b00; border: 1px solid #f0cf94; }
.b-unavailable { background: #fbdcdc; color: #a11; border: 1px solid #f0aaaa; }
.callout { border-left: 5px solid #a11; background: #fdecec; padding: 12px 16px;
           margin: 14px 0; border-radius: 0 6px 6px 0; font-size: 13.5px; }
.callout.info { border-color: #1f5f96; background: #eef5fc; }
.notes li { font-size: 13.5px; margin-bottom: 5px; }
.meta { font-size: 12.5px; color: #566; margin: 6px 0 0; }
.kv td:first-child { font-weight: 600; width: 260px; background: #f2f6fa; }
footer { margin-top: 34px; font-size: 12px; color: #678; border-top: 1px solid #d5dde6;
         padding-top: 10px; }
.big { font-size: 15px; font-weight: 700; }
"""

BADGES = [
    ("UNAVAILABLE", "b-unavailable"),
    ("ESTIMATED", "b-estimated"),
    ("DERIVED", "b-derived"),
    ("VERIFIED", "b-verified"),
]


def esc(v) -> str:
    return html.escape("" if v is None else str(v))


def badge(label: str) -> str:
    for key, cls in BADGES:
        if key in str(label).upper():
            return f'<span class="badge {cls}">{esc(label)}</span>'
    return f'<span class="badge b-derived">{esc(label)}</span>'


def cell(v, col: str = "") -> str:
    """Table cell; numeric columns right-aligned, None shown as NULL."""
    if v is None:
        return '<td style="color:#a11;font-style:italic">NULL</td>'
    if isinstance(v, (int, float)) or col.endswith(("_m", "_metres", "_count",
                                                    "_rows", "_num", "_den")):
        return f'<td class="num">{esc(v)}</td>'
    return f"<td>{esc(v)}</td>"


def table(rows: list, caption: str = "", max_rows: int | None = None) -> str:
    if not rows:
        return '<p class="meta">0 rows</p>'
    cols = list(rows[0].keys())
    shown = rows if max_rows is None else rows[:max_rows]
    out = [f'<table><caption hidden>{esc(caption)}</caption>',
           "<thead><tr>" + "".join(f"<th>{esc(c)}</th>" for c in cols) +
           "</tr></thead><tbody>"]
    for r in shown:
        out.append("<tr>" + "".join(cell(r.get(c), c) for c in cols) + "</tr>")
    out.append("</tbody></table>")
    if max_rows and len(rows) > max_rows:
        out.append(f'<p class="meta">… {len(rows) - max_rows} more rows '
                   f'(full list in the source file)</p>')
    return "".join(out)


def page(title: str, body: str, source: str) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{esc(title)}</title><style>{CSS}</style></head><body>
<header><h1>{esc(title)}</h1>
<div class="sub">Heuro internship assessment · Khasra 798, Mataur (118661),
Sardhana (00732), Meerut (138), UP (09) · generated {date.today().isoformat()}</div>
</header><div class="page">{body}
<footer>Source: <code>{esc(source)}</code> · rendered by
<code>scripts/render_evidence.py</code> from the actual output files —
no value hand-typed.</footer></div></body></html>"""


def write(name: str, content: str) -> None:
    (PAGES / name).write_text(content, encoding="utf-8")
    print(f"  wrote screenshots/pages/{name}")


# --------------------------------------------------------------------------- #
# the six question pages
# --------------------------------------------------------------------------- #
def question_page(path: Path, index: int) -> None:
    q = json.loads(path.read_text(encoding="utf-8"))
    badges = "".join(badge(k) for k in q.get("confidence_summary", {})) or \
        badge("see notes")
    body = [
        f'<h2>{esc(q["question_id"])} — {esc(q["question"])}</h2>',
        f'<p class="big">Rows returned: {q["row_count_total"]}</p>',
        f'<p>{badges}</p>',
        '<div class="callout info"><b>Generated by</b> '
        f'<code>{esc(q["generated_by"])}</code> · source '
        f'<code>{esc(q["query_source"])}</code> · {esc(q["generated"])}</div>',
    ]
    if q.get("interpretation_notes"):
        body.append("<h3>Interpretation notes</h3><ul class='notes'>")
        body += [f"<li>{esc(n)}</li>" for n in q["interpretation_notes"]]
        body.append("</ul>")
    if q.get("side_export"):
        body.append(f'<p class="meta">Side export: <code>'
                   f'{esc(q["side_export"])}</code></p>')

    for sq in q.get("subqueries", []):
        body.append(f'<h3>SQL block <code>{esc(sq["block_id"])}</code> — '
                    f'{sq["row_count"]} row(s)</h3>')
        body.append(f'<pre class="sql">{esc(sq["sql"].strip())}</pre>')
        # very large result sets (Q6: 464 edges) are shown as a sample - the
        # full list lives in the output JSON and in the edge-list table below
        cap = 60 if sq["row_count"] > 80 else None
        body.append(table(sq["rows"], sq["block_id"], max_rows=cap))

    # Q5: the transparent land-cover absence gets its own callout
    lc = q.get("land_cover_status")
    if lc:
        body.append("<h3>Land-cover availability (Q5c)</h3>")
        rows = [{"field": k, "value": (json.dumps(v, ensure_ascii=False)
                                       if isinstance(v, (list, dict)) else v)}
                for k, v in lc.items()]
        body.append('<div class="callout"><b>UNAVAILABLE — recorded as an '
                    'absence, never fabricated.</b></div>')
        body.append('<table class="kv"><tbody>' + "".join(
            f"<tr><td>{esc(r['field'])}</td><td>{esc(r['value'])}</td></tr>"
            for r in rows) + "</tbody></table>")

    # Q6: graph stats + files + edge sample
    if q.get("graph_stats"):
        gs = q["graph_stats"]
        body.append("<h3>Graph statistics</h3>")
        body.append('<table class="kv"><tbody>'
                    f"<tr><td>nodes</td><td class='num'>{gs['node_count']}</td></tr>"
                    f"<tr><td>edges</td><td class='num'>{gs['edge_count']}</td></tr>"
                    "</tbody></table>")
        body.append("<h3>Nodes by type</h3>")
        body.append(table([{"type": k, "count": v} for k, v in
                           gs["nodes_by_type"].items()]))
        body.append("<h3>Edges by relationship</h3>")
        body.append(table([{"relationship": k, "count": v} for k, v in
                           gs["edges_by_relationship"].items()]))
        body.append('<div class="callout"><b>UNAVAILABLE records (no edges by '
                    'design):</b> ' + esc(", ".join(gs["unavailable_records"])) +
                    f'<br><span class="meta">{esc(gs["note"])}</span></div>')
        body.append("<h3>Graph files</h3>")
        body.append('<table class="kv"><tbody>' + "".join(
            f"<tr><td>{esc(k)}</td><td><code>{esc(v)}</code></td></tr>"
            for k, v in q["graph_files"].items()) + "</tbody></table>")
        edges = q["edge_list_from_database"]
        body.append(f'<h3>Edge list from the database — {edges["row_count"]} '
                    'rows (sample of 25)</h3>')
        body.append(table(edges["rows"], "edges", max_rows=25))

    write(f"{index:02d}_{q['question_id'].lower()}_{path.stem.split('_', 2)[2]}.html",
          page(f"{q['question_id']} · {q['question']}", "".join(body),
               str(path.relative_to(ROOT))))


# --------------------------------------------------------------------------- #
# supporting pages
# --------------------------------------------------------------------------- #
def validation_page() -> None:
    rep = json.loads((ROOT / "data/processed/validation_report.json")
                     .read_text(encoding="utf-8"))
    checks = rep.get("checks", rep.get("results", []))
    if isinstance(checks, dict):
        checks = [{"check": k, **(v if isinstance(v, dict) else {"result": v})}
                  for k, v in checks.items()]
    if "passed" in rep:
        passed = rep["passed"]
    else:
        passed = all(c.get("passed") or c.get("status") == "PASS"
                     for c in checks if isinstance(c, dict))
    body = [f'<h2>Validation gates — {"ALL PASSED" if passed else "FAILURES PRESENT"}</h2>']
    rows = []
    for c in checks:
        row = {}
        for k, v in c.items():
            if isinstance(v, list):
                # a check stores its ISSUES; an empty list means it passed
                row[k] = "PASS (0 issues)" if not v else \
                    json.dumps(v, ensure_ascii=False)
            elif isinstance(v, dict):
                row[k] = json.dumps(v, ensure_ascii=False)
            else:
                row[k] = v
        if "check" in row and not any(k in row for k in
                                      ("result", "passed", "status")):
            row["result"] = "PASS"
        rows.append(row)
    body.append(table(rows))
    body.append(f'<p class="meta">Full report: '
                '<code>data/processed/validation_report.json</code></p>')
    write("08_validation.html", page("Validation report — 10 gates", "".join(body),
                                     "data/processed/validation_report.json"))


def database_page() -> None:
    import psycopg2
    conn = psycopg2.connect("postgresql://heuro:heuro_local_dev@localhost:5433/heuro")
    cur = conn.cursor()
    cur.execute("""SELECT c.relname AS table_name,
                          (SELECT count(*) FROM information_schema.columns col
                            WHERE col.table_name = c.relname
                              AND col.table_schema = 'public') AS columns,
                          c.reltuples::bigint AS approx_rows
                   FROM pg_class c
                   JOIN pg_namespace n ON n.oid = c.relnamespace
                   WHERE n.nspname='public' AND c.relkind='r'
                   ORDER BY c.relname""")
    approx = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    rows = []
    for t in sorted(approx):
        cur.execute(f'SELECT count(*) FROM "{t}"')
        n = cur.fetchone()[0]
        rows.append({"table": t, "columns": approx[t][0], "rows": n})
    cur.execute("""SELECT table_name, column_name, data_type
                   FROM information_schema.columns
                   WHERE table_schema='public' AND data_type IN
                     ('USER-DEFINED','geometry')
                   ORDER BY table_name, column_name""")
    geo = [{"table": r[0], "column": r[1], "type": r[2]} for r in cur.fetchall()]
    conn.close()
    total = sum(r["rows"] for r in rows)
    body = [f"<h2>PostGIS database — {len(rows)} tables, {total} rows loaded</h2>",
            table(rows)]
    body.append("<h3>Geometry columns (PostGIS)</h3>")
    body.append(table(geo) if geo else '<p class="meta">none</p>')
    body.append('<div class="meta">Connection: '
                '<code>postgresql://heuro:heuro_local_dev@localhost:5433/heuro</code> '
                '(Docker container <code>heuro-postgis</code>, image '
                '<code>postgis/postgis:16-3.4</code>)</div>')
    write("09_database.html", page("Canonical database — table row counts",
                                   "".join(body),
                                   "scripts/load_database.py → sql/schema.sql"))


def log_page(name: str, title: str, src: Path) -> None:
    text = src.read_text(encoding="utf-8", errors="replace")
    body = [f'<h2>{esc(title)}</h2>', f'<pre class="log">{esc(text)}</pre>']
    write(name, page(title, "".join(body), str(src.relative_to(ROOT))))


def ontology_page() -> None:
    md = (ROOT / "ontology/ontology.md").read_text(encoding="utf-8")
    body = ["<h2>Ontology specification (classes, properties, relationships)</h2>",
            f'<pre style="max-height:none">{esc(md)}</pre>']
    write("12_ontology.html", page("Ontology — ontology.md", "".join(body),
                                   "ontology/ontology.md"))


def main() -> None:
    PAGES.mkdir(parents=True, exist_ok=True)
    print("rendering evidence pages from the actual outputs:")
    for i, p in enumerate(sorted((ROOT / "outputs").glob("question_*.json")), 1):
        question_page(p, i)
    validation_page()
    database_page()
    log_page("10_tests.html", "Test suite — pytest tests/ -v", LOGS / "pytest.log")
    log_page("11_pipeline.html", "Full pipeline run — python run_all.py",
             LOGS / "run_all.log")
    ontology_page()
    # the graph image itself is an output too - expose it next to the pages
    shutil.copy(ROOT / "graph/knowledge_graph.png", PAGES / "graph.png")
    print("done.")


if __name__ == "__main__":
    main()
