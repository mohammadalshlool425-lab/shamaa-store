-- Behavioral coverage for all six loyalty relationship guards.
-- Runs only in the disposable PostgreSQL 17 CI database; all fixtures are rolled back.
\\set ON_ERROR_STOP on

BEGIN;

INSERT INTO shamaa_app.users(name,email,password_hash,active,email_verified_at,created_at)
VALUES
 ('Loyalty guard buyer A','loyalty-guard-a@example.invalid','ci-only',TRUE,1,1),
 ('Loyalty guard buyer B','loyalty-guard-b@example.invalid','ci-only',TRUE,1,1),
 ('Loyalty guard seller A','loyalty-guard-seller-a@example.invalid','ci-only',TRUE,1,1),
 ('Loyalty guard seller B','loyalty-guard-seller-b@example.invalid','ci-only',TRUE,1,1);

INSERT INTO shamaa_app.stores(owner_id,slug,name_ar,name_en,city,status,created_at)
SELECT id,'loyalty-guard-store-a','متجر اختبار أ','Guard Store A','Irbid','active',1
FROM shamaa_app.users WHERE email='loyalty-guard-seller-a@example.invalid';
INSERT INTO shamaa_app.stores(owner_id,slug,name_ar,name_en,city,status,created_at)
SELECT id,'loyalty-guard-store-b','متجر اختبار ب','Guard Store B','Irbid','active',1
FROM shamaa_app.users WHERE email='loyalty-guard-seller-b@example.invalid';

INSERT INTO shamaa_app.products(store_id,category_id,title_ar,title_en,description_ar,description_en,
 price_fils,stock,sku,created_at,updated_at)
SELECT id,'electronics','منتج اختبار أ','Guard Product A','وصف اختبار طويل بما يكفي','Guard fixture description',
 1000,2,'LOYALTY-GUARD-A',1,1
FROM shamaa_app.stores WHERE slug='loyalty-guard-store-a';
INSERT INTO shamaa_app.products(store_id,category_id,title_ar,title_en,description_ar,description_en,
 price_fils,stock,sku,created_at,updated_at)
SELECT id,'electronics','منتج اختبار ب','Guard Product B','وصف اختبار طويل بما يكفي','Guard fixture description',
 1200,2,'LOYALTY-GUARD-B',1,1
FROM shamaa_app.stores WHERE slug='loyalty-guard-store-b';

INSERT INTO shamaa_app.orders(number,buyer_id,idempotency_key,request_hash,recipient,phone,city,address,
 subtotal_fils,shipping_fils,total_fils,created_at)
SELECT 'LOYALTY-GUARD-ORDER-A',id,'loyalty-guard-order-a','fixture-a','Buyer A','0790000001','Irbid','Fixture address A',
 1000,0,1000,1 FROM shamaa_app.users WHERE email='loyalty-guard-a@example.invalid';
INSERT INTO shamaa_app.orders(number,buyer_id,idempotency_key,request_hash,recipient,phone,city,address,
 subtotal_fils,shipping_fils,total_fils,created_at)
SELECT 'LOYALTY-GUARD-ORDER-B',id,'loyalty-guard-order-b','fixture-b','Buyer B','0790000002','Irbid','Fixture address B',
 1200,0,1200,1 FROM shamaa_app.users WHERE email='loyalty-guard-b@example.invalid';

INSERT INTO shamaa_app.seller_orders(order_id,store_id,status,subtotal_fils,shipping_fils,commission_fils,net_fils,updated_at)
SELECT o.id,s.id,'delivered',1000,0,50,950,1
FROM shamaa_app.orders o CROSS JOIN shamaa_app.stores s
WHERE o.number='LOYALTY-GUARD-ORDER-A' AND s.slug='loyalty-guard-store-a';
INSERT INTO shamaa_app.seller_orders(order_id,store_id,status,subtotal_fils,shipping_fils,commission_fils,net_fils,updated_at)
SELECT o.id,s.id,'delivered',1200,0,60,1140,1
FROM shamaa_app.orders o CROSS JOIN shamaa_app.stores s
WHERE o.number='LOYALTY-GUARD-ORDER-B' AND s.slug='loyalty-guard-store-b';

INSERT INTO shamaa_app.order_items(seller_order_id,product_id,title_ar,title_en,unit_price_fils,quantity,
 commission_bps,commission_fils,image_url)
SELECT so.id,p.id,p.title_ar,p.title_en,p.price_fils,1,500,50,'https://example.invalid/a.png'
FROM shamaa_app.seller_orders so JOIN shamaa_app.products p ON p.sku='LOYALTY-GUARD-A'
JOIN shamaa_app.orders o ON o.id=so.order_id WHERE o.number='LOYALTY-GUARD-ORDER-A';
INSERT INTO shamaa_app.order_items(seller_order_id,product_id,title_ar,title_en,unit_price_fils,quantity,
 commission_bps,commission_fils,image_url)
SELECT so.id,p.id,p.title_ar,p.title_en,p.price_fils,1,500,60,'https://example.invalid/b.png'
FROM shamaa_app.seller_orders so JOIN shamaa_app.products p ON p.sku='LOYALTY-GUARD-B'
JOIN shamaa_app.orders o ON o.id=so.order_id WHERE o.number='LOYALTY-GUARD-ORDER-B';

-- Return-request guard prerequisites: delivered event, verified active buyer, active seller.
INSERT INTO shamaa_app.order_events(seller_order_id,actor_id,from_status,to_status,note,created_at)
SELECT so.id,u.id,'shipped','delivered','CI fixture delivery',1000
FROM shamaa_app.seller_orders so
JOIN shamaa_app.orders o ON o.id=so.order_id
JOIN shamaa_app.users u ON u.email='loyalty-guard-seller-a@example.invalid'
WHERE o.number='LOYALTY-GUARD-ORDER-A';

INSERT INTO shamaa_app.return_requests(order_item_id,seller_order_id,buyer_id,seller_id,quantity,reason,
 description,status,requested_at,response_due_at,updated_at)
SELECT oi.id,so.id,buyer.id,seller.id,1,'other','A sufficiently long CI-only return description.','requested',2000,3000,2000
FROM shamaa_app.order_items oi
JOIN shamaa_app.seller_orders so ON so.id=oi.seller_order_id
JOIN shamaa_app.orders o ON o.id=so.order_id
JOIN shamaa_app.users buyer ON buyer.id=o.buyer_id
JOIN shamaa_app.stores st ON st.id=so.store_id
JOIN shamaa_app.users seller ON seller.id=st.owner_id
WHERE o.number='LOYALTY-GUARD-ORDER-A';

INSERT INTO shamaa_app.loyalty_ledger(user_id,entry_type,points_delta,reference_type,reference_id,
 order_item_id,idempotency_key,policy_version,created_at)
SELECT u.id,'award_pending',600,'order_item',oi.id::text,oi.id,
 'loyalty-guard-ledger-a',1,10
FROM shamaa_app.users u CROSS JOIN shamaa_app.order_items oi
JOIN shamaa_app.seller_orders so ON so.id=oi.seller_order_id
JOIN shamaa_app.orders o ON o.id=so.order_id
WHERE u.email='loyalty-guard-a@example.invalid' AND o.number='LOYALTY-GUARD-ORDER-A';
INSERT INTO shamaa_app.loyalty_ledger(user_id,entry_type,points_delta,reference_type,reference_id,
 order_item_id,idempotency_key,policy_version,created_at)
SELECT u.id,'award_pending',600,'order_item',oi.id::text,oi.id,
 'loyalty-guard-ledger-b',1,10
FROM shamaa_app.users u CROSS JOIN shamaa_app.order_items oi
JOIN shamaa_app.seller_orders so ON so.id=oi.seller_order_id
JOIN shamaa_app.orders o ON o.id=so.order_id
WHERE u.email='loyalty-guard-b@example.invalid' AND o.number='LOYALTY-GUARD-ORDER-B';

-- 1. A lot must reference a ledger entry for the same owner and order item.
INSERT INTO shamaa_app.loyalty_lots(user_id,source_ledger_id,order_item_id,awarded_points,remaining_points,
 status,available_at,expires_at,policy_version,created_at)
SELECT u.id,l.id,l.order_item_id,600,600,'available',10,999999,1,10
FROM shamaa_app.users u JOIN shamaa_app.loyalty_ledger l ON l.id IS NOT NULL
WHERE u.email='loyalty-guard-a@example.invalid' AND l.id=(SELECT id FROM shamaa_app.loyalty_ledger WHERE idempotency_key='loyalty-guard-ledger-a');
DO $$
DECLARE rejected boolean := false;
BEGIN
  BEGIN
    INSERT INTO shamaa_app.loyalty_lots(user_id,source_ledger_id,order_item_id,awarded_points,remaining_points,
      status,available_at,expires_at,policy_version,created_at)
    SELECT u.id,l.id,l.order_item_id,600,600,'available',10,999999,1,10
    FROM shamaa_app.users u CROSS JOIN shamaa_app.loyalty_ledger l
    WHERE u.email='loyalty-guard-b@example.invalid' AND l.idempotency_key='loyalty-guard-ledger-a';
  EXCEPTION WHEN check_violation THEN rejected := true;
  END;
  IF NOT rejected THEN RAISE EXCEPTION 'lot guard accepted a foreign ledger source'; END IF;
END $$;

INSERT INTO shamaa_app.loyalty_lots(user_id,source_ledger_id,order_item_id,awarded_points,remaining_points,
 status,available_at,expires_at,policy_version,created_at)
SELECT u.id,l.id,l.order_item_id,600,600,'available',10,999999,1,10
FROM shamaa_app.users u JOIN shamaa_app.loyalty_ledger l ON l.idempotency_key='loyalty-guard-ledger-b'
WHERE u.email='loyalty-guard-b@example.invalid';

INSERT INTO shamaa_app.loyalty_reservations(user_id,order_id,points,status,idempotency_key,created_at,expires_at)
SELECT u.id,o.id,500,'active','loyalty-guard-reservation-a',10,999999
FROM shamaa_app.users u JOIN shamaa_app.orders o ON o.number='LOYALTY-GUARD-ORDER-A'
WHERE u.email='loyalty-guard-a@example.invalid';
INSERT INTO shamaa_app.loyalty_reservations(user_id,order_id,points,status,idempotency_key,created_at,expires_at)
SELECT u.id,o.id,500,'active','loyalty-guard-reservation-b',10,999999
FROM shamaa_app.users u JOIN shamaa_app.orders o ON o.number='LOYALTY-GUARD-ORDER-B'
WHERE u.email='loyalty-guard-b@example.invalid';

-- 2. A reservation item cannot consume another user's lot.
DO $$
DECLARE rejected boolean := false;
BEGIN
  BEGIN
    INSERT INTO shamaa_app.loyalty_reservation_items(reservation_id,lot_id,points)
    SELECT r.id,l.id,500 FROM shamaa_app.loyalty_reservations r
    CROSS JOIN shamaa_app.loyalty_lots l
    WHERE r.idempotency_key='loyalty-guard-reservation-b'
      AND l.source_ledger_id=(SELECT id FROM shamaa_app.loyalty_ledger WHERE idempotency_key='loyalty-guard-ledger-a');
  EXCEPTION WHEN check_violation THEN rejected := true;
  END;
  IF NOT rejected THEN RAISE EXCEPTION 'reservation-item guard accepted a foreign lot'; END IF;
END $$;
INSERT INTO shamaa_app.loyalty_reservation_items(reservation_id,lot_id,points)
SELECT r.id,l.id,500 FROM shamaa_app.loyalty_reservations r
JOIN shamaa_app.loyalty_lots l ON l.source_ledger_id=(SELECT id FROM shamaa_app.loyalty_ledger WHERE idempotency_key='loyalty-guard-ledger-a')
WHERE r.idempotency_key='loyalty-guard-reservation-a';

-- 3. A redemption must match its reservation owner and order buyer.
DO $$
DECLARE rejected boolean := false;
BEGIN
  BEGIN
    INSERT INTO shamaa_app.loyalty_redemptions(user_id,reservation_id,order_id,points,discount_fils,status,
      idempotency_key,policy_version,created_at)
    SELECT u.id,r.id,o.id,500,100,'confirmed','loyalty-guard-redemption-invalid',1,20
    FROM shamaa_app.users u
    JOIN shamaa_app.loyalty_reservations r ON r.idempotency_key='loyalty-guard-reservation-a'
    JOIN shamaa_app.orders o ON o.number='LOYALTY-GUARD-ORDER-B'
    WHERE u.email='loyalty-guard-a@example.invalid';
  EXCEPTION WHEN check_violation THEN rejected := true;
  END;
  IF NOT rejected THEN RAISE EXCEPTION 'redemption guard accepted a mismatched order buyer'; END IF;
END $$;
INSERT INTO shamaa_app.loyalty_redemptions(user_id,reservation_id,order_id,points,discount_fils,status,
 idempotency_key,policy_version,created_at)
SELECT u.id,r.id,o.id,500,100,'confirmed','loyalty-guard-redemption-a',1,20
FROM shamaa_app.users u
JOIN shamaa_app.loyalty_reservations r ON r.idempotency_key='loyalty-guard-reservation-a'
JOIN shamaa_app.orders o ON o.number='LOYALTY-GUARD-ORDER-A'
WHERE u.email='loyalty-guard-a@example.invalid';

-- 4. A redemption item cannot consume a lot owned by another user.
DO $$
DECLARE rejected boolean := false;
BEGIN
  BEGIN
    INSERT INTO shamaa_app.loyalty_redemption_items(redemption_id,lot_id,points)
    SELECT r.id,l.id,500 FROM shamaa_app.loyalty_redemptions r
    CROSS JOIN shamaa_app.loyalty_lots l
    WHERE r.idempotency_key='loyalty-guard-redemption-a'
      AND l.source_ledger_id=(SELECT id FROM shamaa_app.loyalty_ledger WHERE idempotency_key='loyalty-guard-ledger-b');
  EXCEPTION WHEN check_violation THEN rejected := true;
  END;
  IF NOT rejected THEN RAISE EXCEPTION 'redemption-item guard accepted a foreign lot'; END IF;
END $$;
INSERT INTO shamaa_app.loyalty_redemption_items(redemption_id,lot_id,points)
SELECT r.id,l.id,500 FROM shamaa_app.loyalty_redemptions r
JOIN shamaa_app.loyalty_lots l ON l.source_ledger_id=(SELECT id FROM shamaa_app.loyalty_ledger WHERE idempotency_key='loyalty-guard-ledger-a')
WHERE r.idempotency_key='loyalty-guard-redemption-a';

-- 5. An allocation must follow redemption -> order -> seller order -> item -> store.
DO $$
DECLARE rejected boolean := false;
BEGIN
  BEGIN
    INSERT INTO shamaa_app.loyalty_order_allocations(redemption_id,order_id,seller_order_id,order_item_id,discount_fils)
    SELECT r.id,o.id,so.id,oi.id,100
    FROM shamaa_app.loyalty_redemptions r
    JOIN shamaa_app.orders o ON o.number='LOYALTY-GUARD-ORDER-B'
    JOIN shamaa_app.seller_orders so ON so.order_id=o.id
    JOIN shamaa_app.order_items oi ON oi.seller_order_id=so.id
    WHERE r.idempotency_key='loyalty-guard-redemption-a';
  EXCEPTION WHEN check_violation THEN rejected := true;
  END;
  IF NOT rejected THEN RAISE EXCEPTION 'allocation guard accepted an unrelated order lineage'; END IF;
END $$;
INSERT INTO shamaa_app.loyalty_order_allocations(redemption_id,order_id,seller_order_id,order_item_id,discount_fils)
SELECT r.id,o.id,so.id,oi.id,100
FROM shamaa_app.loyalty_redemptions r
JOIN shamaa_app.orders o ON o.number='LOYALTY-GUARD-ORDER-A'
JOIN shamaa_app.seller_orders so ON so.order_id=o.id
JOIN shamaa_app.order_items oi ON oi.seller_order_id=so.id
WHERE r.idempotency_key='loyalty-guard-redemption-a';

-- 6. A return adjustment must match the return buyer and purchased item lineage.
DO $$
DECLARE rejected boolean := false;
BEGIN
  BEGIN
    INSERT INTO shamaa_app.loyalty_return_adjustments(user_id,return_request_id,order_item_id,
      points_reversed,discount_reversed_fils,idempotency_key,created_at)
    SELECT u.id,rr.id,rr.order_item_id,100,0,'loyalty-guard-return-invalid',30
    FROM shamaa_app.users u CROSS JOIN shamaa_app.return_requests rr
    WHERE u.email='loyalty-guard-b@example.invalid';
  EXCEPTION WHEN check_violation THEN rejected := true;
  END;
  IF NOT rejected THEN RAISE EXCEPTION 'return-adjustment guard accepted a foreign buyer'; END IF;
END $$;
INSERT INTO shamaa_app.loyalty_return_adjustments(user_id,return_request_id,order_item_id,
 points_reversed,discount_reversed_fils,idempotency_key,created_at)
SELECT u.id,rr.id,rr.order_item_id,100,0,'loyalty-guard-return-valid',30
FROM shamaa_app.users u CROSS JOIN shamaa_app.return_requests rr
WHERE u.email='loyalty-guard-a@example.invalid';

ROLLBACK;
SELECT 'SHAM''A loyalty relationship behavior contract: PASS' AS result;
