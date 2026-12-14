-- ============================================================================
-- indexes.sql - additional / idempotent index creation
-- The primary set of indexes is created at the end of schema.sql.
-- This file can be run separately (e.g. in psql) and is safe to re-run.
-- ============================================================================

CREATE INDEX IF NOT EXISTS idx_parcels_village   ON parcels (village_id);
CREATE INDEX IF NOT EXISTS idx_parcels_khasra    ON parcels (khasra_no);
CREATE INDEX IF NOT EXISTS idx_parcels_khata     ON parcels (khata_no);
CREATE INDEX IF NOT EXISTS idx_parcel_owners_own ON parcel_owners (owner_id);
CREATE INDEX IF NOT EXISTS idx_owners_name       ON owners (owner_name_normalized);
CREATE INDEX IF NOT EXISTS idx_climate_date      ON climate_observations (observation_date);
CREATE INDEX IF NOT EXISTS idx_climate_loc       ON climate_observations (location_id);
CREATE INDEX IF NOT EXISTS idx_satellite_date    ON satellite_observations (observation_date);
CREATE INDEX IF NOT EXISTS idx_satellite_product ON satellite_observations (product_id);
CREATE INDEX IF NOT EXISTS idx_infra_type        ON infrastructure (asset_type);
CREATE INDEX IF NOT EXISTS idx_prov_entity       ON provenance (entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_prov_source       ON provenance (source_name);

-- PostGIS spatial indexes (GiST)
CREATE INDEX IF NOT EXISTS idx_villages_centroid ON villages USING gist (centroid);
CREATE INDEX IF NOT EXISTS idx_parcels_geom      ON parcels USING gist (geometry);
CREATE INDEX IF NOT EXISTS idx_infra_geom        ON infrastructure USING gist (geometry);
CREATE INDEX IF NOT EXISTS idx_locations_geom    ON locations USING gist (geom);

-- Geography expressions used repeatedly by Question 4 (distance queries)
CREATE INDEX IF NOT EXISTS idx_infra_geom_geog ON infrastructure
    USING gist ((geometry::geography));
