"""DB layer (M2). psycopg 3 + plain SQL, no ORM.

Production runs on Neon (serverless Postgres). Three Neon details are handled here:

- TLS is required for remote hosts (config.py appends ``sslmode=require``).
- The pooled endpoint runs PgBouncer in transaction mode, which cannot keep
  server-side prepared statements — we disable them for ``-pooler`` hosts.
- Free-tier compute suspends when idle, so the pool holds no idle connections
  and revalidates a connection before handing it out.
"""
import os
from contextlib import contextmanager
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

_pool: ConnectionPool | None = None

_LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1", "db"}


def _conninfo(url: str) -> tuple[str, dict]:
    """Return a conninfo string plus psycopg connection kwargs tuned for the host."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    query = parse_qs(parts.query)

    if host not in _LOCAL_HOSTS and "sslmode" not in query:
        query["sslmode"] = ["require"]
    if "connect_timeout" not in query:
        query["connect_timeout"] = ["10"]
    if "application_name" not in query:
        query["application_name"] = ["aegisfleet"]

    conninfo = urlunsplit(parts._replace(query=urlencode(query, doseq=True)))

    kwargs: dict = {"row_factory": dict_row}
    if host.endswith(".neon.tech") and "-pooler" in host:
        # PgBouncer transaction pooling breaks auto-prepared statements.
        kwargs["prepare_threshold"] = None
    return conninfo, kwargs


def _pool_get() -> ConnectionPool:
    global _pool
    if _pool is None:
        settings = get_settings()
        conninfo, kwargs = _conninfo(settings.database_url)
        _pool = ConnectionPool(
            conninfo=conninfo,
            min_size=0,  # let Neon suspend while the app is idle
            max_size=5,  # free tier has a small connection budget
            max_idle=60,
            max_lifetime=1800,
            timeout=30,
            reconnect_timeout=30,
            check=ConnectionPool.check_connection,  # drop connections Neon closed on suspend
            open=True,
            kwargs=kwargs,
        )
    return _pool


@contextmanager
def conn():
    """Yield a connection with dict_row rows."""
    pool = _pool_get()
    with pool.connection() as c:
        yield c


def init_schema() -> None:
    """Execute schema.sql. Fails loudly if DB is down."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "schema.sql")
    with open(path, "r", encoding="utf-8") as f:
        sql = f.read()
    with conn() as c:
        with c.cursor() as cur:
            cur.execute(sql)
        c.commit()
