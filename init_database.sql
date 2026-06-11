-- =============================================================================
-- Trading Platform – PostgreSQL Initialization Script
-- Production-grade schema: constraints, indexes, and seed data
-- =============================================================================

-- ---------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------

CREATE TABLE portfolios (
    id    BIGSERIAL PRIMARY KEY,
    owner VARCHAR(100) NOT NULL,
    name  VARCHAR(100) NOT NULL,
    CONSTRAINT uq_portfolio_owner_name UNIQUE (owner, name)
);

CREATE TABLE trades (
    id           BIGSERIAL PRIMARY KEY,
    portfolio_id BIGINT       NOT NULL,
    ticker       VARCHAR(16)  NOT NULL,
    side         VARCHAR(8)   NOT NULL,
    amount       FLOAT8       NOT NULL,
    price        FLOAT8       NOT NULL,
    trade_time   TIMESTAMP    NOT NULL,
    status       VARCHAR(16)  NOT NULL,
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(id) ON DELETE CASCADE
);

CREATE TABLE market_data (
    id         BIGSERIAL,
    ticker     VARCHAR(16) NOT NULL,
    trade_time TIMESTAMP   NOT NULL,
    price      FLOAT8      NOT NULL,
    volume     FLOAT8      NOT NULL,
    extra_json JSON,
    PRIMARY KEY (id, trade_time)
) PARTITION BY RANGE (trade_time);

-- Create monthly partitions for market_data (current and future months)
CREATE TABLE market_data_2024_01 PARTITION OF market_data
    FOR VALUES FROM ('2024-01-01') TO ('2024-02-01');

CREATE TABLE market_data_2024_02 PARTITION OF market_data
    FOR VALUES FROM ('2024-02-01') TO ('2024-03-01');

CREATE TABLE market_data_2024_03 PARTITION OF market_data
    FOR VALUES FROM ('2024-03-01') TO ('2024-04-01');

CREATE TABLE market_data_2024_04 PARTITION OF market_data
    FOR VALUES FROM ('2024-04-01') TO ('2024-05-01');

CREATE TABLE market_data_2024_05 PARTITION OF market_data
    FOR VALUES FROM ('2024-05-01') TO ('2024-06-01');

CREATE TABLE market_data_2024_06 PARTITION OF market_data
    FOR VALUES FROM ('2024-06-01') TO ('2024-07-01');

CREATE TABLE market_data_default PARTITION OF market_data DEFAULT;

CREATE TABLE audit_logs (
    id            BIGSERIAL,
    trade_id      BIGINT       NOT NULL,
    event_type    VARCHAR(32)  NOT NULL,
    event_data    JSON         NOT NULL,
    log_timestamp TIMESTAMP    NOT NULL,
    PRIMARY KEY (id, log_timestamp),
    FOREIGN KEY (trade_id) REFERENCES trades(id) ON DELETE CASCADE
) PARTITION BY RANGE (log_timestamp);

-- Create monthly partitions for audit_logs (current and future months)
CREATE TABLE audit_logs_2024_01 PARTITION OF audit_logs
    FOR VALUES FROM ('2024-01-01') TO ('2024-02-01');

CREATE TABLE audit_logs_2024_02 PARTITION OF audit_logs
    FOR VALUES FROM ('2024-02-01') TO ('2024-03-01');

CREATE TABLE audit_logs_2024_03 PARTITION OF audit_logs
    FOR VALUES FROM ('2024-03-01') TO ('2024-04-01');

CREATE TABLE audit_logs_2024_04 PARTITION OF audit_logs
    FOR VALUES FROM ('2024-04-01') TO ('2024-05-01');

CREATE TABLE audit_logs_2024_05 PARTITION OF audit_logs
    FOR VALUES FROM ('2024-05-01') TO ('2024-06-01');

CREATE TABLE audit_logs_2024_06 PARTITION OF audit_logs
    FOR VALUES FROM ('2024-06-01') TO ('2024-07-01');

CREATE TABLE audit_logs_default PARTITION OF audit_logs DEFAULT;

-- ---------------------------------------------------------------------------
-- OLTP indexes – fast point lookups
-- ---------------------------------------------------------------------------

-- Portfolio → trades join (most frequent access pattern)
CREATE INDEX idx_trades_portfolio_id ON trades(portfolio_id);

-- Portfolio summary covering index: eliminates second pass for amount/time
CREATE INDEX idx_trades_portfolio_summary
    ON trades(portfolio_id, trade_time DESC)
    INCLUDE (amount, ticker);

-- Ticker + time lookups (market data feeds, trade history)
CREATE INDEX idx_trades_ticker_time ON trades(ticker, trade_time DESC);

-- Owner-based portfolio lookups
CREATE INDEX idx_portfolios_owner ON portfolios(owner);

-- Partial index for active/pending status filtering
CREATE INDEX idx_trades_status_active ON trades(status)
    WHERE status IN ('executed', 'pending');

-- Composite index for compliance reporting (time range + side filtering)
CREATE INDEX idx_trades_time_side ON trades(trade_time, side);

-- ---------------------------------------------------------------------------
-- Time-series indexes (BRIN) – compact, fast range scans on large tables
-- ---------------------------------------------------------------------------

CREATE INDEX idx_market_data_timestamp_brin
    ON market_data USING BRIN (trade_time)
    WITH (pages_per_range = 128);

CREATE INDEX idx_market_data_ticker_btree ON market_data(ticker, trade_time DESC);

CREATE INDEX idx_audit_logs_trade_id_time ON audit_logs(trade_id, log_timestamp DESC);

CREATE INDEX idx_audit_logs_timestamp_brin
    ON audit_logs USING BRIN (log_timestamp)
    WITH (pages_per_range = 128);

-- Composite index for audit coverage queries (time range + trade_id)
CREATE INDEX idx_audit_logs_time_trade_id ON audit_logs(log_timestamp, trade_id);

-- ---------------------------------------------------------------------------
-- Seed: portfolios
-- ---------------------------------------------------------------------------

INSERT INTO portfolios (owner, name)
VALUES ('alice', 'growth'), ('bob', 'value'), ('carol', 'daytrade');

-- ---------------------------------------------------------------------------
-- Seed: 5000 trades + matching market_data rows
-- ---------------------------------------------------------------------------

DO $$
DECLARE
    i    INT;
    p    INT;
    t    TEXT;
    s    TEXT;
BEGIN
    FOR i IN 1..5000 LOOP
        p := (i % 3) + 1;
        t := CASE WHEN (i % 2) = 0 THEN 'AAPL' ELSE 'GOOG' END;
        s := CASE WHEN (i % 10) = 0 THEN 'pending' ELSE 'executed' END;

        INSERT INTO trades (portfolio_id, ticker, side, amount, price, trade_time, status)
        VALUES (
            p, t,
            CASE WHEN (i % 2) = 0 THEN 'buy' ELSE 'sell' END,
            ROUND((RANDOM() * 100)::NUMERIC, 4),
            ROUND((RANDOM() * 1000 + 100)::NUMERIC, 4),
            NOW() - (i || ' minutes')::INTERVAL,
            s
        );

        INSERT INTO market_data (ticker, trade_time, price, volume, extra_json)
        VALUES (
            t,
            NOW() - (i || ' minutes')::INTERVAL,
            ROUND((RANDOM() * 1000 + 100)::NUMERIC, 4),
            ROUND((RANDOM() * 1000)::NUMERIC, 4),
            '{"source": "seed", "version": 1}'::JSON
        );
    END LOOP;
END$$;

-- ---------------------------------------------------------------------------
-- Seed: full audit logs – one TRADE_EXECUTED log per trade (all 5000)
-- ---------------------------------------------------------------------------

DO $$
DECLARE
    i          INT;
    event_type TEXT;
BEGIN
    FOR i IN 1..5000 LOOP
        event_type := CASE
            WHEN (i % 10) = 0 THEN 'TRADE_CANCEL'
            ELSE 'TRADE_EXECUTED'
        END;

        INSERT INTO audit_logs (trade_id, event_type, event_data, log_timestamp)
        VALUES (
            i,
            event_type,
            json_build_object(
                'msg',        'Seed audit event',
                'trade_id',   i,
                'event_type', event_type,
                'seeded',     true
            ),
            NOW() - (i || ' seconds')::INTERVAL
        );
    END LOOP;
END$$;
