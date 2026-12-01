-- SHAM'A topic 10: closed-by-default loyalty ledger foundation.
-- Runtime redemption remains disabled until service logic and acceptance tests ship.
BEGIN;

CREATE TABLE loyalty_accounts (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,
  available_points INTEGER NOT NULL DEFAULT 0 CHECK(available_points>=0),
  pending_points INTEGER NOT NULL DEFAULT 0 CHECK(pending_points>=0),
  reserved_points INTEGER NOT NULL DEFAULT 0 CHECK(reserved_points>=0),
  debt_points INTEGER NOT NULL DEFAULT 0 CHECK(debt_points>=0),
  updated_at INTEGER NOT NULL
);

CREATE TABLE loyalty_ledger (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  entry_type TEXT NOT NULL CHECK(entry_type IN (
    'award_pending','award_available','reservation','reservation_release',
    'redemption','return_reversal','debt_repayment','expiry','manual_adjustment'
  )),
  points_delta INTEGER NOT NULL CHECK(points_delta<>0),
  reference_type TEXT NOT NULL CHECK(reference_type IN (
    'order_item','reservation','redemption','return_request','loyalty_lot','admin_adjustment'
  )),
  reference_id TEXT NOT NULL,
  order_item_id INTEGER REFERENCES order_items(id) ON DELETE RESTRICT,
  idempotency_key TEXT NOT NULL UNIQUE,
  policy_version INTEGER NOT NULL CHECK(policy_version>=1),
  created_at INTEGER NOT NULL
);
CREATE INDEX loyalty_ledger_user_timeline ON loyalty_ledger(user_id,id DESC);
CREATE INDEX loyalty_ledger_order_item ON loyalty_ledger(order_item_id,id);

CREATE TABLE loyalty_lots (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  source_ledger_id INTEGER NOT NULL UNIQUE REFERENCES loyalty_ledger(id) ON DELETE RESTRICT,
  order_item_id INTEGER REFERENCES order_items(id) ON DELETE RESTRICT,
  awarded_points INTEGER NOT NULL CHECK(awarded_points>0),
  remaining_points INTEGER NOT NULL CHECK(remaining_points BETWEEN 0 AND awarded_points),
  status TEXT NOT NULL CHECK(status IN ('pending','available','exhausted','expired','reversed')),
  available_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  policy_version INTEGER NOT NULL CHECK(policy_version>=1),
  created_at INTEGER NOT NULL,
  CHECK(expires_at>available_at)
);
CREATE INDEX loyalty_lots_fifo ON loyalty_lots(user_id,status,expires_at,id);
CREATE INDEX loyalty_lots_order_item ON loyalty_lots(order_item_id,id);

CREATE TABLE loyalty_reservations (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  order_id INTEGER REFERENCES orders(id) ON DELETE RESTRICT,
  points INTEGER NOT NULL CHECK(points>=500),
  status TEXT NOT NULL CHECK(status IN ('active','confirmed','released','expired','failed')),
  idempotency_key TEXT NOT NULL UNIQUE,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  resolved_at INTEGER,
  CHECK(expires_at>created_at),
  CHECK((status='active' AND resolved_at IS NULL) OR (status<>'active' AND resolved_at IS NOT NULL))
);
CREATE INDEX loyalty_reservations_user_status ON loyalty_reservations(user_id,status,expires_at);

CREATE TABLE loyalty_reservation_items (
  reservation_id INTEGER NOT NULL REFERENCES loyalty_reservations(id) ON DELETE RESTRICT,
  lot_id INTEGER NOT NULL REFERENCES loyalty_lots(id) ON DELETE RESTRICT,
  points INTEGER NOT NULL CHECK(points>0),
  PRIMARY KEY(reservation_id,lot_id)
);
CREATE INDEX loyalty_reservation_items_lot ON loyalty_reservation_items(lot_id,reservation_id);

CREATE TABLE loyalty_redemptions (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  reservation_id INTEGER NOT NULL UNIQUE REFERENCES loyalty_reservations(id) ON DELETE RESTRICT,
  order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id) ON DELETE RESTRICT,
  points INTEGER NOT NULL CHECK(points>=500),
  discount_fils INTEGER NOT NULL CHECK(discount_fils>0),
  status TEXT NOT NULL CHECK(status IN ('confirmed','partially_reversed','reversed')),
  idempotency_key TEXT NOT NULL UNIQUE,
  policy_version INTEGER NOT NULL CHECK(policy_version>=1),
  created_at INTEGER NOT NULL
);
CREATE INDEX loyalty_redemptions_user_timeline ON loyalty_redemptions(user_id,id DESC);

CREATE TABLE loyalty_redemption_items (
  redemption_id INTEGER NOT NULL REFERENCES loyalty_redemptions(id) ON DELETE RESTRICT,
  lot_id INTEGER NOT NULL REFERENCES loyalty_lots(id) ON DELETE RESTRICT,
  points INTEGER NOT NULL CHECK(points>0),
  PRIMARY KEY(redemption_id,lot_id)
);
CREATE INDEX loyalty_redemption_items_lot ON loyalty_redemption_items(lot_id,redemption_id);

CREATE TABLE loyalty_order_allocations (
  id INTEGER PRIMARY KEY,
  redemption_id INTEGER NOT NULL REFERENCES loyalty_redemptions(id) ON DELETE RESTRICT,
  order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
  seller_order_id INTEGER NOT NULL REFERENCES seller_orders(id) ON DELETE RESTRICT,
  order_item_id INTEGER NOT NULL REFERENCES order_items(id) ON DELETE RESTRICT,
  discount_fils INTEGER NOT NULL CHECK(discount_fils>0),
  UNIQUE(redemption_id,order_item_id)
);
CREATE INDEX loyalty_order_allocations_seller ON loyalty_order_allocations(seller_order_id,order_item_id);

CREATE TABLE loyalty_return_adjustments (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  return_request_id INTEGER NOT NULL UNIQUE REFERENCES return_requests(id) ON DELETE RESTRICT,
  order_item_id INTEGER NOT NULL REFERENCES order_items(id) ON DELETE RESTRICT,
  points_reversed INTEGER NOT NULL DEFAULT 0 CHECK(points_reversed>=0),
  discount_reversed_fils INTEGER NOT NULL DEFAULT 0 CHECK(discount_reversed_fils>=0),
  idempotency_key TEXT NOT NULL UNIQUE,
  created_at INTEGER NOT NULL,
  CHECK(points_reversed>0 OR discount_reversed_fils>0)
);
CREATE INDEX loyalty_return_adjustments_item ON loyalty_return_adjustments(order_item_id,id);

CREATE TRIGGER immutable_loyalty_ledger_update BEFORE UPDATE ON loyalty_ledger
BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER immutable_loyalty_ledger_delete BEFORE DELETE ON loyalty_ledger
BEGIN SELECT RAISE(ABORT,'append-only'); END;

INSERT INTO settings(key,value) VALUES('loyalty_enabled','0');

COMMIT;
