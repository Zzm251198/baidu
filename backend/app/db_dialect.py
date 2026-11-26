"""数据库方言抽象（P0：只做决策与改写工具，默认行为不变）。

目标：业务与 SQL 不再依赖具体数据库。当前 SQLite 为默认后端；
设置 `DATABASE_URL=postgresql://...` 即切换到 PostgreSQL（见 db_pg.py）。

为什么先做这一层：
- 直接改 146 处 SQL 占位符 / 12 处方言写法，散落在代码里 → 无法一次性迁移；
- 集中到这里后，换库 = 换 `connect()` + 一份 DDL，业务代码零改动。
"""

from __future__ import annotations

import os
import re

SQLITE = "sqlite"
POSTGRES = "postgres"


def resolve_backend(url: str | None = None) -> str:
    """后端判定：DATABASE_URL 优先，其次 DB_BACKEND，默认 sqlite。"""
    dsn = (url if url is not None else os.getenv("DATABASE_URL", "")).strip()
    if dsn.startswith(("postgres://", "postgresql://")):
        return POSTGRES
    explicit = os.getenv("DB_BACKEND", "").strip().lower()
    return POSTGRES if explicit in ("pg", "postgres", "postgresql") else SQLITE


def to_pg_params(sql: str) -> str:
    """把 qmark 占位符（?）改写为 psycopg 的 %s。

    注意：只处理占位符，不解析字符串字面量——本项目 SQL 中的 '%' 仅出现在
    LIKE 模式里且不带 ?，因此安全；若将来引入含 ? 的字面量，需改为命名参数。
    """
    return sql.replace("?", "%s")


def now_sql(backend: str) -> str:
    return "CURRENT_TIMESTAMP" if backend == POSTGRES else "datetime('now')"


def auto_inc_pk(backend: str, column: str = "id") -> str:
    if backend == POSTGRES:
        return f"{column} BIGSERIAL PRIMARY KEY"
    return f"{column} INTEGER PRIMARY KEY AUTOINCREMENT"


def date_now_sql(backend: str) -> str:
    return "CURRENT_DATE" if backend == POSTGRES else "date('now')"


def upsert_sql(backend: str, table: str, keys: list[str], columns: list[str]) -> str:
    """生成 upsert 的冲突子句（SQLite 用 ON CONFLICT，PG 语法相同但占位符不同）。"""
    cols = ", ".join(columns)
    placeholders = ", ".join("%s" if backend == POSTGRES else "?" for _ in columns)
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns if c not in keys)
    conflict = ", ".join(keys)
    return (
        f"INSERT INTO {table} ({cols}) VALUES ({placeholders}) "
        f"ON CONFLICT ({conflict}) DO UPDATE SET {updates}"
    )


_PG_DRIVER_HINT = (
    "未安装 PostgreSQL 驱动。请执行：\n"
    "  backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-pg.txt\n"
    "或在 .env 中取消 DATABASE_URL，回退 SQLite。"
)


def require_pg_driver():
    """延迟导入 psycopg：不选 PG 时不需要装驱动（保持本地零依赖）。"""
    try:
        import psycopg  # type: ignore

        return psycopg
    except ImportError as exc:  # pragma: no cover - 取决于环境
        raise RuntimeError(_PG_DRIVER_HINT) from exc


def mask_dsn(dsn: str) -> str:
    """日志里隐藏密码。"""
    return re.sub(r"(://[^:/@]+:)[^@]+(@)", r"\1***\2", dsn)
