-- Enforce cross-row ownership and order lineage for loyalty records.
-- These guards are intentionally independent of the disabled runtime feature flag.

CREATE TRIGGER loyalty_lot_source_owner_insert
BEFORE INSERT ON loyalty_lots
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_ledger l
   WHERE l.id=NEW.source_ledger_id AND l.user_id=NEW.user_id
     AND l.order_item_id IS NEW.order_item_id
)
BEGIN SELECT RAISE(ABORT,'loyalty lot source owner or item mismatch'); END;
CREATE TRIGGER loyalty_lot_source_owner_update
BEFORE UPDATE OF user_id,source_ledger_id,order_item_id ON loyalty_lots
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_ledger l
   WHERE l.id=NEW.source_ledger_id AND l.user_id=NEW.user_id
     AND l.order_item_id IS NEW.order_item_id
)
BEGIN SELECT RAISE(ABORT,'loyalty lot source owner or item mismatch'); END;

CREATE TRIGGER loyalty_reservation_item_owner_insert
BEFORE INSERT ON loyalty_reservation_items
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_reservations r JOIN loyalty_lots l ON l.id=NEW.lot_id
   WHERE r.id=NEW.reservation_id AND r.user_id=l.user_id
)
BEGIN SELECT RAISE(ABORT,'loyalty reservation and lot owner mismatch'); END;
CREATE TRIGGER loyalty_reservation_item_owner_update
BEFORE UPDATE OF reservation_id,lot_id ON loyalty_reservation_items
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_reservations r JOIN loyalty_lots l ON l.id=NEW.lot_id
   WHERE r.id=NEW.reservation_id AND r.user_id=l.user_id
)
BEGIN SELECT RAISE(ABORT,'loyalty reservation and lot owner mismatch'); END;

CREATE TRIGGER loyalty_redemption_owner_insert
BEFORE INSERT ON loyalty_redemptions
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_reservations r JOIN orders o ON o.id=NEW.order_id
   WHERE r.id=NEW.reservation_id AND r.user_id=NEW.user_id
     AND o.buyer_id=NEW.user_id AND (r.order_id IS NULL OR r.order_id=NEW.order_id)
)
BEGIN SELECT RAISE(ABORT,'loyalty redemption owner or order mismatch'); END;
CREATE TRIGGER loyalty_redemption_owner_update
BEFORE UPDATE OF user_id,reservation_id,order_id ON loyalty_redemptions
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_reservations r JOIN orders o ON o.id=NEW.order_id
   WHERE r.id=NEW.reservation_id AND r.user_id=NEW.user_id
     AND o.buyer_id=NEW.user_id AND (r.order_id IS NULL OR r.order_id=NEW.order_id)
)
BEGIN SELECT RAISE(ABORT,'loyalty redemption owner or order mismatch'); END;

CREATE TRIGGER loyalty_redemption_item_owner_insert
BEFORE INSERT ON loyalty_redemption_items
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_redemptions r JOIN loyalty_lots l ON l.id=NEW.lot_id
   WHERE r.id=NEW.redemption_id AND r.user_id=l.user_id
)
BEGIN SELECT RAISE(ABORT,'loyalty redemption and lot owner mismatch'); END;
CREATE TRIGGER loyalty_redemption_item_owner_update
BEFORE UPDATE OF redemption_id,lot_id ON loyalty_redemption_items
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_redemptions r JOIN loyalty_lots l ON l.id=NEW.lot_id
   WHERE r.id=NEW.redemption_id AND r.user_id=l.user_id
)
BEGIN SELECT RAISE(ABORT,'loyalty redemption and lot owner mismatch'); END;

CREATE TRIGGER loyalty_order_allocation_lineage_insert
BEFORE INSERT ON loyalty_order_allocations
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_redemptions r
  JOIN orders o ON o.id=NEW.order_id AND o.buyer_id=r.user_id
  JOIN seller_orders so ON so.id=NEW.seller_order_id AND so.order_id=NEW.order_id
  JOIN order_items oi ON oi.id=NEW.order_item_id AND oi.seller_order_id=NEW.seller_order_id
  JOIN products p ON p.id=oi.product_id AND p.store_id=so.store_id
  WHERE r.id=NEW.redemption_id AND r.order_id=NEW.order_id
)
BEGIN SELECT RAISE(ABORT,'loyalty allocation order lineage mismatch'); END;
CREATE TRIGGER loyalty_order_allocation_lineage_update
BEFORE UPDATE OF redemption_id,order_id,seller_order_id,order_item_id ON loyalty_order_allocations
WHEN NOT EXISTS (
  SELECT 1 FROM loyalty_redemptions r
  JOIN orders o ON o.id=NEW.order_id AND o.buyer_id=r.user_id
  JOIN seller_orders so ON so.id=NEW.seller_order_id AND so.order_id=NEW.order_id
  JOIN order_items oi ON oi.id=NEW.order_item_id AND oi.seller_order_id=NEW.seller_order_id
  JOIN products p ON p.id=oi.product_id AND p.store_id=so.store_id
  WHERE r.id=NEW.redemption_id AND r.order_id=NEW.order_id
)
BEGIN SELECT RAISE(ABORT,'loyalty allocation order lineage mismatch'); END;

CREATE TRIGGER loyalty_return_adjustment_lineage_insert
BEFORE INSERT ON loyalty_return_adjustments
WHEN NOT EXISTS (
  SELECT 1 FROM return_requests rr
  JOIN order_items oi ON oi.id=NEW.order_item_id AND oi.id=rr.order_item_id
  JOIN seller_orders so ON so.id=oi.seller_order_id AND so.id=rr.seller_order_id
  JOIN orders o ON o.id=so.order_id AND o.buyer_id=NEW.user_id
  WHERE rr.id=NEW.return_request_id AND rr.buyer_id=NEW.user_id
)
BEGIN SELECT RAISE(ABORT,'loyalty return adjustment owner or item mismatch'); END;
CREATE TRIGGER loyalty_return_adjustment_lineage_update
BEFORE UPDATE OF user_id,return_request_id,order_item_id ON loyalty_return_adjustments
WHEN NOT EXISTS (
  SELECT 1 FROM return_requests rr
  JOIN order_items oi ON oi.id=NEW.order_item_id AND oi.id=rr.order_item_id
  JOIN seller_orders so ON so.id=oi.seller_order_id AND so.id=rr.seller_order_id
  JOIN orders o ON o.id=so.order_id AND o.buyer_id=NEW.user_id
  WHERE rr.id=NEW.return_request_id AND rr.buyer_id=NEW.user_id
)
BEGIN SELECT RAISE(ABORT,'loyalty return adjustment owner or item mismatch'); END;
