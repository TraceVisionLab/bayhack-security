from __future__ import annotations

import re
import uuid
from datetime import date, datetime, time
from decimal import Decimal

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from psycopg import sql

from ..core.admission import admit
from ..core.errors import ApiError
from ..domain.validation import format_timestamp

router = APIRouter(
    prefix="/api/v1/db", tags=["db-table-query"], dependencies=[Depends(admit)]
)

_TABLE_NAME_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
_EXCLUDED_TABLES = ("schema_migrations",)
_EXCLUDED_COLUMNS = ("feature",)


def _dependency_error() -> ApiError:
    return ApiError(503, "dependency_unavailable", "database unavailable")


def _invalid_table(reason: str) -> ApiError:
    return ApiError(
        422,
        "validation_error",
        f"invalid table_name: {reason}",
        details=[{"field": "table_name", "reason": reason}],
    )


def _json_value(value: object) -> object:
    if isinstance(value, datetime):
        return format_timestamp(value)
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode("utf-8", "replace")
    return value


@router.get("/tables/{table_name}")
async def query_table(table_name: str, request: Request) -> JSONResponse:
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
    if not _TABLE_NAME_RE.match(table_name) or len(table_name) > 63:
        raise _invalid_table("invalid_table_name")
    if table_name in _EXCLUDED_TABLES:
        raise _invalid_table("unknown_table")

    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
                    "AND table_name = %s",
                    (table_name,),
                )
                if cur.fetchone() is None:
                    raise _invalid_table("unknown_table")
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = %s "
                    "ORDER BY ordinal_position",
                    (table_name,),
                )
                columns = [
                    row[0] for row in cur.fetchall() if row[0] not in _EXCLUDED_COLUMNS
                ]
                select_list = sql.SQL(", ").join(sql.Identifier(c) for c in columns)
                query = sql.SQL("SELECT {} FROM {}").format(
                    select_list, sql.Identifier(table_name)
                )
                if "id" in columns:
                    query += sql.SQL(' ORDER BY "id" ASC')
                cur.execute(query)
                rows = cur.fetchall()
    except ApiError:
        raise
    except psycopg.Error:
        raise _dependency_error() from None

    items = [
        {column: _json_value(value) for column, value in zip(columns, row)}
        for row in rows
    ]
    return JSONResponse(
        content={
            "table": table_name,
            "columns": columns,
            "items": items,
            "count": len(items),
        }
    )
