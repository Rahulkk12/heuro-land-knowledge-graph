-- ============================================================================
-- queries.sql - the six mandatory assessment questions as SQL
-- Every answer in outputs/question_*.json is produced from these queries
-- (executed by scripts/answer_questions.py against the PostGIS database).
--
-- IMPORTANT interpretation notes baked into the queries:
--   * The parcel has NO published polygon (parcels.geometry IS NULL), so all
--     distances are measured from the APPROXIMATE VILLAGE CENTROID and are
--     labelled as centroid-based ESTIMATES (see the distance_basis column).
--   * Satellite land cover is absent by design: it comes from data_availability,
--     never from a fabricated observation row.
-- ============================================================================

-- ---------------------------------------------------------------------------
-- Q1: Who owns the selected parcel?
-- ---------------------------------------------------------------------------
SELECT p.parcel_id,
       p.khasra_no,
       p.khata_no,
       o.owner_id,
       o.owner_name_original,
       o.owner_name_normalized,
       o.title,
       o.is_minor,
       o.guardian_or_relation_original,
       po.share_original,
       po.share_numerator,
       po.share_denominator,
       po.share_area_ha,
       po.ownership_source,
       po.confidence_status
FROM parcels p
JOIN parcel_owners po ON po.parcel_id = p.parcel_id
JOIN owners o         ON o.owner_id = po.owner_id
WHERE p.khasra_no = '798'
  AND p.village_id = 'VL_118661'
ORDER BY po.share_numerator DESC, o.owner_id;

-- ---------------------------------------------------------------------------
-- Q2: What is the parcel's recorded area and normalized unit?
-- (village area is deliberately NOT used; shown only as a labelled contrast)
-- ---------------------------------------------------------------------------
SELECT p.parcel_id,
       p.khasra_no,
       p.original_area_value,
       p.original_area_unit,
       p.area_value  AS area_hectares,
       p.area_m2,
       p.area_unit   AS canonical_unit,
       v.recorded_area_hectares AS village_area_hectares_labelled_not_parcel,
       p.confidence_status
FROM parcels p
JOIN villages v ON v.village_id = p.village_id
WHERE p.khasra_no = '798'
  AND p.village_id = 'VL_118661';

-- ---------------------------------------------------------------------------
-- Q3: Which village, tehsil and district does it belong to?
-- ---------------------------------------------------------------------------
SELECT p.parcel_id,
       p.khasra_no,
       v.village_code,  v.village_name,  v.village_name_original,
       t.tehsil_code,   t.tehsil_name,
       d.district_code, d.district_name,
       s.state_code,    s.state_name
FROM parcels p
JOIN villages v ON v.village_id = p.village_id
JOIN tehsils t  ON t.tehsil_id  = v.tehsil_id
JOIN districts d ON d.district_id = t.district_id
JOIN states s   ON s.state_id   = d.state_id
WHERE p.khasra_no = '798'
  AND p.village_id = 'VL_118661';

-- ---------------------------------------------------------------------------
-- Q4: What infrastructure is nearby, and at what approximate distance?
-- Distances = geodesic metres from the APPROXIMATE VILLAGE CENTROID
-- (parcels.geometry is NULL: no machine-readable polygon exists).
-- ---------------------------------------------------------------------------
WITH centroid AS (
    SELECT centroid AS geom FROM villages WHERE village_id = 'VL_118661'
)
SELECT i.asset_id,
       i.asset_type,
       COALESCE(NULLIF(i.name, ''), NULLIF(i.ref, ''), i.osm_id) AS label,
       i.ref,
       i.osm_id,
       round(ST_Distance(c.geom::geography, i.geometry::geography)::numeric, 1)
           AS distance_metres,
       'village_centroid_estimate' AS distance_basis,
       'ESTIMATED - measured from approximate village centroid, NOT from parcel '
           || 'boundary; distance is to the NEAREST POINT of the feature'
           AS distance_note
FROM infrastructure i, centroid c
WHERE ST_Distance(c.geom::geography, i.geometry::geography) <= 5000
  AND (i.name <> '' OR i.ref <> '' OR i.asset_type IN ('railway_station', 'water'))
ORDER BY i.asset_type, distance_metres;

-- Q4b: single nearest feature of each class (compact summary)
WITH centroid AS (
    SELECT centroid AS geom FROM villages WHERE village_id = 'VL_118661'
),
ranked AS (
    SELECT i.asset_type,
           COALESCE(NULLIF(i.name, ''), NULLIF(i.ref, ''), i.osm_id) AS label,
           round(ST_Distance(c.geom::geography, i.geometry::geography)::numeric, 1)
               AS distance_metres,
           row_number() OVER (PARTITION BY i.asset_type
                              ORDER BY ST_Distance(c.geom::geography, i.geometry::geography))
               AS rn
    FROM infrastructure i, centroid c
    WHERE ST_Distance(c.geom::geography, i.geometry::geography) <= 5000
)
SELECT asset_type, label, distance_metres,
       'village_centroid_estimate' AS distance_basis
FROM ranked
WHERE rn = 1
ORDER BY asset_type;

-- ---------------------------------------------------------------------------
-- Q5a: recorded NASA POWER climate metrics (dates + units from metadata)
-- ---------------------------------------------------------------------------
SELECT observation_date,
       temp_c,
       temp_unit_original        AS temp_unit,
       precip_mm,
       precip_unit_original      AS precip_unit,
       solar_mj_m2_day,
       solar_unit_original       AS solar_unit,
       confidence_status
FROM climate_observations
WHERE location_id = 'LOC_MATAUR_CENTROID'
ORDER BY observation_date;

-- Q5b: satellite observations actually returned by AppEEARS
SELECT product_id,
       layer_name,
       observation_date,
       observation_period,
       ndvi,
       elevation_m,
       land_cover_class,          -- stays NULL: never fabricated
       quality_description,
       confidence_status
FROM satellite_observations
WHERE location_id = 'LOC_MATAUR_CENTROID'
ORDER BY product_id, observation_date;

-- Q5c: the transparent land-cover ABSENCE record (MCD12Q1 LC_Type1)
SELECT dataset, product_id, layer,
       requested_start, requested_end,
       status, reason, confidence_status
FROM data_availability
WHERE product_id = 'MCD12Q1.061';

-- Q5d: satellite imagery reference (GIBS - imagery, not measurements).
-- Two rows exist on purpose: the usable tile plus the first download that
-- turned out to be near-blank (kept as evidence, labelled in confidence_status).
SELECT image_id, layer_identifier, observation_date, crs, image_url, access_date,
       confidence_status
FROM satellite_images
ORDER BY observation_date;

-- ---------------------------------------------------------------------------
-- Q6: relationship graph around the selected parcel (nodes + edges)
-- (scripts/build_graph.py exports GraphML/JSON/PNG from the same data; this
--  query gives the structured edge list directly from the database.)
-- ---------------------------------------------------------------------------
SELECT 'located_in' AS relationship, p.parcel_id AS from_id, v.village_id AS to_id,
       p.confidence_status AS evidence
FROM parcels p JOIN villages v ON v.village_id = p.village_id
WHERE p.khasra_no = '798'
UNION ALL
SELECT 'located_in', v.village_id, t.tehsil_id, 'VERIFIED'
FROM villages v JOIN tehsils t ON t.tehsil_id = v.tehsil_id
WHERE v.village_id = 'VL_118661'
UNION ALL
SELECT 'located_in', t.tehsil_id, d.district_id, 'VERIFIED'
FROM tehsils t JOIN districts d ON d.district_id = t.district_id
WHERE t.tehsil_id = 'TH_00732'
UNION ALL
SELECT 'located_in', d.district_id, s.state_id, 'VERIFIED'
FROM districts d JOIN states s ON s.state_id = d.state_id
WHERE d.district_id = 'DT_138'
UNION ALL
SELECT 'owned_by', po.parcel_id, po.owner_id, po.confidence_status
FROM parcel_owners po
WHERE po.parcel_id = 'P_118661_798'
UNION ALL
SELECT 'has_climate_observation', 'P_118661_798', c.observation_id, c.confidence_status
FROM climate_observations c
WHERE c.location_id = 'LOC_MATAUR_CENTROID'
UNION ALL
SELECT 'has_satellite_observation', 'P_118661_798', s.observation_id, s.confidence_status
FROM satellite_observations s
WHERE s.location_id = 'LOC_MATAUR_CENTROID'
UNION ALL
SELECT 'observed_in', 'P_118661_798', g.image_id, g.confidence_status
FROM satellite_images g
UNION ALL
SELECT 'has_khasra', 'P_118661_798', 'K_798', 'VERIFIED'
UNION ALL
SELECT 'refers_to_location', c.observation_id, 'LOC_MATAUR_CENTROID', 'VERIFIED'
FROM climate_observations c
WHERE c.location_id = 'LOC_MATAUR_CENTROID'
UNION ALL
SELECT 'refers_to_location', s.observation_id, 'LOC_MATAUR_CENTROID', 'VERIFIED'
FROM satellite_observations s
WHERE s.location_id = 'LOC_MATAUR_CENTROID'
UNION ALL
SELECT 'near', 'P_118661_798', i.asset_id,
       'ESTIMATED - ' ||
       round(ST_Distance(v.centroid::geography, i.geometry::geography)::numeric, 1) ||
       ' m from approximate village centroid (no parcel polygon exists)'
FROM infrastructure i, villages v
WHERE v.village_id = 'VL_118661'
  AND ST_Distance(v.centroid::geography, i.geometry::geography) <= 5000;
