-- +migrate Up
-- What a running grid or auto bot holds, per mode and symbol, so that the next
-- start of the same bot goes on protecting it after a crash or a deploy. A stop
-- by the user removes the rows of that run.
CREATE TABLE IF NOT EXISTS bot_positions (
    mode       VARCHAR(16) NOT NULL,
    symbol     VARCHAR(32) NOT NULL,
    state      JSONB       NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (mode, symbol)
);

-- The exchange's own ID of an order, once it is known: Binance TH gives a
-- cancelled order another client order ID.
ALTER TABLE bot_unresolved_orders ADD COLUMN IF NOT EXISTS exchange_ref VARCHAR(160) NOT NULL DEFAULT '';
