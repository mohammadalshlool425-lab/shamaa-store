-- Enforce cross-row ownership and order lineage for loyalty records.
-- RLS remains enabled/FORCED and no runtime policies or grants are introduced.
BEGIN;

CREATE OR REPLACE FUNCTION shamaa_app.guard_loyalty_relationships()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,shamaa_app
AS $$
BEGIN
  IF TG_TABLE_NAME='loyalty_lots' THEN
    IF NOT EXISTS (
      SELECT 1 FROM shamaa_app.loyalty_ledger l
       WHERE l.id=NEW.source_ledger_id AND l.user_id=NEW.user_id
         AND l.order_item_id IS NOT DISTINCT FROM NEW.order_item_id
    ) THEN
      RAISE EXCEPTION 'loyalty lot source owner or item mismatch' USING ERRCODE='23514';
    END IF;
  ELSIF TG_TABLE_NAME='loyalty_reservation_items' THEN
    IF NOT EXISTS (
      SELECT 1 FROM shamaa_app.loyalty_reservations r
      JOIN shamaa_app.loyalty_lots l ON l.id=NEW.lot_id
       WHERE r.id=NEW.reservation_id AND r.user_id=l.user_id
    ) THEN
      RAISE EXCEPTION 'loyalty reservation and lot owner mismatch' USING ERRCODE='23514';
    END IF;
  ELSIF TG_TABLE_NAME='loyalty_redemptions' THEN
    IF NOT EXISTS (
      SELECT 1 FROM shamaa_app.loyalty_reservations r
      JOIN shamaa_app.orders o ON o.id=NEW.order_id
       WHERE r.id=NEW.reservation_id AND r.user_id=NEW.user_id
         AND o.buyer_id=NEW.user_id AND (r.order_id IS NULL OR r.order_id=NEW.order_id)
    ) THEN
      RAISE EXCEPTION 'loyalty redemption owner or order mismatch' USING ERRCODE='23514';
    END IF;
  ELSIF TG_TABLE_NAME='loyalty_redemption_items' THEN
    IF NOT EXISTS (
      SELECT 1 FROM shamaa_app.loyalty_redemptions r
      JOIN shamaa_app.loyalty_lots l ON l.id=NEW.lot_id
       WHERE r.id=NEW.redemption_id AND r.user_id=l.user_id
    ) THEN
      RAISE EXCEPTION 'loyalty redemption and lot owner mismatch' USING ERRCODE='23514';
    END IF;
  ELSIF TG_TABLE_NAME='loyalty_order_allocations' THEN
    IF NOT EXISTS (
      SELECT 1 FROM shamaa_app.loyalty_redemptions r
      JOIN shamaa_app.orders o ON o.id=NEW.order_id AND o.buyer_id=r.user_id
      JOIN shamaa_app.seller_orders so ON so.id=NEW.seller_order_id AND so.order_id=NEW.order_id
      JOIN shamaa_app.order_items oi ON oi.id=NEW.order_item_id AND oi.seller_order_id=NEW.seller_order_id
      JOIN shamaa_app.products p ON p.id=oi.product_id AND p.store_id=so.store_id
       WHERE r.id=NEW.redemption_id AND r.order_id=NEW.order_id
    ) THEN
      RAISE EXCEPTION 'loyalty allocation order lineage mismatch' USING ERRCODE='23514';
    END IF;
  ELSIF TG_TABLE_NAME='loyalty_return_adjustments' THEN
    IF NOT EXISTS (
      SELECT 1 FROM shamaa_app.return_requests rr
      JOIN shamaa_app.order_items oi ON oi.id=NEW.order_item_id AND oi.id=rr.order_item_id
      JOIN shamaa_app.seller_orders so ON so.id=oi.seller_order_id AND so.id=rr.seller_order_id
      JOIN shamaa_app.orders o ON o.id=so.order_id AND o.buyer_id=NEW.user_id
       WHERE rr.id=NEW.return_request_id AND rr.buyer_id=NEW.user_id
    ) THEN
      RAISE EXCEPTION 'loyalty return adjustment owner or item mismatch' USING ERRCODE='23514';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER loyalty_lot_relationship_guard
BEFORE INSERT OR UPDATE OF user_id,source_ledger_id,order_item_id
ON shamaa_app.loyalty_lots FOR EACH ROW
EXECUTE FUNCTION shamaa_app.guard_loyalty_relationships();
CREATE TRIGGER loyalty_reservation_item_relationship_guard
BEFORE INSERT OR UPDATE OF reservation_id,lot_id
ON shamaa_app.loyalty_reservation_items FOR EACH ROW
EXECUTE FUNCTION shamaa_app.guard_loyalty_relationships();
CREATE TRIGGER loyalty_redemption_relationship_guard
BEFORE INSERT OR UPDATE OF user_id,reservation_id,order_id
ON shamaa_app.loyalty_redemptions FOR EACH ROW
EXECUTE FUNCTION shamaa_app.guard_loyalty_relationships();
CREATE TRIGGER loyalty_redemption_item_relationship_guard
BEFORE INSERT OR UPDATE OF redemption_id,lot_id
ON shamaa_app.loyalty_redemption_items FOR EACH ROW
EXECUTE FUNCTION shamaa_app.guard_loyalty_relationships();
CREATE TRIGGER loyalty_order_allocation_relationship_guard
BEFORE INSERT OR UPDATE OF redemption_id,order_id,seller_order_id,order_item_id
ON shamaa_app.loyalty_order_allocations FOR EACH ROW
EXECUTE FUNCTION shamaa_app.guard_loyalty_relationships();
CREATE TRIGGER loyalty_return_adjustment_relationship_guard
BEFORE INSERT OR UPDATE OF user_id,return_request_id,order_item_id
ON shamaa_app.loyalty_return_adjustments FOR EACH ROW
EXECUTE FUNCTION shamaa_app.guard_loyalty_relationships();

REVOKE ALL ON FUNCTION shamaa_app.guard_loyalty_relationships() FROM PUBLIC;
COMMIT;
