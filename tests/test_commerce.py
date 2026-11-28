from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import secrets
import json
import pytest
from server.commerce import commission
from conftest import png_bytes


def create_order(market):
    f=market['factory'];buyer=market['buyer']
    f.cart(buyer,market['p'],2);quote=f.cart(buyer,market['q'],1)
    response,key,body=f.checkout(buyer,quote)
    assert response.status_code==201,response.text
    return response.json()['order'],key,body


def test_multivendor_atomic_order_money_inventory_and_commission(market):
    f=market['factory'];order,_,_=create_order(market)
    assert len(order['shipments'])==2
    assert order['subtotal_fils']==1555*2+10001
    assert order['shipping_fils']==2500+3500
    assert order['total_fils']==19111
    assert order['payment_method']=='cod'
    with f.db.read() as c:
        assert c.execute('SELECT stock FROM products WHERE id=?',(market['p']['id'],)).fetchone()[0]==6
        assert c.execute('SELECT stock FROM products WHERE id=?',(market['q']['id'],)).fetchone()[0]==4
        assert c.execute('SELECT COUNT(*) FROM carts').fetchone()[0]==0
        assert c.execute("SELECT COUNT(*) FROM inventory_movements WHERE reason='sale'").fetchone()[0]==2
        assert c.execute('SELECT COUNT(*) FROM ledger').fetchone()[0]==0
    for s in order['shipments']:
        assert s['commission_fils']==sum(commission(i['unit_price_fils']*i['quantity'],500) for i in s['items'])
        assert s['net_fils']==s['subtotal_fils']+s['shipping_fils']-s['commission_fils']


def test_retries_return_same_order_after_cart_cleared(market):
    order,key,body=create_order(market);client=market['buyer']['client']
    for _ in range(3):
        r=client.post('/api/orders',json=body,headers={'Idempotency-Key':key})
        assert r.status_code==200 and r.json()['order']['id']==order['id'] and r.json()['replayed']
    body['phone']='0781234567'
    r=client.post('/api/orders',json=body,headers={'Idempotency-Key':key})
    assert r.status_code==409 and r.json()['code']=='idempotency'
    assert client.get('/api/order-attempts/'+key).json()['order']['id']==order['id']


def test_order_key_and_data_not_accessible_to_other_buyer(market):
    order,key,_=create_order(market);other=market['factory'].user()['client']
    assert other.get('/api/orders/'+str(order['id'])).status_code==404
    assert other.get('/api/order-attempts/'+key).status_code==404
    s=order['shipments'][0]
    assert other.post(f'/api/orders/{order["id"]}/shipments/{s["id"]}/cancel').status_code==404
    assert other.get('/api/orders').json()['orders']==[]


def test_seller_only_sees_own_shipment(market):
    order,_,_=create_order(market)
    for seller,product,foreign in [(market['a'],market['p'],market['q']),(market['b'],market['q'],market['p'])]:
        shipments=seller['client'].get('/api/seller/orders').json()['orders']
        assert len(shipments)==1
        assert [p['product_id'] for p in shipments[0]['items']]==[product['id']]
        assert str(foreign['id']) not in [str(p['product_id']) for p in shipments[0]['items']]
        assert 'buyer_id' not in shipments[0]['order']
        assert 'phone' in shipments[0]['order']  # necessary to fulfil just this shipment
    b_sub=next(s for s in order['shipments'] if s['store_id']==market['b']['store_id'])
    r=market['a']['client'].patch(f'/api/seller/orders/{b_sub["id"]}/status',json={'status':'confirmed','expected_status':'new'})
    assert r.status_code==404


def test_seller_ledger_is_store_scoped_and_exposes_commission_snapshot(market):
    order,_,_=create_order(market)
    shipment=next(s for s in order['shipments'] if s['store_id']==market['a']['store_id'])
    seller_a=market['a']['client']
    seller_b=market['b']['client']
    assert seller_a.get('/api/seller/ledger').json()['entries']==[]
    assert seller_b.get('/api/seller/ledger').json()['entries']==[]
    previous='new'
    for status in ('confirmed','preparing','shipped','delivered'):
        response=seller_a.patch(
            f'/api/seller/orders/{shipment["id"]}/status',
            json={'status':status,'expected_status':previous},
        )
        assert response.status_code==200,response.text
        previous=status
    ledger=seller_a.get('/api/seller/ledger').json()
    assert len(ledger['entries'])==1
    entry=ledger['entries'][0]
    assert entry['store_id']==market['a']['store_id']
    assert entry['source']=='cod_delivery'
    assert entry['reference_type']=='seller_order'
    assert entry['reference_id']==shipment['id']
    assert entry['amount_fils']==shipment['commission_fils']
    with market['factory'].db.read() as c:
        expected_snapshot = [
            dict(row) for row in c.execute(
                '''SELECT id AS order_item_id,product_id,title_ar,title_en,quantity,
                          unit_price_fils,commission_bps,commission_fils
                     FROM order_items WHERE seller_order_id=? ORDER BY id''',
                (shipment['id'],),
            ).fetchall()
        ]
    expected_basis = sum(item['unit_price_fils'] * item['quantity'] for item in expected_snapshot)
    assert entry['basis_fils'] == expected_basis
    assert entry['commission_snapshot'] == expected_snapshot
    assert ledger['commission_due_fils']==entry['amount_fils']
    assert seller_b.get('/api/seller/ledger').json()=={'entries':[],'commission_due_fils':0}
    assert not {'withdrawable_balance_fils','cash_collected_fils','payout_fils'} & set(ledger)


@pytest.mark.parametrize('change',['price','shipping','stock'])
def test_stale_quote_rolls_back_everything(market,change):
    f=market['factory'];buyer=market['buyer'];quote=f.cart(buyer,market['p'],2)
    with f.db.transaction() as c:
        if change=='price':c.execute('UPDATE products SET price_fils=price_fils+100 WHERE id=?',(market['p']['id'],))
        if change=='shipping':c.execute('UPDATE stores SET shipping_fils=shipping_fils+500 WHERE id=?',(market['a']['store_id'],))
        if change=='stock':c.execute('UPDATE products SET stock=1 WHERE id=?',(market['p']['id'],))
    r,_,_=f.checkout(buyer,quote)
    assert r.status_code==409
    with f.db.read() as c:
        assert c.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0
        assert c.execute('SELECT COUNT(*) FROM carts').fetchone()[0]==1
        assert c.execute("SELECT COUNT(*) FROM inventory_movements WHERE reason='sale'").fetchone()[0]==0


def test_unavailable_second_store_does_not_consume_first_stock(market):
    f=market['factory'];f.cart(market['buyer'],market['p'],2);quote=f.cart(market['buyer'],market['q'],1)
    with f.db.transaction() as c:c.execute("UPDATE stores SET status='suspended' WHERE id=?",(market['b']['store_id'],))
    r,_,_=f.checkout(market['buyer'],quote);assert r.status_code==409
    with f.db.read() as c:assert c.execute('SELECT stock FROM products WHERE id=?',(market['p']['id'],)).fetchone()[0]==8


def test_last_piece_concurrent_buyers_cannot_oversell(factory):
    seller=factory.seller();p=factory.product(seller,stock=1)
    buyers=[factory.user(),factory.user()]
    quotes=[factory.cart(b,p) for b in buyers]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda args:factory.checkout(*args)[0],zip(buyers,quotes)))
    assert sorted(r.status_code for r in results)==[201,409]
    with factory.db.read() as c:
        assert c.execute('SELECT stock FROM products WHERE id=?',(p['id'],)).fetchone()[0]==0
        assert c.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==1
        assert c.execute("SELECT COUNT(*) FROM inventory_movements WHERE reason='sale'").fetchone()[0]==1


def test_simultaneous_retries_create_exactly_one_order(factory):
    seller=factory.seller();p=factory.product(seller,stock=5);buyer=factory.user()
    quote=factory.cart(buyer,p)
    key=secrets.token_urlsafe(24)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:factory.checkout(buyer,quote,key)[0],range(4)))
    assert sorted(r.status_code for r in results)==[200,200,200,201]
    assert len({r.json()['order']['id'] for r in results})==1
    with factory.db.read() as c:assert c.execute('SELECT stock FROM products WHERE id=?',(p['id'],)).fetchone()[0]==4


def test_cancel_restores_stock_exactly_once_and_only_one_shipment(market):
    order,_,_=create_order(market);client=market['buyer']['client'];s=next(s for s in order['shipments'] if s['store_id']==market['a']['store_id'])
    path=f'/api/orders/{order["id"]}/shipments/{s["id"]}/cancel'
    r=client.post(path);assert r.status_code==200
    assert r.json()['order']['live_total_fils']==10001+3500
    assert client.post(path).status_code==409
    with market['factory'].db.read() as c:
        assert c.execute('SELECT stock FROM products WHERE id=?',(market['p']['id'],)).fetchone()[0]==8
        assert c.execute('SELECT stock FROM products WHERE id=?',(market['q']['id'],)).fetchone()[0]==4
        assert c.execute("SELECT COUNT(*) FROM inventory_movements WHERE reason='cancel'").fetchone()[0]==1


def test_status_machine_delivery_ledger_and_no_postdelivery_cancel(market):
    order,_,_=create_order(market);s=next(s for s in order['shipments'] if s['store_id']==market['a']['store_id']);client=market['a']['client']
    path=f'/api/seller/orders/{s["id"]}/status'
    assert client.patch(path,json={'status':'delivered','expected_status':'new'}).status_code==409
    previous='new'
    for new in ['confirmed','preparing','shipped','delivered']:
        r=client.patch(path,json={'status':new,'expected_status':previous,'note':'Recorded update'})
        assert r.status_code==200,r.text;previous=new
    assert client.patch(path,json={'status':'delivered','expected_status':'shipped'}).status_code==409
    assert client.patch(path,json={'status':'cancelled','expected_status':'delivered'}).status_code==409
    assert market['buyer']['client'].post(f'/api/orders/{order["id"]}/shipments/{s["id"]}/cancel').status_code==409
    with market['factory'].db.read() as c:
        entries=c.execute('SELECT * FROM ledger WHERE seller_order_id=?',(s['id'],)).fetchall()
        assert len(entries)==1 and entries[0]['amount_fils']==s['commission_fils']
        assert entries[0]['kind']=='cod_commission_due'
        assert entries[0]['source']=='cod_delivery'
        assert entries[0]['reference_type']=='seller_order'
        assert entries[0]['reference_id']==s['id']
        assert entries[0]['basis_fils']==sum(item['unit_price_fils']*item['quantity'] for item in s['items'])
        snapshot=json.loads(entries[0]['snapshot_json'])
        assert snapshot[0]['commission_bps']==s['items'][0]['commission_bps']
        with pytest.raises(Exception,match='delivered shipment snapshot'):
            c.execute(
                """INSERT INTO ledger(
                       seller_order_id,store_id,kind,amount_fils,source,reference_type,
                       reference_id,basis_fils,snapshot_json,created_at
                   ) VALUES(?,?,'cod_commission_due',?,'cod_delivery','seller_order',?,?,?,?)""",
                (s['id'],s['store_id'],s['commission_fils'],s['id'],
                 sum(item['unit_price_fils']*item['quantity'] for item in s['items']),
                 '[]',1),
            )
        assert snapshot[0]['commission_fils']==s['items'][0]['commission_fils']
        assert c.execute('SELECT COUNT(*) FROM order_events WHERE seller_order_id=?',(s['id'],)).fetchone()[0]==5


def test_stale_seller_edit_cannot_overwrite_sold_inventory(market):
    f=market['factory'];f.cart(market['buyer'],market['p'],2)
    r,_,_=f.checkout(market['buyer']);assert r.status_code==201
    r=market['a']['client'].patch('/api/seller/products/'+str(market['p']['id'])+'/stock',json={'stock':100,'expected_version':market['p']['version']})
    assert r.status_code==409
    with f.db.read() as c:assert c.execute('SELECT stock FROM products WHERE id=?',(market['p']['id'],)).fetchone()[0]==6


def test_commission_precedence_and_snapshot(market):
    f=market['factory']
    with f.db.transaction() as c:
        c.execute("UPDATE categories SET commission_bps=800 WHERE id='home'")
        c.execute('UPDATE stores SET commission_bps=1200 WHERE id=?',(market['a']['store_id'],))
    f.cart(market['buyer'],market['p'],3);r,_,_=f.checkout(market['buyer']);assert r.status_code==201
    s=r.json()['order']['shipments'][0];assert s['commission_fils']==560
    assert s['items'][0]['commission_bps']==1200
    with f.db.transaction() as c:c.execute('UPDATE stores SET commission_bps=3000 WHERE id=?',(market['a']['store_id'],))
    existing=market['buyer']['client'].get('/api/orders').json()['orders'][0]['shipments'][0]
    assert existing['commission_fils']==560
    # Category fallback, then global fallback.
    with f.db.transaction() as c:c.execute('UPDATE stores SET commission_bps=NULL WHERE id=?',(market['a']['store_id'],))
    f.cart(market['buyer'],market['p']);r,_,_=f.checkout(market['buyer']);assert r.json()['order']['shipments'][0]['items'][0]['commission_bps']==800
    with f.db.transaction() as c:c.execute("UPDATE categories SET commission_bps=NULL WHERE id='home'")
    f.cart(market['buyer'],market['p']);r,_,_=f.checkout(market['buyer']);assert r.json()['order']['shipments'][0]['items'][0]['commission_bps']==500


@pytest.mark.parametrize('amount,bps,expected',[(1,5000,1),(1001,500,50),(4665,1200,560),(100000,0,0),(100000,5000,50000)])
def test_integer_round_half_up(amount,bps,expected):
    assert commission(amount,bps)==expected


def test_cart_ownership_and_input_validation(market):
    f=market['factory'];assert market['a']['client'].put('/api/cart',json={'product_id':market['p']['id'],'quantity':1}).status_code==409
    client=market['buyer']['client']
    for quantity in [-1,100,1.5,True]:assert client.put('/api/cart',json={'product_id':market['p']['id'],'quantity':quantity}).status_code==422
    f.cart(market['buyer'],market['p'])
    other=f.user()['client'];assert other.get('/api/cart').json()['quantity']==0
    assert client.put('/api/cart',json={'product_id':market['p']['id'],'quantity':0}).json()['quantity']==0

def test_used_item_condition_is_required_public_and_snapshotted_in_order(factory):
    seller = factory.seller()
    upload = seller["client"].post(
        "/api/seller/media",
        files={"file": ("used-item.png", png_bytes(), "image/png")},
    )
    assert upload.status_code == 201

    body = {
        "category_id": "home",
        "title_ar": "كرسي خشبي مستعمل",
        "title_en": "Used wooden chair",
        "description_ar": "كرسي مستعمل بحالة جيدة مع آثار استخدام بسيطة.",
        "description_en": "A used chair in good condition with minor signs of wear.",
        "price_fils": 18000,
        "stock": 1,
        "sku": "USED-CHAIR-01",
        "media_id": upload.json()["id"],
        "condition": "used",
    }
    missing_note = seller["client"].post("/api/seller/products", json=body)
    assert missing_note.status_code == 422

    body["condition_note"] = "خدوش بسيطة على الأرجل، والهيكل ثابت وسليم."
    created = seller["client"].post("/api/seller/products", json=body)
    assert created.status_code == 201, created.text
    product = created.json()["product"]
    assert product["condition"] == "used"
    assert product["condition_note"] == body["condition_note"]

    with factory.db.transaction() as connection:
        connection.execute("UPDATE products SET status='active' WHERE id=?", (product["id"],))

    public = factory.client().get(f"/api/products/{product['id']}")
    assert public.status_code == 200
    assert public.json()["product"]["condition"] == "used"
    assert public.json()["product"]["condition_note"] == body["condition_note"]

    buyer = factory.user()
    quote = factory.cart(buyer, product)
    result, _, _ = factory.checkout(buyer, quote)
    assert result.status_code == 201, result.text
    order_item = result.json()["order"]["shipments"][0]["items"][0]
    assert order_item["condition"] == "used"
    assert order_item["condition_note"] == body["condition_note"]

    with factory.db.transaction() as connection:
        connection.execute(
            "UPDATE products SET condition_note=? WHERE id=?",
            ("وصف إعلان لاحق مختلف بعد البيع.", product["id"]),
        )
    orders = buyer["client"].get("/api/orders")
    assert orders.status_code == 200
    saved_item = orders.json()["orders"][0]["shipments"][0]["items"][0]
    assert saved_item["condition"] == "used"
    assert saved_item["condition_note"] == body["condition_note"]


def test_new_product_rejects_used_condition_note(factory):
    seller = factory.seller()
    product = factory.product(seller)
    payload = {
        key: product[key]
        for key in (
            "category_id", "title_ar", "title_en", "description_ar", "description_en",
            "price_fils", "stock", "sku", "media_id",
        )
    }
    payload["sku"] = "NEW-WITH-NOTE"
    payload["condition_note"] = "هذه الملاحظة لا تخص منتجًا جديدًا."
    response = seller["client"].post("/api/seller/products", json=payload)
    assert response.status_code == 422

def test_product_gallery_order_ownership_public_visibility_and_version(factory):
    seller = factory.seller()
    product = factory.product(seller)
    first_extra = seller["client"].post(
        "/api/seller/media",
        files={"file": ("extra-one.png", png_bytes("red"), "image/png")},
    )
    second_extra = seller["client"].post(
        "/api/seller/media",
        files={"file": ("extra-two.png", png_bytes("blue"), "image/png")},
    )
    assert first_extra.status_code == second_extra.status_code == 201
    first_id, second_id = first_extra.json()["id"], second_extra.json()["id"]
    primary_id = product["media_id"]

    anonymous = factory.client()
    # Uploaded but unattached seller media is private.
    assert anonymous.get(f"/media/{first_id}/480.webp").status_code == 404

    gallery = seller["client"].get(f"/api/seller/products/{product['id']}/images")
    assert gallery.status_code == 200
    assert gallery.json()["media_ids"] == [primary_id]

    body = {
        "media_ids": [primary_id, first_id, second_id],
        "expected_version": product["version"],
    }
    updated = seller["client"].put(f"/api/seller/products/{product['id']}/images", json=body)
    assert updated.status_code == 200, updated.text
    assert updated.json()["media_ids"] == body["media_ids"]

    stale = seller["client"].put(f"/api/seller/products/{product['id']}/images", json=body)
    assert stale.status_code == 409

    duplicate = seller["client"].put(
        f"/api/seller/products/{product['id']}/images",
        json={"media_ids": [primary_id, primary_id], "expected_version": updated.json()["version"]},
    )
    assert duplicate.status_code == 422

    with factory.db.transaction() as connection:
        connection.execute("UPDATE products SET status='active' WHERE id=?", (product["id"],))
    public = anonymous.get(f"/api/products/{product['id']}")
    assert public.status_code == 200
    assert [image["media_id"] for image in public.json()["images"]] == body["media_ids"]
    for media_id in body["media_ids"]:
        assert anonymous.get(f"/media/{media_id}/480.webp").status_code == 200

    other_seller = factory.seller()
    other_product = factory.product(other_seller)
    cross_store = other_seller["client"].put(
        f"/api/seller/products/{product['id']}/images",
        json={"media_ids": [other_product["media_id"]], "expected_version": updated.json()["version"]},
    )
    assert cross_store.status_code == 404
    # Read endpoints must apply the same store ownership boundary as mutations.
    assert other_seller["client"].get(
        f"/api/seller/products/{product['id']}/images"
    ).status_code == 404
    assert other_seller["client"].get(
        f"/api/seller/products/{product['id']}/variants"
    ).status_code == 404

    # These seller-only read APIs must not expose private product metadata
    # to anonymous users or ordinary buyer accounts.
    for endpoint in ("images", "variants"):
        path = f"/api/seller/products/{product['id']}/{endpoint}"
        assert anonymous.get(path).status_code == 401
    buyer = factory.user()
    for endpoint in ("images", "variants"):
        path = f"/api/seller/products/{product['id']}/{endpoint}"
        assert buyer["client"].get(path).status_code == 403

    # Updating a published gallery forces moderation again; the media stops being public.
    current = seller["client"].get(f"/api/seller/products/{product['id']}/images").json()
    version = updated.json()["version"]
    revised = seller["client"].put(
        f"/api/seller/products/{product['id']}/images",
        json={"media_ids": [primary_id, second_id], "expected_version": version},
    )
    assert revised.status_code == 200
    assert anonymous.get(f"/api/products/{product['id']}").status_code == 404
    assert anonymous.get(f"/media/{second_id}/480.webp").status_code == 404
    assert current["media_ids"] == body["media_ids"]


def test_product_gallery_rejects_another_sellers_media(factory):
    seller = factory.seller()
    product = factory.product(seller)
    another = factory.seller()
    upload = another["client"].post(
        "/api/seller/media",
        files={"file": ("other-owner.png", png_bytes("blue"), "image/png")},
    )
    assert upload.status_code == 201
    response = seller["client"].put(
        f"/api/seller/products/{product['id']}/images",
        json={"media_ids": [product["media_id"], upload.json()["id"]],
              "expected_version": product["version"]},
    )
    assert response.status_code == 403

def test_product_variants_have_independent_sku_price_stock_cart_and_cancel(factory):
    seller = factory.seller()
    product = factory.product(seller, stock=7, price=20000)
    payload = {
        "expected_version": product["version"],
        "variants": [
            {
                "sku": "TSHIRT-RED-S",
                "attributes": {"اللون": "أحمر", "المقاس": "S"},
                "price_fils": 15000,
                "stock": 3,
            },
            {
                "sku": "TSHIRT-BLUE-M",
                "attributes": {"اللون": "أزرق", "المقاس": "M"},
                "price_fils": 18000,
                "stock": 4,
            },
        ],
    }
    saved = seller["client"].put(
        f"/api/seller/products/{product['id']}/variants", json=payload
    )
    assert saved.status_code == 200, saved.text
    variants = saved.json()["variants"]
    assert len(variants) == 2
    assert [v["sku"] for v in variants] == ["TSHIRT-RED-S", "TSHIRT-BLUE-M"]

    # A configured product is not publicly available until moderation is complete.
    assert factory.client().get(f"/api/products/{product['id']}").status_code == 404
    with factory.db.transaction() as connection:
        connection.execute("UPDATE products SET status='active' WHERE id=?", (product["id"],))

    public = factory.client().get(f"/api/products/{product['id']}")
    assert public.status_code == 200
    assert len(public.json()["variants"]) == 2
    assert public.json()["variants"][0]["attributes"] == {"اللون": "أحمر", "المقاس": "S"}

    buyer = factory.user()
    red, blue = variants
    first = buyer["client"].put(
        "/api/cart", json={"product_id": product["id"], "variant_id": red["id"], "quantity": 2}
    )
    assert first.status_code == 200, first.text
    second = buyer["client"].put(
        "/api/cart", json={"product_id": product["id"], "variant_id": blue["id"], "quantity": 1}
    )
    assert second.status_code == 200, second.text
    quote = second.json()
    items = quote["groups"][0]["items"]
    assert len(items) == 2
    assert {(item["variant_sku"], item["unit_price_fils"], item["stock"]) for item in items} == {
        ("TSHIRT-RED-S", 15000, 3),
        ("TSHIRT-BLUE-M", 18000, 4),
    }
    assert quote["subtotal_fils"] == 48000

    oversell = buyer["client"].put(
        "/api/cart", json={"product_id": product["id"], "variant_id": red["id"], "quantity": 4}
    )
    assert oversell.status_code == 409
    missing_choice = buyer["client"].put(
        "/api/cart", json={"product_id": product["id"], "quantity": 1}
    )
    assert missing_choice.status_code == 422

    result, _, _ = factory.checkout(buyer, quote)
    assert result.status_code == 201, result.text
    order = result.json()["order"]
    shipment = order["shipments"][0]
    saved_lines = shipment["items"]
    assert len(saved_lines) == 2
    assert {item["variant_sku"] for item in saved_lines} == {"TSHIRT-RED-S", "TSHIRT-BLUE-M"}
    assert {item["variant_label"] for item in saved_lines} == {"أحمر · S", "أزرق · M"}

    with factory.db.read() as connection:
        balances = {
            row["sku"]: row["stock"]
            for row in connection.execute(
                "SELECT sku,stock FROM product_variants WHERE product_id=?", (product["id"],)
            )
        }
        aggregate = connection.execute(
            "SELECT stock FROM products WHERE id=?", (product["id"],)
        ).fetchone()["stock"]
    assert balances == {"TSHIRT-RED-S": 1, "TSHIRT-BLUE-M": 3}
    assert aggregate == 4

    cancelled = buyer["client"].post(
        f"/api/orders/{order['id']}/shipments/{shipment['id']}/cancel"
    )
    assert cancelled.status_code == 200, cancelled.text
    with factory.db.read() as connection:
        balances = {
            row["sku"]: row["stock"]
            for row in connection.execute(
                "SELECT sku,stock FROM product_variants WHERE product_id=?", (product["id"],)
            )
        }
        aggregate = connection.execute(
            "SELECT stock FROM products WHERE id=?", (product["id"],)
        ).fetchone()["stock"]
    assert balances == {"TSHIRT-RED-S": 3, "TSHIRT-BLUE-M": 4}
    assert aggregate == 7


def test_product_variants_reject_duplicate_skus_attributes_and_foreign_ids(factory):
    seller = factory.seller()
    product = factory.product(seller)
    endpoint = f"/api/seller/products/{product['id']}/variants"
    duplicate_sku = {
        "expected_version": product["version"],
        "variants": [
            {"sku": "DUP-SKU", "attributes": {"color": "red"}, "price_fils": 10000, "stock": 1},
            {"sku": "dup-sku", "attributes": {"color": "blue"}, "price_fils": 11000, "stock": 1},
        ],
    }
    assert seller["client"].put(endpoint, json=duplicate_sku).status_code == 422

    duplicate_attributes = {
        "expected_version": product["version"],
        "variants": [
            {"sku": "ATTR-1", "attributes": {"color": "red"}, "price_fils": 10000, "stock": 1},
            {"sku": "ATTR-2", "attributes": {"color": "red"}, "price_fils": 11000, "stock": 1},
        ],
    }
    assert seller["client"].put(endpoint, json=duplicate_attributes).status_code == 422

    other = factory.seller()
    other_product = factory.product(other)
    other_variant = other["client"].put(
        f"/api/seller/products/{other_product['id']}/variants",
        json={
            "expected_version": other_product["version"],
            "variants": [
                {"sku": "FOREIGN-1", "attributes": {"color": "green"}, "price_fils": 10000, "stock": 1}
            ],
        },
    )
    assert other_variant.status_code == 200
    foreign_id = other_variant.json()["variants"][0]["id"]

    denied = seller["client"].put(
        endpoint,
        json={
            "expected_version": product["version"],
            "variants": [
                {"id": foreign_id, "sku": "FOREIGN-1", "attributes": {"color": "green"},
                 "price_fils": 10000, "stock": 1}
            ],
        },
    )
    assert denied.status_code == 403


def test_variant_configuration_rejects_stale_product_version_and_base_stock_edits(factory):
    seller = factory.seller()
    product = factory.product(seller)
    endpoint = f"/api/seller/products/{product['id']}/variants"
    payload = {
        "expected_version": product["version"],
        "variants": [
            {"sku": "VERSION-1", "attributes": {"color": "red"}, "price_fils": 10000, "stock": 2}
        ],
    }
    first = seller["client"].put(endpoint, json=payload)
    assert first.status_code == 200, first.text
    stale = seller["client"].put(endpoint, json=payload)
    assert stale.status_code == 409

    edit = {
        key: product[key]
        for key in (
            "category_id", "title_ar", "title_en", "description_ar", "description_en",
            "price_fils", "stock", "sku", "media_id",
        )
    }
    edit.update(expected_version=first.json()["version"])
    response = seller["client"].put(f"/api/seller/products/{product['id']}", json=edit)
    assert response.status_code == 422

    stock_response = seller["client"].patch(
        f"/api/seller/products/{product['id']}/stock",
        json={"stock": 8, "expected_version": first.json()["version"]},
    )
    assert stock_response.status_code == 422

def test_concurrent_buyer_shipment_cancellation_restores_stock_once(market):
    order, _, _ = create_order(market)
    client = market["buyer"]["client"]
    shipment = next(
        item for item in order["shipments"]
        if item["store_id"] == market["a"]["store_id"]
    )
    path = f'/api/orders/{order["id"]}/shipments/{shipment["id"]}/cancel'
    barrier = Barrier(2)

    def cancel():
        barrier.wait(timeout=10)
        return client.post(path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(cancel)
        second = pool.submit(cancel)
        responses = [first.result(timeout=30), second.result(timeout=30)]

    assert sorted(response.status_code for response in responses) == [200, 409]
    with market["factory"].db.read() as c:
        stock = c.execute(
            "SELECT stock FROM products WHERE id=?", (market["p"]["id"],)
        ).fetchone()[0]
        movements = c.execute(
            "SELECT COUNT(*) FROM inventory_movements WHERE seller_order_id=? AND reason='cancel'",
            (shipment["id"],),
        ).fetchone()[0]
        cancellations = c.execute(
            """SELECT COUNT(*) FROM order_events
                 WHERE seller_order_id=? AND to_status='cancelled'""",
            (shipment["id"],),
        ).fetchone()[0]

    assert stock == 8
    assert movements == 1
    assert cancellations == 1

