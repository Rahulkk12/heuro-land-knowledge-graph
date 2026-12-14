"""
build_graph.py
==============
Stage 5 - builds the knowledge graph INSTANCE data from the canonical
PostgreSQL/PostGIS database (the ontology classes are in ontology/*).

Nodes (with type + confidence attributes):
  admin units (state/district/tehsil/village), parcel, khasra, 16 owners,
  nearby infrastructure (within 5 km of the village centroid),
  31 climate observations, 3 satellite observations, 1 GIBS image,
  1 location point, and the two DataAvailability records (land cover +
  parcel polygon) that represent TRANSPARENT ABSENCES.

Edges (only where data supports them):
  located_in, has_khasra, owned_by, near (distance = ESTIMATED centroid-based),
  has_climate_observation, has_satellite_observation, observed_in,
  refers_to_location.

Rules enforced:
  * No edge is invented. Unavailable relationships are NOT drawn; the
    missing land-cover observation and parcel polygon appear only as
    DataAvailability nodes with status UNAVAILABLE (no observation edge).
  * Every 'near' edge carries distance_metres + distance_basis so an
    estimate can never be mistaken for a boundary measurement.

Outputs:
  graph/knowledge_graph.json     nodes + edges (full attributes)
  graph/knowledge_graph.graphml  same graph for Gephi/yEd
  graph/knowledge_graph.png      human-readable layout (matplotlib)
  graph/graph_stats.json         node/edge counts by type

Run:  python scripts/build_graph.py        (requires the loaded database)
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import networkx as nx
import psycopg2
import psycopg2.extras

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "graph"
DB_URL = "postgresql://heuro:heuro_local_dev@localhost:5433/heuro"

NEAR_DISTANCE_M = 5000  # same cut-off as Q4


def fetch(cur, sql: str, params=None) -> list[dict]:
    cur.execute(sql, params or ())
    return [dict(r) for r in cur.fetchall()]


def build() -> nx.DiGraph:
    G = nx.DiGraph()

    def add_node(node_id: str, ntype: str, label: str, **attrs) -> None:
        G.add_node(node_id, type=ntype, label=label, **attrs)

    conn = psycopg2.connect(DB_URL, cursor_factory=psycopg2.extras.RealDictCursor)
    cur = conn.cursor()

    # --- administrative hierarchy -----------------------------------------
    for r in fetch(cur, """
        SELECT s.state_id id, s.state_name nm, s.state_code code FROM states s
        UNION ALL
        SELECT d.district_id, d.district_name, d.district_code FROM districts d
        UNION ALL
        SELECT t.tehsil_id, t.tehsil_name, t.tehsil_code FROM tehsils t
        UNION ALL
        SELECT v.village_id, v.village_name, v.village_code FROM villages v
    """):
        add_node(r["id"], "admin", f'{r["nm"]} ({r["code"]})', code=r["code"],
                 name=r["nm"], confidence="VERIFIED")

    for child, parent in [
        ("DT_138", "ST_09"), ("TH_00732", "DT_138"), ("VL_118661", "TH_00732"),
    ]:
        G.add_edge(child, parent, relationship="located_in", confidence="VERIFIED")

    # --- parcel + khasra ---------------------------------------------------
    p = fetch(cur, """
        SELECT parcel_id, khasra_no, khata_no, gata_unique_code, area_value,
               area_unit, area_m2, geometry_status, confidence_status
        FROM parcels WHERE khasra_no = '798'
    """)[0]
    add_node(p["parcel_id"], "parcel",
             f'Parcel Khasra {p["khasra_no"]} (khata {p["khata_no"]})',
             khasra_no=p["khasra_no"], khata_no=p["khata_no"],
             gata_unique_code=p["gata_unique_code"],
             area_value=float(p["area_value"]), area_unit=p["area_unit"],
             area_m2=float(p["area_m2"]), geometry_status=p["geometry_status"],
             confidence=p["confidence_status"])
    G.add_edge(p["parcel_id"], "VL_118661", relationship="located_in",
               confidence="VERIFIED")

    khasra_id = f'K_{p["khasra_no"]}'
    add_node(khasra_id, "khasra", f'Khasra {p["khasra_no"]}',
             khasra_no=p["khasra_no"], confidence="VERIFIED")
    G.add_edge(p["parcel_id"], khasra_id, relationship="has_khasra",
               confidence="VERIFIED")

    # --- owners ------------------------------------------------------------
    for r in fetch(cur, """
        SELECT o.owner_id, o.owner_name_original, o.is_minor, o.age_years,
               o.guardian_or_relation_original, po.share_original,
               po.share_area_ha, po.confidence_status
        FROM parcel_owners po JOIN owners o ON o.owner_id = po.owner_id
        WHERE po.parcel_id = %s
        ORDER BY po.share_numerator DESC
    """, (p["parcel_id"],)):
        name = r["owner_name_original"]
        add_node(r["owner_id"], "owner", name,
                 name=name, is_minor=bool(r["is_minor"]),
                 age_years=r["age_years"],
                 guardian=r["guardian_or_relation_original"],
                 share=r["share_original"], share_area_ha=float(r["share_area_ha"]),
                 confidence=r["confidence_status"])
        G.add_edge(p["parcel_id"], r["owner_id"], relationship="owned_by",
                   share=r["share_original"],
                   share_area_ha=float(r["share_area_ha"]),
                   confidence=r["confidence_status"])

    # --- location ----------------------------------------------------------
    loc = fetch(cur, """
        SELECT location_id, name, location_type, confidence_status,
               ST_X(geom) lon, ST_Y(geom) lat FROM locations
    """)[0]
    add_node(loc["location_id"], "location", loc["name"],
             name=loc["name"], location_type=loc["location_type"],
             lat=float(loc["lat"]), lon=float(loc["lon"]),
             confidence=loc["confidence_status"])

    # --- nearby infrastructure (same rule as Q4) --------------------------
    for r in fetch(cur, """
        SELECT i.asset_id, i.asset_type, i.name, i.ref, i.osm_id,
               round(ST_Distance(v.centroid::geography,
                                 i.geometry::geography)::numeric, 1) AS dist_m,
               i.confidence_status
        FROM infrastructure i, villages v
        WHERE v.village_id = 'VL_118661'
          AND ST_Distance(v.centroid::geography, i.geometry::geography) <= %s
        ORDER BY dist_m
    """, (NEAR_DISTANCE_M,)):
        label = r["name"] or r["ref"] or r["osm_id"]
        add_node(r["asset_id"], r["asset_type"], label,
                 name=r["name"] or "", ref=r["ref"] or "", osm_id=r["osm_id"],
                 asset_type=r["asset_type"], confidence=r["confidence_status"])
        G.add_edge(p["parcel_id"], r["asset_id"], relationship="near",
                   distance_metres=float(r["dist_m"]),
                   distance_basis="village_centroid_estimate",
                   confidence="ESTIMATED")

    # --- climate observations ---------------------------------------------
    for r in fetch(cur, """
        SELECT observation_id, observation_date, temp_c, precip_mm,
               solar_mj_m2_day, confidence_status
        FROM climate_observations ORDER BY observation_date
    """):
        day = r["observation_date"].isoformat()
        add_node(r["observation_id"], "climate_observation", f"Climate {day}",
                 observation_date=day,
                 temp_c=float(r["temp_c"]) if r["temp_c"] is not None else None,
                 precip_mm=float(r["precip_mm"]) if r["precip_mm"] is not None else None,
                 solar_mj_m2_day=float(r["solar_mj_m2_day"]) if r["solar_mj_m2_day"] is not None else None,
                 confidence=r["confidence_status"])
        G.add_edge(p["parcel_id"], r["observation_id"],
                   relationship="has_climate_observation",
                   confidence=r["confidence_status"])
        G.add_edge(r["observation_id"], loc["location_id"],
                   relationship="refers_to_location", confidence="VERIFIED")

    # --- satellite observations (NDVI + elevation only) --------------------
    for r in fetch(cur, """
        SELECT observation_id, product_id, layer_name, observation_date,
               observation_period, ndvi, elevation_m, quality_description,
               confidence_status
        FROM satellite_observations ORDER BY product_id, observation_date
    """):
        day = r["observation_date"].isoformat() if r["observation_date"] else r["observation_period"]
        label = f'{r["product_id"]} {r["layer_name"]} {day}'
        add_node(r["observation_id"], "satellite_observation", label,
                 product_id=r["product_id"], layer_name=r["layer_name"],
                 observation_date=r["observation_date"].isoformat() if r["observation_date"] else None,
                 observation_period=r["observation_period"],
                 ndvi=float(r["ndvi"]) if r["ndvi"] is not None else None,
                 elevation_m=float(r["elevation_m"]) if r["elevation_m"] is not None else None,
                 land_cover_class=None,   # stays None: never fabricated
                 quality_description=r["quality_description"],
                 confidence=r["confidence_status"])
        G.add_edge(p["parcel_id"], r["observation_id"],
                   relationship="has_satellite_observation",
                   confidence=r["confidence_status"])
        G.add_edge(r["observation_id"], loc["location_id"],
                   relationship="refers_to_location", confidence="VERIFIED")

    # --- GIBS imagery ------------------------------------------------------
    for r in fetch(cur, """
        SELECT image_id, layer_identifier, observation_date, access_date,
               confidence_status FROM satellite_images
    """):
        day = r["observation_date"].isoformat()
        add_node(r["image_id"], "satellite_image",
                 f'GIBS {r["layer_identifier"]} {day}',
                 layer=r["layer_identifier"], observation_date=day,
                 access_date=r["access_date"].isoformat(),
                 confidence=r["confidence_status"])
        G.add_edge(p["parcel_id"], r["image_id"], relationship="observed_in",
                   note="imagery reference, not a measurement",
                   confidence=r["confidence_status"])

    # --- transparent ABSENCES (nodes only, NO observation edges) -----------
    for r in fetch(cur, """
        SELECT availability_id, dataset, product_id, layer, status, reason,
               confidence_status FROM data_availability ORDER BY availability_id
    """):
        label = f'{r["dataset"]} {r["product_id"] or ""} {r["status"]}'.strip()
        add_node(r["availability_id"], "data_availability", label,
                 dataset=r["dataset"], product_id=r["product_id"],
                 layer=r["layer"], status=r["status"], reason=r["reason"],
                 confidence=r["confidence_status"])
        # NO edge from the parcel: the relationship was requested but does
        # not exist. The node itself carries the reason.

    conn.close()
    return G


# --------------------------------------------------------------------------- #
def write_outputs(G: nx.DiGraph) -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    payload = {
        "generated": date.today().isoformat(),
        "ontology": "ontology/ontology.md (classes) - this file holds instances",
        "reference_point": {
            "location_id": "LOC_MATAUR_CENTROID",
            "note": "approximate village centroid 29.137756, 77.716220; "
                    "NO parcel polygon exists, so 'near' distances are ESTIMATED",
        },
        "nodes": [
            {"id": n, **{k: v for k, v in d.items()}} for n, d in G.nodes(data=True)
        ],
        "edges": [
            {"from": u, "to": v, **d} for u, v, d in G.edges(data=True)
        ],
    }
    (OUT / "knowledge_graph.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    # GraphML has no null type: drop None attributes in the GraphML copy only
    # (the JSON export keeps them as real nulls).
    Gml = nx.DiGraph()
    for n, d in G.nodes(data=True):
        Gml.add_node(n, **{k: v for k, v in d.items() if v is not None})
    for u, v, d in G.edges(data=True):
        Gml.add_edge(u, v, **{k: val for k, val in d.items() if val is not None})
    nx.write_graphml(Gml, OUT / "knowledge_graph.graphml")

    # stats
    node_types: dict[str, int] = {}
    for _, d in G.nodes(data=True):
        node_types[d["type"]] = node_types.get(d["type"], 0) + 1
    edge_types: dict[str, int] = {}
    for _, _, d in G.edges(data=True):
        edge_types[d["relationship"]] = edge_types.get(d["relationship"], 0) + 1
    stats = {
        "generated": date.today().isoformat(),
        "node_count": G.number_of_nodes(),
        "edge_count": G.number_of_edges(),
        "nodes_by_type": dict(sorted(node_types.items())),
        "edges_by_relationship": dict(sorted(edge_types.items())),
        "unavailable_records": [
            n for n, d in G.nodes(data=True)
            if d["type"] == "data_availability" and d.get("status") == "UNAVAILABLE"
        ],
        "note": "DataAvailability nodes have NO observation edge by design.",
    }
    (OUT / "graph_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")

    # PNG (matplotlib; layout kept simple + readable)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    # Devanagari owner names need a font that has the glyphs (Windows ships
    # Nirmala UI / Mangal); fall back to DejaVu if none is found.
    # NOTE: nx.draw_networkx_labels(font_family=...) OVERRIDES rcParams, so the
    # resolved family must be passed explicitly to the label draw call below.
    label_font_family: str | list[str] = "sans-serif"
    for cand in ("Nirmala.ttc", "mangal.ttf", "kalinga.ttf"):
        cand_path = Path("C:/Windows/Fonts") / cand
        if not cand_path.exists():
            continue
        try:
            font_manager.fontManager.addfont(str(cand_path))
            fam = font_manager.FontProperties(fname=str(cand_path)).get_name()
        except (OSError, RuntimeError, ValueError):   # e.g. unsupported .ttc
            continue
        plt.rcParams["font.family"] = [fam, "DejaVu Sans"]
        label_font_family = [fam, "DejaVu Sans"]
        break

    colors = {
        "admin": "#c8e6c9", "parcel": "#fff9c4", "khasra": "#fff9c4",
        "owner": "#ffe0b2", "road": "#e1f5fe", "railway": "#e1f5fe",
        "railway_station": "#b3e5fc", "water": "#b2ebf2",
        "climate_observation": "#f3e5f5", "satellite_observation": "#e8eaf6",
        "satellite_image": "#dcedc8", "location": "#f8bbd0",
        "data_availability": "#ffcdd2",
    }
    # Collapse long chains: show admin+parcel+owners+location fully, but only
    # the nearest few of each observation/infrastructure class for legibility.
    keep: set[str] = set()
    for n, d in G.nodes(data=True):
        if d["type"] in ("admin", "parcel", "khasra", "owner", "location",
                         "data_availability", "satellite_image"):
            keep.add(n)
    per_type: dict[str, int] = {"road": 8, "railway": 5, "railway_station": 4,
                                "water": 6, "climate_observation": 6,
                                "satellite_observation": 3}
    counts: dict[str, int] = {}
    # prefer the NEAREST features when subsampling (distance lives on edges)
    dist_of: dict[str, float] = {}
    for u, v, d in G.edges(data=True):
        if d.get("relationship") == "near":
            dist_of[v] = float(d["distance_metres"])
    for n, d in sorted(G.nodes(data=True),
                       key=lambda x: dist_of.get(x[0], float("inf"))):
        t = d["type"]
        if t in per_type:
            counts[t] = counts.get(t, 0) + 1
            if counts[t] <= per_type[t]:
                keep.add(n)

    H = G.subgraph(keep).copy()
    fig, ax = plt.subplots(figsize=(22, 15))
    pos = nx.spring_layout(H, k=1.6, seed=42, iterations=300)
    nx.draw_networkx_edges(H, pos, ax=ax,
                           arrows=True, arrowsize=10, width=0.6,
                           alpha=0.35, edge_color="#616161")
    for ntype in sorted({d["type"] for _, d in H.nodes(data=True)}):
        ids = [n for n, d in H.nodes(data=True) if d["type"] == ntype]
        nx.draw_networkx_nodes(H, pos, nodelist=ids, ax=ax,
                               node_color=colors.get(ntype, "#eeeeee"),
                               node_size=900 if ntype in ("parcel", "admin") else 550,
                               edgecolors="#424242", linewidths=0.8)
    labels = {n: (d["label"][:22] + "…" if len(d["label"]) > 23 else d["label"])
              for n, d in H.nodes(data=True)}
    nx.draw_networkx_labels(H, pos, labels, ax=ax, font_size=6,
                            font_family=label_font_family)
    ax.set_title("Heuro land knowledge graph — Khasra 798, Mataur (118661)\n"
                 "near-distances are centroid-based ESTIMATES; red nodes = "
                 "transparently UNAVAILABLE data", fontsize=13)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(OUT / "knowledge_graph.png", dpi=140)
    plt.close(fig)

    print(f"wrote {OUT / 'knowledge_graph.json'} "
          f"({stats['node_count']} nodes, {stats['edge_count']} edges)")
    print(f"wrote {OUT / 'knowledge_graph.graphml'}")
    print(f"wrote {OUT / 'knowledge_graph.png'} (subset shown for legibility)")
    print(f"wrote {OUT / 'graph_stats.json'}")


def main() -> int:
    G = build()
    write_outputs(G)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
