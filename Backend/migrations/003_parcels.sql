-- Parcel tracking tables (DATABASE_DESIGN v0.4)
-- New tables only. Core tables from 001 and indexes from 002 are untouched
CREATE TABLE IF NOT EXISTS parcels (
    id BIGSERIAL PRIMARY KEY,
    parcel_no TEXT NOT NULL UNIQUE CHECK (char_length(parcel_no) BETWEEN 1 AND 100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS parcel_records (
    id BIGSERIAL PRIMARY KEY,
    parcel_id BIGINT NOT NULL REFERENCES parcels(id) ON DELETE RESTRICT,
    client_record_id TEXT NOT NULL UNIQUE CHECK (char_length(client_record_id) BETWEEN 1 AND 100),
    record_type TEXT NOT NULL CHECK (record_type IN ('inbound', 'outbound')),
    pickup_code TEXT,
    shelf_id TEXT,
    levels SMALLINT CHECK (levels IS NULL OR (levels >= 1 AND levels <= 20)),
    occurred_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (
        (record_type = 'inbound' AND pickup_code IS NOT NULL AND shelf_id IS NOT NULL AND levels IS NOT NULL)
        OR (record_type = 'outbound' AND pickup_code IS NULL AND shelf_id IS NULL AND levels IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_parcel_records_parcel_occurred_id ON parcel_records (parcel_id, occurred_at DESC, id DESC);
