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
