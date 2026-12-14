# Ontology Specification — Heuro Land Knowledge Graph

Version 1.0 · 2026-12-15 · Status: **applied to actual data** (this is the *schema*;
`graph/knowledge_graph.json` holds the *instances* — the two are kept separate on purpose)

---

## 1. Purpose

This ontology defines the vocabulary used to describe Khasra **798** of **Mataur
village** and its surrounding data. It is deliberately small and understandable:
every class and property exists because at least one real record in this project
needs it. No class was added "for show".

## 2. Prefixes

| Prefix | Namespace |
|---|---|
| `hk` | `https://example.org/heuro-land-kg/` |
| `geo` | `http://www.opengis.net/ont/geosparql#` |
| `prov` | `http://www.w3.org/ns/prov#` |
| `xsd` | `http://www.w3.org/2001/XMLSchema#` |

## 3. Classes (entity types)

| Class | Meaning | Instance count in this project |
|---|---|---|
| `hk:State` | First-level administrative unit | 1 (Uttar Pradesh) |
| `hk:District` | District | 1 (Meerut) |
| `hk:Tehsil` | Tehsil / block revenue unit | 1 (Sardhana) |
| `hk:Village` | Revenue village | 1 (Mataur) |
| `hk:Parcel` | A cadastral holding (gata) | 1 (Khasra 798) |
| `hk:Khasra` | The khasra identifier of a parcel | 1 (798 — modelled as an identifier-bearing node so the required `has_khasra` edge exists) |
| `hk:Owner` | Recorded co-holder (khatedar) | 16 |
| `hk:Road` | Mapped highway | 310 |
| `hk:Railway` | Mapped railway line | 61 |
| `hk:RailwayStation` | Mapped station/halt | 4 |
| `hk:WaterBody` | Mapped water feature (river/canal/stream/drain/pond) | 29 |
| `hk:ClimateObservation` | One NASA POWER day (3 parameters) | 31 |
| `hk:SatelliteObservation` | One AppEEARS value (NDVI or elevation) | 3 |
| `hk:SatelliteImage` | One GIBS imagery download | 1 |
| `hk:ProvenanceRecord` | Where a value came from + how it was transformed | 21+ (rows in `provenance`) |
| `hk:Location` | Reference point for point observations | 1 (village centroid) |

> **Deliberately absent:** there is **no `LandCoverObservation` instance** — the
> MCD12Q1 request returned no observation. The absence is modelled as a
> `hk:DataAvailability` record with `hk:status "UNAVAILABLE"` (see §5), never as
> a fake observation.

## 4. Properties (selected)

| Property | Domain → Range | Example |
|---|---|---|
| `hk:code` | any admin class → string | `"118661"` (always literal text) |
| `hk:name` | any → string | `"Mataur"` |
| `hk:nameOriginal` | any → string | `"मटौर"` |
| `hk:areaValue` / `hk:areaUnit` | Parcel → decimal / string | `0.025` / `"hectare"` |
| `hk:khasraNo` | Khasra → string | `"798"` |
| `hk:khataNo` | Parcel → string | `"00155"` |
| `hk:share` | ParcelOwner edge → string | `"4/250"` |
| `hk:shareAreaHa` | ParcelOwner edge → decimal | `0.0004` |
| `hk:distanceMetres` | *near* edge → decimal | `1234.5` |
| `hk:distanceBasis` | *near* edge → string | `"village_centroid_estimate"` |
| `hk:value` | observation → decimal | `0.643` (NDVI) |
| `hk:unit` | observation → string | `"C"`, `"mm/day"`, `"MJ/m^2/day"` |
| `hk:observationDate` | observation → date | `2026-10-16` |
| `hk:confidence` | any node/edge → enum | `VERIFIED` \| `DERIVED` \| `ESTIMATED` \| `UNAVAILABLE` |
| `hk:sourceId` | any node/edge → string | `"SRC_BHULEKH_798"` |

## 5. Relationships

| Relationship | Domain → Range | Evidence in this project |
|---|---|---|
| `hk:located_in` | Parcel → Village | VERIFIED (Khatauni header: gram मटौर, code 118661) |
| `hk:located_in` | Village → Tehsil | VERIFIED (Sardhana 00732) |
| `hk:located_in` | Tehsil → District | VERIFIED (Meerut 138) |
| `hk:located_in` | District → State | VERIFIED (Uttar Pradesh 09) |
| `hk:has_khasra` | Parcel → Khasra | VERIFIED (khasra 798, gata code 11866107980000012) |
| `hk:owned_by` | Parcel → Owner | VERIFIED ×16 (Khatauni co-holder list, shares sum 250/250) |
| `hk:near` | Parcel → Road / RailwayStation / WaterBody | **ESTIMATED** — geodesic distance from the *approximate village centroid*, because no parcel polygon exists (`distance_basis` on every edge says so) |
| `hk:has_climate_observation` | Parcel → ClimateObservation | DERIVED — same reference point (centroid), NASA POWER grid cell |
| `hk:has_satellite_observation` | Parcel → SatelliteObservation | DERIVED — AppEEARS point sampled at the centroid |
| `hk:observed_in` | Parcel → SatelliteImage | VERIFIED — GIBS image covers the centroid (imagery, not measurement) |
| `hk:has_provenance` | any node → ProvenanceRecord | VERIFIED |
| `hk:refers_to_location` | observation → Location | VERIFIED |

**Rules enforced when building the graph**

1. An edge is only created if the underlying data supports it (rule 9 of the
   brief). `near` edges carry an explicit `distance_basis` so an estimate can
   never be mistaken for a boundary measurement.
2. Unavailable relationships are **not** drawn. The missing land-cover
   observation and the missing parcel polygon appear only as
   `hk:DataAvailability` nodes with `hk:status "UNAVAILABLE"` and no
   observation edge from the parcel.
3. Every node has a stable id (`P_118661_798`, `O_118661_01`, `CLM_20261001`, …),
   an entity type, and `hk:sourceId` where a source exists.

## 6. Ontology vs. instance data

```
ontology/ontology.md   ← this file: CLASS definitions (what may exist)
ontology/ontology.mmd  ← diagram of the classes and relations
ontology/ontology.ttl  ← the same classes as RDF/Turtle (machine-readable)
graph/knowledge_graph.*← the INSTANCES (what actually exists, from the DB)
```

The two are never mixed: deleting `graph/*` and re-running
`scripts/build_graph.py` regenerates instances without touching the ontology.

## 7. SPARQL-style competency questions (answered by the instance graph)

1. Which owners are recorded for parcel `P_118661_798`, and with what shares?
2. Which village/tehsil/district/state is the parcel located in (by joins)?
3. Which roads, stations and water bodies lie within 5 km of the reference
   point, and at what *estimated* distance?
4. What climate and satellite observations refer to the same location?
5. Which requested datasets are explicitly UNAVAILABLE, and why?
