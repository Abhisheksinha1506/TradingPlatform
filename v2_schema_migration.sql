-- =============================================================================
-- Trading Platform – v2 Schema Migration
-- Applies incremental changes on top of the existing v1 schema.
-- Safe to run on a live database (uses IF NOT EXISTS / DO blocks).
-- =============================================================================

-- ---------------------------------------------------------------------------
-- 1. Convert JSON → JSONB (preserves data, gains GIN indexability)
-- ---------------------------------------------------------------------------

ALTER TABLE audit_logs
    ALTER COLUMN event_data TYPE JSONB USING event_data::JSONB;

ALTER TABLE market_data
    ALTER COLUMN extra_json TYPE JSONB USING extra_json::JSONB;


-- ---------------------------------------------------------------------------
-- 2. Convert TIMESTAMP → TIMESTAMPTZ (UTC-aware)
--    All existing values are assumed to be UTC; the USING clause is safe.
-- ---------------------------------------------------------------------------

ALTER TABLE trades
    ALTER COLUMN trade_time TYPE TIMESTAMPTZ
    USING trade_time AT TIME ZONE 'UTC';

ALTER TABLE market_data
    ALTER COLUMN trade_time TYPE TIMESTAMPTZ
    USING trade_time AT TIME ZONE 'UTC';

ALTER TABLE audit_logs
    ALTER COLUMN log_timestamp TYPE TIMESTAMPTZ
    USING log_timestamp AT TIME ZONE 'UTC';


-- ---------------------------------------------------------------------------
-- 3. Convert FLOAT8 → NUMERIC(18,8) for exact financial arithmetic
--    FLOAT8 accumulates rounding errors; Numeric is exact.
-- ---------------------------------------------------------------------------

ALTER TABLE trades
    ALTER COLUMN amount TYPE NUMERIC(18,8) USING amount::NUMERIC,
    ALTER COLUMN price  TYPE NUMERIC(18,8) USING price::NUMERIC;

ALTER TABLE market_data
    ALTER COLUMN price  TYPE NUMERIC(18,8) USING price::NUMERIC,
    ALTER COLUMN volume TYPE NUMERIC(18,8) USING volume::NUMERIC;


-- ---------------------------------------------------------------------------
-- 4. Domain / CHECK constraints
-- ---------------------------------------------------------------------------

ALTER TABLE trades
    ADD CONSTRAINT ck_trade_side
        CHECK (side IN ('buy','sell')),
    ADD CONSTRAINT ck_trade_status
        CHECK (status IN ('executed','pending','cancelled','rejected','settled')),
    ADD CONSTRAINT ck_trade_amount_positive
        CHECK (amount > 0),
    ADD CONSTRAINT ck_trade_price_positive
        CHECK (price > 0);

ALTER TABLE audit_logs
    ADD CONSTRAINT ck_audit_event_type_nonempty
        CHECK (event_type <> '');


-- ---------------------------------------------------------------------------
-- 5. Add created_at to portfolios (useful for audit / data lineage)
-- ---------------------------------------------------------------------------

ALTER TABLE portfolios
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();


-- ---------------------------------------------------------------------------
-- 6. New / missing indexes
-- ---------------------------------------------------------------------------

-- Compliance reporting: date range + side filter
CREATE INDEX IF NOT EXISTS idx_trades_time_side
    ON trades(trade_time, side);

-- Audit coverage query: log_timestamp + trade_id (composite)
CREATE INDEX IF NOT EXISTS idx_audit_logs_time_trade_id
    ON audit_logs(log_timestamp, trade_id);

-- Per-event-type queries on audit_logs
CREATE INDEX IF NOT EXISTS idx_audit_logs_event_type
    ON audit_logs(event_type);

-- GIN index on audit_logs.event_data for JSONB containment queries
-- e.g.  WHERE event_data @> '{"user_id": 42}'
CREATE INDEX IF NOT EXISTS idx_audit_logs_event_data_gin
    ON audit_logs USING GIN (event_data);


-- ---------------------------------------------------------------------------
-- 7. Create 2025 / 2026 partitions for audit_logs and market_data
--    (original SQL only created 2024 partitions)
-- ---------------------------------------------------------------------------

-- audit_logs 2025
DO $$ BEGIN
    CREATE TABLE IF NOT EXISTS audit_logs_2025_01 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-01-01') TO ('2025-02-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_02 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-02-01') TO ('2025-03-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_03 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-03-01') TO ('2025-04-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_04 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-04-01') TO ('2025-05-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_05 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-05-01') TO ('2025-06-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_06 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-06-01') TO ('2025-07-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_07 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-07-01') TO ('2025-08-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_08 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-08-01') TO ('2025-09-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_09 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-09-01') TO ('2025-10-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_10 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-10-01') TO ('2025-11-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_11 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-11-01') TO ('2025-12-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2025_12 PARTITION OF audit_logs
        FOR VALUES FROM ('2025-12-01') TO ('2026-01-01');
EXCEPTION WHEN duplicate_table THEN NULL; END $$;

-- audit_logs 2026
DO $$ BEGIN
    CREATE TABLE IF NOT EXISTS audit_logs_2026_01 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-01-01') TO ('2026-02-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_02 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-02-01') TO ('2026-03-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_03 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-03-01') TO ('2026-04-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_04 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-04-01') TO ('2026-05-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_05 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-05-01') TO ('2026-06-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_06 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-06-01') TO ('2026-07-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_07 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-07-01') TO ('2026-08-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_08 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-08-01') TO ('2026-09-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_09 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-09-01') TO ('2026-10-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_10 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-10-01') TO ('2026-11-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_11 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-11-01') TO ('2026-12-01');
    CREATE TABLE IF NOT EXISTS audit_logs_2026_12 PARTITION OF audit_logs
        FOR VALUES FROM ('2026-12-01') TO ('2027-01-01');
EXCEPTION WHEN duplicate_table THEN NULL; END $$;

-- market_data 2025
DO $$ BEGIN
    CREATE TABLE IF NOT EXISTS market_data_2025_01 PARTITION OF market_data
        FOR VALUES FROM ('2025-01-01') TO ('2025-02-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_02 PARTITION OF market_data
        FOR VALUES FROM ('2025-02-01') TO ('2025-03-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_03 PARTITION OF market_data
        FOR VALUES FROM ('2025-03-01') TO ('2025-04-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_04 PARTITION OF market_data
        FOR VALUES FROM ('2025-04-01') TO ('2025-05-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_05 PARTITION OF market_data
        FOR VALUES FROM ('2025-05-01') TO ('2025-06-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_06 PARTITION OF market_data
        FOR VALUES FROM ('2025-06-01') TO ('2025-07-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_07 PARTITION OF market_data
        FOR VALUES FROM ('2025-07-01') TO ('2025-08-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_08 PARTITION OF market_data
        FOR VALUES FROM ('2025-08-01') TO ('2025-09-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_09 PARTITION OF market_data
        FOR VALUES FROM ('2025-09-01') TO ('2025-10-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_10 PARTITION OF market_data
        FOR VALUES FROM ('2025-10-01') TO ('2025-11-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_11 PARTITION OF market_data
        FOR VALUES FROM ('2025-11-01') TO ('2025-12-01');
    CREATE TABLE IF NOT EXISTS market_data_2025_12 PARTITION OF market_data
        FOR VALUES FROM ('2025-12-01') TO ('2026-01-01');
EXCEPTION WHEN duplicate_table THEN NULL; END $$;

-- market_data 2026
DO $$ BEGIN
    CREATE TABLE IF NOT EXISTS market_data_2026_01 PARTITION OF market_data
        FOR VALUES FROM ('2026-01-01') TO ('2026-02-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_02 PARTITION OF market_data
        FOR VALUES FROM ('2026-02-01') TO ('2026-03-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_03 PARTITION OF market_data
        FOR VALUES FROM ('2026-03-01') TO ('2026-04-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_04 PARTITION OF market_data
        FOR VALUES FROM ('2026-04-01') TO ('2026-05-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_05 PARTITION OF market_data
        FOR VALUES FROM ('2026-05-01') TO ('2026-06-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_06 PARTITION OF market_data
        FOR VALUES FROM ('2026-06-01') TO ('2026-07-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_07 PARTITION OF market_data
        FOR VALUES FROM ('2026-07-01') TO ('2026-08-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_08 PARTITION OF market_data
        FOR VALUES FROM ('2026-08-01') TO ('2026-09-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_09 PARTITION OF market_data
        FOR VALUES FROM ('2026-09-01') TO ('2026-10-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_10 PARTITION OF market_data
        FOR VALUES FROM ('2026-10-01') TO ('2026-11-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_11 PARTITION OF market_data
        FOR VALUES FROM ('2026-11-01') TO ('2026-12-01');
    CREATE TABLE IF NOT EXISTS market_data_2026_12 PARTITION OF market_data
        FOR VALUES FROM ('2026-12-01') TO ('2027-01-01');
EXCEPTION WHEN duplicate_table THEN NULL; END $$;


-- ---------------------------------------------------------------------------
-- 8. Update PostgreSQL planner statistics targets for high-cardinality cols
-- ---------------------------------------------------------------------------

ALTER TABLE trades       ALTER COLUMN trade_time  SET STATISTICS 500;
ALTER TABLE audit_logs   ALTER COLUMN log_timestamp SET STATISTICS 500;
ALTER TABLE audit_logs   ALTER COLUMN trade_id    SET STATISTICS 500;

ANALYZE trades;
ANALYZE audit_logs;
ANALYZE market_data;
ANALYZE portfolios;


-- ---------------------------------------------------------------------------
-- 9. Refresh statement timeout at DB level (belt-and-suspenders)
-- ---------------------------------------------------------------------------

ALTER DATABASE tradingdb SET statement_timeout = '30s';
ALTER DATABASE tradingdb SET lock_timeout      = '10s';
ALTER DATABASE tradingdb SET idle_in_transaction_session_timeout = '60s';


-- ---------------------------------------------------------------------------
-- 10. Audit log DB-level immutability rules (prevent UPDATE / DELETE)
-- ---------------------------------------------------------------------------

CREATE OR REPLACE RULE no_update_audit_logs AS
    ON UPDATE TO audit_logs
    DO INSTEAD NOTHING;

CREATE OR REPLACE RULE no_delete_audit_logs AS
    ON DELETE TO audit_logs
    DO INSTEAD NOTHING;
