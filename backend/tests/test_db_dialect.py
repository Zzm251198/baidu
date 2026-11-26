"""方言抽象与后端选择（P0）：纯函数可测，不需要真实 PG。"""

import pytest

from app import db, db_dialect


def test_resolve_backend_default_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DB_BACKEND", raising=False)
    assert db_dialect.resolve_backend() == db_dialect.SQLITE


def test_resolve_backend_by_dsn_and_env(monkeypatch):
    assert db_dialect.resolve_backend("postgresql://u:p@h:5432/db") == db_dialect.POSTGRES
    assert db_dialect.resolve_backend("sqlite:///x.db") == db_dialect.SQLITE
    monkeypatch.setenv("DB_BACKEND", "pg")
    assert db_dialect.resolve_backend("") == db_dialect.POSTGRES


def test_placeholder_conversion():
    assert db_dialect.to_pg_params("SELECT * FROM t WHERE a = ? AND b = ?") == (
        "SELECT * FROM t WHERE a = %s AND b = %s"
    )
    # 已是 %s 的语句不应被破坏
    assert db_dialect.to_pg_params("SELECT %s") == "SELECT %s"


def test_dialect_fragments():
    assert "CURRENT_TIMESTAMP" in db_dialect.now_sql(db_dialect.POSTGRES)
    assert "datetime('now')" in db_dialect.now_sql(db_dialect.SQLITE)
    assert "BIGSERIAL" in db_dialect.auto_inc_pk(db_dialect.POSTGRES)
    assert "AUTOINCREMENT" in db_dialect.auto_inc_pk(db_dialect.SQLITE)
    assert db_dialect.date_now_sql(db_dialect.POSTGRES) == "CURRENT_DATE"


def test_upsert_sql_per_backend():
    sql_lite = db_dialect.upsert_sql(db_dialect.SQLITE, "station", ["name"], ["name", "is_transfer"])
    sql_pg = db_dialect.upsert_sql(db_dialect.POSTGRES, "station", ["name"], ["name", "is_transfer"])
    assert "VALUES (?, ?)" in sql_lite and "ON CONFLICT (name)" in sql_lite
    assert "VALUES (%s, %s)" in sql_pg


def test_mask_dsn_hides_password():
    assert "***" in db_dialect.mask_dsn("postgresql://user:secret@host:5432/db")
    assert "secret" not in db_dialect.mask_dsn("postgresql://user:secret@host:5432/db")


def test_pg_backend_selected_without_driver_raises_readable_error(monkeypatch):
    """选了 PG 但没装驱动时，必须给出可操作的提示，而不是 ImportError 堆栈。"""
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@127.0.0.1:5432/nope")
    with pytest.raises(RuntimeError) as excinfo:
        db.connect()
    message = str(excinfo.value)
    assert "PostgreSQL" in message or "psycopg" in message
