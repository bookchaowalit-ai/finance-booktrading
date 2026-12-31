-- +migrate Down
ALTER TABLE bot_unresolved_orders DROP COLUMN IF EXISTS exchange_ref;
DROP TABLE IF EXISTS bot_positions;
