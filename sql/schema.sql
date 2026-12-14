-- ============================================================================
-- schema.sql - canonical data model for the Heuro land knowledge-graph project
-- Target: PostgreSQL 16 + PostGIS 3.4 (Docker image postgis/postgis:16-3.4)
--
-- Design notes
--   * Administrative codes are TEXT (leading zeros: '09', '00732').
--   * khasra_no is TEXT (identifiers, not measures).
--   * geometry = WGS84 (EPSG:4326); distances use ::geography (metres, geodesic).
--   * geometry columns are NULLable: BhuNaksha publishes no machine-readable
--     parcel polygon, so parcels.geometry stays NULL with geometry_status set.
--   * Every entity carries source_id + confidence_status (VERIFIED / DERIVED /
--     ESTIMATED / UNAVAILABLE).
--   * data_availability stores the TRANSPARENT ABSENCE of datasets (e.g. the
--     MCD12Q1 land-cover observation that the AppEEARS bundle did not return).
--
-- This file is executed by scripts/load_database.py (it drops and recreates the
-- schema, so it is safe to re-run).
-- ============================================================================

DROP SCHEMA IF EXISTS public CASCADE;
CREATE SCHEMA public;
SET search_path = public;

CREATE EXTENSION IF NOT EXISTS postgis;

-- ---------------------------------------------------------------- sources ---
CREATE TABLE sources (
    source_id        text PRIMARY KEY,
    source_name      text NOT NULL,
    source_url       text NOT NULL,
    access_date      date NOT NULL,
    acquisition_method text NOT NULL,
    license_or_attribution text,
    notes            text
);

-- ------------------------------------------------- administrative hierarchy --
CREATE TABLE states (
    state_id            text PRIMARY KEY,
    state_name          text NOT NULL,
    state_name_original text,
    state_code          text NOT NULL UNIQUE
);

CREATE TABLE districts (
    district_id            text PRIMARY KEY,
    district_name          text NOT NULL,
    district_name_original text,
    district_code          text NOT NULL UNIQUE,
    state_id               text NOT NULL REFERENCES states (state_id)
);

CREATE TABLE tehsils (
    tehsil_id            text PRIMARY KEY,
    tehsil_name          text NOT NULL,
    tehsil_name_original text,
    tehsil_code          text NOT NULL UNIQUE,
    district_id          text NOT NULL REFERENCES districts (district_id)
);

CREATE TABLE villages (
    village_id               text PRIMARY KEY,
    village_name             text NOT NULL,
    village_name_original    text,
    village_code             text NOT NULL UNIQUE,
    tehsil_id                text NOT NULL REFERENCES tehsils (tehsil_id),
    recorded_area_hectares   numeric(10, 2),   -- VILLAGE area (489.94 ha), never parcel area
    centroid                 geometry(Point, 4326),  -- approximate village centroid (ESTIMATED)
    centroid_confidence      text,
    source_id                text REFERENCES sources (source_id)
);

-- Village digitisation status shown by the UP GeoDashboard (displayed values)
CREATE TABLE village_digitization (
    village_id   text PRIMARY KEY REFERENCES villages (village_id),
    metrics      jsonb NOT NULL,               -- the 14 displayed count/status values
    interpretation text,
    source_id    text REFERENCES sources (source_id),
    confidence_status text NOT NULL
);

-- ------------------------------------------------------------------ people --
CREATE TABLE owners (
    owner_id                   text PRIMARY KEY,
    owner_name_original        text NOT NULL,  -- Devanagari, as printed
    owner_name_normalized      text NOT NULL,  -- honorific/age markers split out
    owner_name_script          text NOT NULL DEFAULT 'Devanagari',
    title                      text,
    is_minor                   boolean NOT NULL DEFAULT false,
    age_years                  int,
    guardian_or_relation_original text,
    residence_original         text,
    owner_type                 text,
    source_id                  text REFERENCES sources (source_id),
    confidence_status          text NOT NULL
);

-- ---------------------------------------------------------------- parcels ---
CREATE TABLE parcels (
    parcel_id            text PRIMARY KEY,
    khasra_no            text NOT NULL,        -- TEXT on purpose
    khata_no             text NOT NULL,
    gata_unique_code     text,
    village_id           text NOT NULL REFERENCES villages (village_id),
    area_value           numeric(12, 6) NOT NULL,
    area_unit            text NOT NULL DEFAULT 'hectare',
    area_m2              numeric(12, 2),
    original_area_value  numeric(12, 6) NOT NULL,
    original_area_unit   text NOT NULL,
    revenue_rupees       numeric(10, 2),
    geometry             geometry(Geometry, 4326),   -- NULL: no published polygon
    geometry_status      text NOT NULL,
    source_id            text REFERENCES sources (source_id),
    confidence_status    text NOT NULL,
    UNIQUE (village_id, khasra_no, khata_no)
);

CREATE TABLE parcel_owners (
    parcel_id        text NOT NULL REFERENCES parcels (parcel_id),
    owner_id         text NOT NULL REFERENCES owners (owner_id),
    share_original   text NOT NULL,             -- e.g. '4/250'
    share_numerator  int  NOT NULL,
    share_denominator int NOT NULL,
    share_fraction   numeric(10, 6) NOT NULL,
    share_area_ha    numeric(12, 6) NOT NULL,
    ownership_source text NOT NULL,
    ownership_details text,
    source_id        text REFERENCES sources (source_id),
    confidence_status text NOT NULL,
    PRIMARY KEY (parcel_id, owner_id)
);

-- --------------------------------------------------------- infrastructure ---
CREATE TABLE infrastructure (
    asset_id        text PRIMARY KEY,
    osm_id          text NOT NULL UNIQUE,
    asset_type      text NOT NULL CHECK (asset_type IN
                      ('road', 'railway', 'railway_station', 'water')),
    name            text,
    alt_name        text,
    ref             text,
    ref_original    text,
    alias_source    text,
    highway         text,
    railway         text,
    waterway        text,
    geometry        geometry(Geometry, 4326) NOT NULL,
    source_id       text REFERENCES sources (source_id),
    confidence_status text NOT NULL
);

-- ----------------------------------------------------- observation locations --
CREATE TABLE locations (
    location_id    text PRIMARY KEY,
    name           text NOT NULL,
    location_type  text NOT NULL,     -- e.g. 'village_centroid'
    geom           geometry(Point, 4326) NOT NULL,
    confidence_status text NOT NULL
);

-- ---------------------------------------------------------- climate (POWER) --
CREATE TABLE climate_observations (
    observation_id       text PRIMARY KEY,
    location_id          text NOT NULL REFERENCES locations (location_id),
    observation_date     date NOT NULL,
    temp_c               numeric(6, 2),        -- NULL if NASA fill value was present
    precip_mm            numeric(6, 2),
    solar_mj_m2_day      numeric(6, 2),
    temp_unit_original   text,
    precip_unit_original text,
    solar_unit_original  text,
    lat                  numeric(9, 6),
    lon                  numeric(9, 6),
    elevation_m_grid     numeric(7, 2),
    source_id            text REFERENCES sources (source_id),
    confidence_status    text NOT NULL,
    UNIQUE (location_id, observation_date)
);

-- --------------------------------------------- satellite (AppEEARS) ---------
CREATE TABLE satellite_observations (
    observation_id      text PRIMARY KEY,
    location_id         text NOT NULL REFERENCES locations (location_id),
    product_id          text NOT NULL,
    layer_name          text NOT NULL,
    observation_date    date,                   -- NULL allowed for static/period data
    observation_period  text,
    ndvi                numeric(6, 4),         -- NULL where the layer returned nothing
    land_cover_class    text,                   -- stays NULL while UNAVAILABLE
    elevation_m         numeric(7, 2),
    quality_value       text,
    quality_description text,
    source_id           text REFERENCES sources (source_id),
    confidence_status   text NOT NULL
);

-- Transparent record of a dataset that WAS requested but NOT returned.
-- (Assignment rule: never insert a fabricated satellite observation.)
CREATE TABLE data_availability (
    availability_id     text PRIMARY KEY,
    dataset             text NOT NULL,
    source              text NOT NULL,
    product_id          text,
    layer               text,
    requested_start     date,
    requested_end       date,
    status              text NOT NULL CHECK (status IN ('AVAILABLE', 'UNAVAILABLE')),
    reason              text,
    record              jsonb NOT NULL,        -- full availability/provenance record
    source_id           text REFERENCES sources (source_id),
    confidence_status   text NOT NULL
);

-- Satellite imagery reference (GIBS) - imagery, NOT measurements
CREATE TABLE satellite_images (
    image_id            text PRIMARY KEY,
    layer_identifier    text NOT NULL,
    observation_date    date NOT NULL,
    crs                 text NOT NULL,
    bbox                numeric(8, 4)[],
    image_url           text NOT NULL,
    file_path           text,
    access_date         date NOT NULL,
    acknowledgement     text,
    source_id           text REFERENCES sources (source_id),
    confidence_status   text NOT NULL
);

-- ----------------------------------------------------------- provenance -----
CREATE TABLE provenance (
    provenance_id       bigserial PRIMARY KEY,
    source_name         text NOT NULL,
    source_url          text NOT NULL,
    access_date         date NOT NULL,
    source_record_id    text,
    entity_type         text NOT NULL,
    entity_id           text NOT NULL,
    original_field      text NOT NULL,
    original_value      text,
    normalized_value    text,
    normalization_rule  text NOT NULL,
    confidence_status   text NOT NULL CHECK (confidence_status IN
                          ('VERIFIED', 'DERIVED', 'ESTIMATED', 'UNAVAILABLE'))
);

-- ============================================================================
-- indexes (see sql/indexes.sql for the full set; created there as well)
-- ============================================================================
CREATE INDEX idx_parcels_village   ON parcels (village_id);
CREATE INDEX idx_parcels_khasra    ON parcels (khasra_no);
CREATE INDEX idx_parcel_owners_own ON parcel_owners (owner_id);
CREATE INDEX idx_climate_date      ON climate_observations (observation_date);
CREATE INDEX idx_climate_loc       ON climate_observations (location_id);
CREATE INDEX idx_satellite_date    ON satellite_observations (observation_date);
CREATE INDEX idx_satellite_product ON satellite_observations (product_id);
CREATE INDEX idx_infra_type        ON infrastructure (asset_type);
CREATE INDEX idx_prov_entity       ON provenance (entity_type, entity_id);

CREATE INDEX idx_villages_centroid ON villages USING gist (centroid);
CREATE INDEX idx_parcels_geom      ON parcels USING gist (geometry);
CREATE INDEX idx_infra_geom        ON infrastructure USING gist (geometry);
CREATE INDEX idx_locations_geom    ON locations USING gist (geom);
