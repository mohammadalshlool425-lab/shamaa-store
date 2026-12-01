import sqlite3

import pytest


def test_loyalty_migration_is_applied_and_disabled_by_default(env):
    app, _settings = env
    with app.state.db.read() as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'loyalty_%'"
            ).fetchall()
        }
        flag = connection.execute(
            "SELECT value FROM settings WHERE key='loyalty_enabled'"
        ).fetchone()[0]

    assert version == 13
    assert tables == {
        "loyalty_accounts",
        "loyalty_ledger",
        "loyalty_lots",
        "loyalty_reservations",
        "loyalty_reservation_items",
        "loyalty_redemptions",
        "loyalty_redemption_items",
        "loyalty_order_allocations",
        "loyalty_return_adjustments",
    }
    assert flag == "0"


def test_loyalty_ledger_is_append_only(env, factory):
    app, _settings = env
    buyer = factory.user()
    with app.state.db.transaction() as connection:
        connection.execute(
            """
            INSERT INTO loyalty_ledger(
                user_id,entry_type,points_delta,reference_type,reference_id,
                idempotency_key,policy_version,created_at
            ) VALUES(?,'award_pending',10,'order_item','item-1','award:item-1',1,100)
            """,
            (buyer["id"],),
        )
        ledger_id = connection.execute(
            "SELECT id FROM loyalty_ledger WHERE idempotency_key='award:item-1'"
        ).fetchone()[0]

    with app.state.db.transaction() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE loyalty_ledger SET points_delta=20 WHERE id=?",
                (ledger_id,),
            )
    with app.state.db.transaction() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM loyalty_ledger WHERE id=?", (ledger_id,))


def test_loyalty_ledger_rejects_duplicate_idempotency_key(env, factory):
    app, _settings = env
    buyer = factory.user()
    with app.state.db.transaction() as connection:
        statement = """
            INSERT INTO loyalty_ledger(
                user_id,entry_type,points_delta,reference_type,reference_id,
                idempotency_key,policy_version,created_at
            ) VALUES(?,'award_pending',10,'order_item','item-1','award:item-1',1,100)
        """
        connection.execute(statement, (buyer["id"],))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            connection.execute(statement, (buyer["id"],))


def test_loyalty_account_and_reservation_constraints(env, factory):
    app, _settings = env
    buyer = factory.user()
    with app.state.db.transaction() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            connection.execute(
                "INSERT INTO loyalty_accounts(user_id,available_points,updated_at) VALUES(?,-1,100)",
                (buyer["id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            connection.execute(
                """
                INSERT INTO loyalty_reservations(
                    user_id,points,status,idempotency_key,created_at,expires_at
                ) VALUES(?,499,'active','reserve:too-small',100,200)
                """,
                (buyer["id"],),
            )
