"""Database selection for HelmetGuard. SQL is parameterized; no silent fallback."""
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / '.env', override=False, encoding='utf-8-sig')

class DatabaseError(RuntimeError):
    pass


def database_mode():
    mode = os.getenv('HELMETGUARD_DB', 'auto').strip().lower()
    url = os.getenv('DATABASE_URL', '').strip()
    if mode not in ('auto', 'sqlite', 'postgres'):
        raise DatabaseError('HELMETGUARD_DB must be auto, sqlite or postgres.')
    if mode == 'auto':
        mode = 'postgres' if url else 'sqlite'
    if mode == 'postgres':
        if not url:
            raise DatabaseError('PostgreSQL mode requires DATABASE_URL in .env or the environment.')
        try:
            parts = urlsplit(url)
            tls = parse_qs(parts.query).get('sslmode', [])
            if parts.scheme not in ('postgresql', 'postgres') or not parts.hostname or tls not in (['require'], ['verify-ca'], ['verify-full']):
                raise ValueError
        except ValueError:
            raise DatabaseError('DATABASE_URL must be a PostgreSQL URI with sslmode=require, verify-ca or verify-full.') from None
    return mode


class Connection:
    """Small adapter for the app's fixed SQL statements (no user-built SQL)."""
    def __init__(self, raw, postgres=False):
        self.raw = raw
        self.postgres = postgres

    def execute(self, sql, params=()):
        # Application statements use ? solely as placeholders; no literal ? in SQL.
        return self.raw.execute(sql.replace('?', '%s') if self.postgres else sql, params)

    def commit(self):
        self.raw.commit()

    def lock_auth(self):
        # Both database modes serialize account creation, reset and login attempts.
        if self.postgres:
            self.execute('SELECT id FROM admin_login_limit WHERE id=1 FOR UPDATE').fetchone()
        else:
            self.execute('BEGIN IMMEDIATE')

    def lock_schema(self):
        if self.postgres:
            self.execute('SELECT pg_advisory_xact_lock(271828182, 314159265)').fetchone()


_pool = None
_pool_url = None
_pool_lock = threading.Lock()


def _postgres_pool():
    global _pool, _pool_url
    url = os.getenv('DATABASE_URL', '').strip()
    with _pool_lock:
        if _pool is not None and _pool_url != url:
            raise DatabaseError('Database configuration changed. Restart the application.')
        if _pool is None:
            try:
                from psycopg.rows import dict_row
                from psycopg_pool import ConnectionPool
            except ImportError:
                raise DatabaseError('PostgreSQL driver missing. Run start.cmd or install requirements-web.txt.') from None
            # Disable automatic prepared statements for Neon pooled endpoints.
            try:
                pool = ConnectionPool(conninfo=url, min_size=0, max_size=4, timeout=20,
                                      max_idle=60, reconnect_timeout=30, open=False,
                                      kwargs={'row_factory': dict_row, 'connect_timeout': 12,
                                              'prepare_threshold': None}, name='helmetguard')
                pool.open()
            except ValueError:
                raise DatabaseError('Invalid PostgreSQL connection configuration.') from None
            _pool = pool
            _pool_url = url
        return _pool


def close_pool():
    global _pool, _pool_url
    with _pool_lock:
        if _pool is not None:
            _pool.close()
        _pool = None
        _pool_url = None


@contextmanager
def connect(data):
    if database_mode() == 'postgres':
        import logging
        # Driver/pool diagnostics may contain connection metadata; do not emit them.
        logging.getLogger('psycopg.pool').setLevel(logging.CRITICAL)
        try:
            from psycopg import Error as PgError
            from psycopg_pool import PoolTimeout
        except ImportError:
            raise DatabaseError('PostgreSQL driver missing. Run start.cmd or install requirements-web.txt.') from None
        try:
            with _postgres_pool().connection() as raw:
                yield Connection(raw, True)
        except (PgError, PoolTimeout):
            # Never fall back to SQLite or reveal credentials in HTTP errors/logs.
            raise DatabaseError('PostgreSQL operation failed. Check connectivity, credentials, TLS and schema permissions.') from None
    else:
        Path(data).mkdir(parents=True, exist_ok=True)
        raw = sqlite3.connect(Path(data) / 'helmetguard.sqlite3', timeout=15)
        raw.row_factory = sqlite3.Row
        raw.execute('PRAGMA foreign_keys=ON')
        try:
            with raw:
                yield Connection(raw)
        finally:
            raw.close()
