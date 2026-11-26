"""PostgreSQL 后端（P0 骨架：连接可用；schema/ETL 见后续阶段）。

启用方式：
    DATABASE_URL=postgresql://user:pass@host:5432/cargo
依赖：
    pip install -r backend/requirements-pg.txt

当前阶段只保证：
1. 连接工厂（psycopg，dict 行工厂，手动事务）
2. 密码掩码、健康探测
3. schema 初始化明确抛 NotImplementedError（不半途而废地"看起来能跑"）

下一步（P1）：把 db.py 中的 10 张表 DDL 转成 PG 版 + schema_version 迁移 + SQLite→PG ETL。
"""

from __future__ import annotations

import os

from .db_dialect import mask_dsn, require_pg_driver


def dsn() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("未配置 DATABASE_URL（形如 postgresql://user:pass@host:5432/cargo）")
    return url


def connect():
    psycopg = require_pg_driver()
    from psycopg.rows import dict_row

    conn = psycopg.connect(dsn(), row_factory=dict_row)
    conn.autocommit = False
    return conn


def ping() -> str:
    """连通性探测：返回服务端版本，便于健康检查与排障。"""
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version()")
            return str(cur.fetchone()["version"])


def init_schema(conn) -> None:
    raise NotImplementedError(
        "PG schema 尚未实现（P1 阶段）：需要 PG 版 DDL + schema_version 迁移 + ETL。"
        f"当前 DSN：{mask_dsn(dsn())}"
    )
