import json
import sqlite3
import pytest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _legacy_ledger_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE seller_orders (
            id INTEGER PRIMARY KEY,
            store_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            commission_fils INTEGER NOT NULL
        );
        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY,
            seller_order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            title_ar TEXT NOT NULL,
            title_en TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price_fils INTEGER NOT NULL,
            commission_bps INTEGER NOT NULL,
            commission_fils INTEGER NOT NULL
        );
        CREATE TABLE order_events (
            id INTEGER PRIMARY KEY,
            seller_order_id INTEGER NOT NULL,
            to_status TEXT NOT NULL
        );
        CREATE TABLE ledger (
            id INTEGER PRIMARY KEY,
            seller_order_id INTEGER NOT NULL,
            store_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            amount_fils INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            UNIQUE(seller_order_id, kind)
        );
        INSERT INTO seller_orders VALUES (7, 3, 'delivered', 150);
        INSERT INTO order_events VALUES (1, 7, 'delivered');
        -- Deliberately insert item ids out of order to expose unstable aggregation.
        INSERT INTO order_items VALUES
            (20, 7, 200, 'الثاني', 'Second', 1, 1000, 500, 50),
            (10, 7, 100, 'الأول', 'First', 2, 500, 500, 50);
        INSERT INTO ledger VALUES (1, 7, 3, 'cod_commission_due', 150, 1000);
        """
    )
    return connection


def test_ledger_migration_backfills_snapshot_in_stable_item_id_order():
    connection = _legacy_ledger_db()
    migration = ROOT / "server" / "migrations" / "0012_seller_ledger_details.sql"

    connection.executescript(migration.read_text(encoding="utf-8"))

    row = connection.execute(
        "SELECT basis_fils, snapshot_json FROM ledger WHERE id=1"
    ).fetchone()
    snapshot = json.loads(row["snapshot_json"])

    assert row["basis_fils"] == 2000
    assert [item["order_item_id"] for item in snapshot] == [10, 20]
    assert [item["product_id"] for item in snapshot] == [100, 200]


def test_ledger_guard_accepts_ordered_snapshot_and_rejects_reversed_snapshot():
    connection = _legacy_ledger_db()
    migration = ROOT / "server" / "migrations" / "0012_seller_ledger_details.sql"
    connection.executescript(migration.read_text(encoding="utf-8"))

    ordered_snapshot = [
        {
            "order_item_id": 30, "product_id": 300, "title_ar": "الثالث",
            "title_en": "Third", "quantity": 2, "unit_price_fils": 500,
            "commission_bps": 500, "commission_fils": 50,
        },
        {
            "order_item_id": 40, "product_id": 400, "title_ar": "الرابع",
            "title_en": "Fourth", "quantity": 1, "unit_price_fils": 1000,
            "commission_bps": 500, "commission_fils": 50,
        },
    ]
    ordered = json.dumps(ordered_snapshot, ensure_ascii=False)
    reversed_snapshot = json.dumps(list(reversed(ordered_snapshot)), ensure_ascii=False)

    connection.execute(
        "INSERT INTO seller_orders VALUES (8, 3, 'delivered', 150)"
    )
    connection.execute("INSERT INTO order_events VALUES (2, 8, 'delivered')")
    connection.execute(
        """
        INSERT INTO order_items VALUES
            (40, 8, 400, 'الرابع', 'Fourth', 1, 1000, 500, 50),
            (30, 8, 300, 'الثالث', 'Third', 2, 500, 500, 50)
        """
    )

    with connection:
        connection.execute(
            """
            INSERT INTO ledger(
                seller_order_id, store_id, kind, amount_fils, source,
                reference_type, reference_id, basis_fils, snapshot_json, created_at
            ) VALUES (8, 3, 'cod_commission_due', 150, 'cod_delivery',
                      'seller_order', 8, 2000, ?, 2000)
            """,
            (ordered,),
        )

    connection.execute("INSERT INTO seller_orders VALUES (9, 3, 'delivered', 150)")
    connection.execute("INSERT INTO order_events VALUES (3, 9, 'delivered')")
    connection.execute(
        """
        INSERT INTO order_items VALUES
            (60, 9, 600, 'السادس', 'Sixth', 1, 1000, 500, 50),
            (50, 9, 500, 'الخامس', 'Fifth', 2, 500, 500, 50)
        """
    )
    reversed_snapshot_for_nine = json.dumps(
        [
            {
                "order_item_id": 60, "product_id": 600, "title_ar": "السادس",
                "title_en": "Sixth", "quantity": 1, "unit_price_fils": 1000,
                "commission_bps": 500, "commission_fils": 50,
            },
            {
                "order_item_id": 50, "product_id": 500, "title_ar": "الخامس",
                "title_en": "Fifth", "quantity": 2, "unit_price_fils": 500,
                "commission_bps": 500, "commission_fils": 50,
            },
        ],
        ensure_ascii=False,
    )
    with pytest.raises(sqlite3.IntegrityError, match="delivered shipment snapshot"):
        connection.execute(
            """
            INSERT INTO ledger(
                seller_order_id, store_id, kind, amount_fils, source,
                reference_type, reference_id, basis_fils, snapshot_json, created_at
            ) VALUES (9, 3, 'cod_commission_due', 150, 'cod_delivery',
                      'seller_order', 9, 2000, ?, 2000)
            """,
            (reversed_snapshot_for_nine,),
        )
