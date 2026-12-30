"""
Token Manager - Handles Fortnox token storage
Supports both PostgreSQL (Railway production/staging) and file-based (local) storage

Storage Strategy:
- Production (Railway main): PostgreSQL with read/write access (manages token refresh)
- Staging (Railway staging): PostgreSQL with read-only access (consumes latest tokens)
- Local development: File-based storage with optional PostgreSQL read-only sync
"""
import os
import json
import hashlib
import logging
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict
from contextlib import contextmanager
import threading

logger = logging.getLogger(__name__)

# Session-level Postgres advisory lock that makes "decide + refresh + save"
# a single-writer critical section across processes (ticket 027). The key is
# "FORT" in hex so it is recognisable in pg_locks; do not reuse it.
ROTATION_LOCK_KEY = 0x464F5254
LOCK_WAIT_SECONDS = 10.0
LOCK_POLL_SECONDS = 0.2


class RotationLockUnavailable(RuntimeError):
    """Postgres could not be reached, so the refresh was not attempted."""


def should_adopt_stored(last_seen_updated_at, current_updated_at):
    """
    True when another process persisted a newer token pair.

    ``updated_at`` is the version of the stored row (or the file mtime for
    file storage). A different value than the one this process last saw means
    a rotation happened elsewhere, so the stored pair should be adopted
    instead of calling Fortnox again with a spent refresh token.
    """
    if current_updated_at is None:
        return False
    return current_updated_at != last_seen_updated_at

# Database configuration
DATABASE_URL = os.getenv('DATABASE_URL')
USE_DATABASE = DATABASE_URL is not None

# Read-only mode - staging/local should not write tokens
TOKEN_STORAGE_READONLY = os.getenv('TOKEN_STORAGE_READONLY', 'false').lower() == 'true'

# File configuration (fallback for local development)
TOKEN_FILE = os.getenv('TOKEN_FILE', 'fortnox_tokens.json')

# Import PostgreSQL driver only if database is configured
if USE_DATABASE:
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
        logger.info("PostgreSQL driver loaded successfully")
    except ImportError:
        logger.warning("psycopg2 not installed, falling back to file storage")
        USE_DATABASE = False


@contextmanager
def get_db_connection():
    """Context manager for database connections with automatic commit/rollback"""
    if not USE_DATABASE:
        raise RuntimeError("Database not configured")
    
    conn = psycopg2.connect(DATABASE_URL)
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Database error: {e}")
        raise
    finally:
        conn.close()


def marker_is_stale(marker, *, timeout_seconds, now=None):
    """
    True when a rotation marker says "pending" and is older than the budget.

    An in-flight refresh started seconds ago is normal; one that outlived the
    HTTP budget means the process may have died between Fortnox rotating the
    token and our writing it. ``now`` is injectable for tests.
    """
    if not marker or marker.get("state") != "pending":
        return False
    started = marker.get("started_at")
    if started is None:
        return False
    if isinstance(started, str):
        try:
            started = datetime.fromisoformat(started.replace("Z", "+00:00"))
        except ValueError:
            return False
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return (now - started).total_seconds() > float(timeout_seconds)


class TokenManager:
    """
    Manages Fortnox OAuth tokens with support for both database and file storage
    
    Storage Strategy:
    - Railway production (main branch): PostgreSQL database (read/write)
    - Railway staging (staging branch): PostgreSQL database (read-only)
    - Local development: JSON file with optional database sync
    
    Read-Only Mode:
    When TOKEN_STORAGE_READONLY=true, save_tokens() becomes a no-op.
    This prevents staging/local from writing tokens - only production manages refresh.
    
    Thread Safety:
    - Database: PostgreSQL handles concurrency; token rotation additionally
      takes a cross-process advisory lock (``rotation_guard``) so two
      deployments can never spend the same single-use refresh token.
    - File: Uses threading.Lock for file operations
    """
    
    def __init__(self, connection_factory=None, lock_factory=None):
        self.file_lock = threading.Lock()
        self.storage_type = "database" if USE_DATABASE else "file"
        self.readonly = TOKEN_STORAGE_READONLY
        # Injectable for tests; production always uses get_db_connection.
        self._db = connection_factory or get_db_connection
        # Dedicated connection for the session-level advisory lock. It must
        # stay open for the whole refresh, so it cannot use get_db_connection.
        self._lock_factory = lock_factory or self._default_lock_connection
        
        storage_mode = "read-only" if self.readonly else "read/write"
        logger.info(f"TokenManager initialized: {self.storage_type} storage ({storage_mode})")
        
        # Always set token_file path for fallback capability
        volume_path = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
        if volume_path:
            self.token_file = Path(volume_path) / TOKEN_FILE
        else:
            self.token_file = Path(TOKEN_FILE)
        
        if USE_DATABASE:
            self._init_database()
    
    def _init_database(self):
        """Create tokens table if it doesn't exist (skipped when read-only)."""
        if self.readonly:
            # A read-only credential has no CREATE on the schema, and the DDL
            # would be pointless anyway: production owns the table.
            logger.info("ℹ️  Read-only token storage - skipping table creation (DDL)")
            return

        try:
            with self._db() as conn:
                with conn.cursor() as cur:
                    # Create table with single-row constraint
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS fortnox_tokens (
                            id INTEGER PRIMARY KEY DEFAULT 1,
                            access_token TEXT NOT NULL,
                            refresh_token TEXT NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            CONSTRAINT single_row CHECK (id = 1)
                        );
                        
                        CREATE INDEX IF NOT EXISTS idx_tokens_updated 
                        ON fortnox_tokens(updated_at DESC);

                        CREATE TABLE IF NOT EXISTS fortnox_token_rotation (
                            id INTEGER PRIMARY KEY DEFAULT 1,
                            state TEXT NOT NULL,
                            started_at TIMESTAMPTZ NOT NULL,
                            finished_at TIMESTAMPTZ,
                            old_token_sha256 TEXT,
                            host TEXT,
                            detail TEXT,
                            CONSTRAINT single_rotation_row CHECK (id = 1)
                        );
                    """)
            logger.info("✅ Database table initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize database: {e}")
            raise
    
    def load_tokens(self) -> Optional[Dict[str, str]]:
        """
        Load tokens from storage with fallback chain
        
        Priority order:
        1. Database (if configured)
        2. JSON file (fallback)
        3. Environment variables (final fallback)
        
        Returns:
            dict with 'access_token' and 'refresh_token' keys, or None if not found
        """
        tokens = self.load_stored_tokens()
        if tokens:
            return tokens

        # Final fallback: try environment variables
        logger.info("No tokens in storage, trying environment variables fallback...")
        return self._read_from_env()

    def load_stored_tokens(self) -> Optional[Dict[str, str]]:
        """
        Load tokens from durable storage only (database or file).

        Unlike load_tokens(), this never falls back to environment variables,
        so callers can tell "nothing stored yet" apart from "env seed exists".
        """
        if USE_DATABASE:
            tokens = self._read_from_db()
            if tokens:
                return tokens
            logger.info("Database has no tokens, trying file fallback...")
            return self._read_from_file()

        return self._read_from_file()
    
    def _read_from_env(self) -> Optional[Dict[str, str]]:
        """Read tokens from environment variables (final fallback)"""
        access_token = os.getenv('FORTNOX_ACCESS_TOKEN')
        refresh_token = os.getenv('FORTNOX_REFRESH_TOKEN')
        
        if access_token and refresh_token:
            logger.info("✅ Tokens read from environment variables")
            return {
                'access_token': access_token,
                'refresh_token': refresh_token
            }
        else:
            logger.warning("No tokens found in environment variables")
            return None
    
    def _read_from_db(self) -> Optional[Dict[str, str]]:
        """Read tokens from PostgreSQL database"""
        try:
            with self._db() as conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute("""
                        SELECT access_token, refresh_token, updated_at
                        FROM fortnox_tokens 
                        WHERE id = 1
                    """)
                    row = cur.fetchone()
                    
                    if row:
                        logger.info(f"✅ Tokens read from database (updated: {row['updated_at']})")
                        return {
                            'access_token': row['access_token'],
                            'refresh_token': row['refresh_token']
                        }
                    else:
                        logger.warning("No tokens found in database")
                        return None
        except Exception as e:
            logger.error(f"Failed to read tokens from database: {e}")
            return None
    
    def _read_from_file(self) -> Optional[Dict[str, str]]:
        """Read tokens from JSON file (local development)"""
        with self.file_lock:
            try:
                if not self.token_file.exists():
                    logger.warning(f"Token file not found: {self.token_file}")
                    return None
                
                with open(self.token_file, 'r') as f:
                    tokens = json.load(f)
                
                # Validate token structure
                if 'access_token' not in tokens or 'refresh_token' not in tokens:
                    logger.warning("Token file missing required keys")
                    return None
                
                logger.info(f"✅ Tokens read from file: {self.token_file}")
                return tokens
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse token file: {e}")
                return None
            except Exception as e:
                logger.error(f"Failed to read tokens from file: {e}")
                return None
    
    def save_tokens(self, access_token: str, refresh_token: str) -> bool:
        """
        Write tokens to storage
        
        In read-only mode, this becomes a no-op to prevent staging/local from
        overwriting production's tokens.
        
        Args:
            access_token: Fortnox access token
            refresh_token: Fortnox refresh token
            
        Returns:
            True if successful (or skipped in read-only mode), False otherwise
        """
        if self.readonly:
            logger.warning("⚠️  Token storage is READ-ONLY - save_tokens() skipped")
            logger.warning("   Only production environment should refresh tokens")
            return True  # Return True to avoid breaking token refresh flow
        
        if USE_DATABASE:
            return self._write_to_db(access_token, refresh_token)
        else:
            return self._write_to_file(access_token, refresh_token)
    
    def _write_to_db(self, access_token: str, refresh_token: str) -> bool:
        """Write tokens to PostgreSQL database"""
        try:
            with self._db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO fortnox_tokens (id, access_token, refresh_token)
                        VALUES (1, %s, %s)
                        ON CONFLICT (id) 
                        DO UPDATE SET 
                            access_token = EXCLUDED.access_token,
                            refresh_token = EXCLUDED.refresh_token,
                            updated_at = CURRENT_TIMESTAMP
                    """, (access_token, refresh_token))
            
            logger.info("✅ Tokens written to database successfully")
            
            # Also write to file if volume is available (for sync script)
            if os.environ.get("RAILWAY_VOLUME_MOUNT_PATH"):
                self._write_to_file(access_token, refresh_token)
            
            return True
        except Exception as e:
            logger.error(f"Failed to write tokens to database: {e}")
            return False
    
    def _write_to_file(self, access_token: str, refresh_token: str) -> bool:
        """Write tokens to JSON file (local development)"""
        with self.file_lock:
            try:
                tokens = {
                    'access_token': access_token,
                    'refresh_token': refresh_token
                }
                
                # Write atomically: write to temp file, then rename
                temp_file = self.token_file.with_suffix('.tmp')
                with open(temp_file, 'w') as f:
                    json.dump(tokens, f, indent=2)
                
                # Atomic rename
                temp_file.replace(self.token_file)
                
                logger.info(f"✅ Tokens written to file: {self.token_file}")
                return True
            except Exception as e:
                logger.error(f"Failed to write tokens to file: {e}")
                return False
    
    # ------------------------------------------------------------------
    # Rotation marker (ticket 019)
    #
    # Fortnox rotates the refresh token server-side when a refresh succeeds.
    # If this process dies (or the write fails) before the pair is persisted,
    # the grant is lost and the next refresh answers invalid_grant - up to 50
    # minutes later, with no record of what happened. Writing "pending" before
    # the call turns that into an immediate, timestamped report on the next
    # start. It never recovers the token; the v2.0.0 token pool is what makes
    # recovery cheap.
    # ------------------------------------------------------------------

    def _marker_storage_enabled(self):
        """Markers live in Postgres; file mode and read-only mode skip them."""
        return not self.readonly and self.storage_type == "database"

    def mark_rotation_pending(self, refresh_token, reason="scheduled") -> bool:
        """
        Record that a rotation is about to start. Fail closed.

        Returns False when the marker cannot be written, in which case the
        caller must not call Fortnox: a lost rotation would otherwise be
        silent. Never raises.
        """
        if not self._marker_storage_enabled():
            if self.readonly:
                logger.debug("Rotation marker skipped in read-only mode")
            return True

        token_hash = None
        if refresh_token:
            token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()[:12]
        host = os.environ.get("RAILWAY_SERVICE_NAME") or socket.gethostname()

        try:
            with self._db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO fortnox_token_rotation
                            (id, state, started_at, finished_at,
                             old_token_sha256, host, detail)
                        VALUES (1, 'pending', CURRENT_TIMESTAMP, NULL, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            state = 'pending',
                            started_at = CURRENT_TIMESTAMP,
                            finished_at = NULL,
                            old_token_sha256 = EXCLUDED.old_token_sha256,
                            host = EXCLUDED.host,
                            detail = EXCLUDED.detail
                    """, (token_hash, host, reason))
            logger.info(f"📝 Rotation marker pending ({reason})")
            return True
        except Exception as e:
            logger.error(f"Failed to write rotation marker: {e}")
            return False

    def mark_rotation_done(self) -> bool:
        """Clear the marker after the rotated pair is persisted. Never raises."""
        if not self._marker_storage_enabled():
            return True
        try:
            with self._db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        UPDATE fortnox_token_rotation
                        SET state = 'done', finished_at = CURRENT_TIMESTAMP
                        WHERE id = 1 AND state = 'pending'
                    """)
            logger.info("✅ Rotation marker cleared (tokens persisted)")
            return True
        except Exception as e:
            logger.error(f"Failed to clear rotation marker: {e}")
            return False

    def get_rotation_marker(self) -> Optional[Dict]:
        """Return the single marker row, or None. Never raises."""
        if self.storage_type != "database":
            return None
        columns = (
            "state", "started_at", "finished_at",
            "old_token_sha256", "host", "detail",
        )
        try:
            with self._db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        SELECT state, started_at, finished_at,
                               old_token_sha256, host, detail
                        FROM fortnox_token_rotation
                        WHERE id = 1
                    """)
                    row = cur.fetchone()
            if not row:
                return None
            if isinstance(row, dict):
                return dict(row)
            return dict(zip(columns, row))
        except Exception as e:
            logger.warning(f"Could not read rotation marker: {e}")
            return None

    def get_stale_rotation_marker(self, timeout_seconds) -> Optional[Dict]:
        """
        Return the marker only when a previous rotation may have been lost.

        That is: state ``pending`` and started longer ago than the refresh
        timeout. A marker from an in-flight attempt seconds old is normal.
        """
        marker = self.get_rotation_marker()
        if marker and marker_is_stale(marker, timeout_seconds=timeout_seconds):
            return marker
        return None

    # ------------------------------------------------------------------
    # Cross-process rotation lock (ticket 027)
    #
    # Removing the /data volume means two deployments can run at once, and
    # Fortnox refresh tokens are single-use. "Read, decide, refresh, save"
    # must therefore be one critical section across processes. A Postgres
    # session-level advisory lock does that, and releases itself if the
    # holder dies (Postgres reaps the backend).
    # ------------------------------------------------------------------

    @staticmethod
    def _default_lock_connection():
        if not USE_DATABASE:
            raise RuntimeError("Database not configured")
        conn = psycopg2.connect(DATABASE_URL)
        # The lock is session-level; autocommit avoids holding an idle
        # transaction open for the whole HTTP call.
        conn.autocommit = True
        return conn

    def read_tokens_with_updated_at(self):
        """
        Return ``(tokens, updated_at)`` from durable storage.

        ``updated_at`` is the version of the stored pair: the database column,
        or the file mtime for file storage. Two processes can compare their
        cached version with this one to tell whether another rotation landed.
        Returns ``(None, None)`` when nothing is stored or the read fails.
        """
        if self.storage_type == "database":
            return self._read_db_row()

        tokens = self._read_from_file()
        try:
            updated_at = self.token_file.stat().st_mtime if tokens else None
        except OSError:
            updated_at = None
        return tokens, updated_at

    def _read_db_row(self):
        """Read tokens plus their version from Postgres. Never raises."""
        try:
            with self._db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        SELECT access_token, refresh_token, updated_at
                        FROM fortnox_tokens
                        WHERE id = 1
                    """)
                    row = cur.fetchone()
        except Exception as e:
            logger.error(f"Failed to read tokens from database: {e}")
            return None, None

        if not row:
            return None, None
        if isinstance(row, dict):
            return (
                {
                    "access_token": row["access_token"],
                    "refresh_token": row["refresh_token"],
                },
                row["updated_at"],
            )
        access_token, refresh_token, updated_at = row
        return (
            {"access_token": access_token, "refresh_token": refresh_token},
            updated_at,
        )

    def _try_lock(self, conn, wait_seconds):
        """Poll ``pg_try_advisory_lock`` until acquired or the wait expires."""
        deadline = time.monotonic() + max(0.0, wait_seconds)
        while True:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_try_advisory_lock(%s)", (ROTATION_LOCK_KEY,)
                )
                row = cur.fetchone()
            if row and row[0]:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(LOCK_POLL_SECONDS)

    @contextmanager
    def rotation_guard(self, *, wait_seconds=LOCK_WAIT_SECONDS):
        """
        Hold the cross-process rotation lock for one refresh.

        Yields True when this process may refresh, False when another process
        kept the lock for longer than ``wait_seconds`` (the caller must then
        skip, not refresh). Raises ``RotationLockUnavailable`` when Postgres
        cannot be reached - fail closed, because a refresh without a durable
        write is exactly the grant loss this prevents.

        Read-only and file storage never lock: only production rotates, and
        the file path is single-process local development.
        """
        if self.readonly or self.storage_type != "database":
            yield True
            return

        conn = None
        try:
            conn = self._lock_factory()
            acquired = self._try_lock(conn, wait_seconds)
        except Exception as e:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            raise RotationLockUnavailable(str(e)) from e

        if not acquired:
            conn.close()
            yield False
            return

        try:
            yield True
        finally:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT pg_advisory_unlock(%s)", (ROTATION_LOCK_KEY,)
                    )
            except Exception as e:
                logger.warning(f"Could not release the rotation lock: {e}")
            finally:
                conn.close()

    def initialize_from_env(self) -> bool:
        """
        Initialize token storage from environment variables if it doesn't exist
        
        For database: Seeds the database with initial tokens
        For file: Creates token file from env vars
        
        Returns:
            True if successful or storage already exists
        """
        # Check if tokens already exist in durable storage (ignore the env
        # fallback: an env seed is exactly what should be written here).
        existing_tokens = self.load_stored_tokens()
        if existing_tokens:
            logger.info("Tokens already exist in storage, skipping initialization from env")
            return True
        
        # Get tokens from environment
        access_token = os.environ.get("FORTNOX_ACCESS_TOKEN")
        refresh_token = os.environ.get("FORTNOX_REFRESH_TOKEN")
        
        if not access_token or not refresh_token:
            logger.warning("Missing FORTNOX_ACCESS_TOKEN or FORTNOX_REFRESH_TOKEN in environment")
            logger.warning("Cannot initialize storage from environment variables")
            return False
        
        if self.readonly:
            logger.warning("⚠️  Cannot initialize tokens in read-only mode")
            logger.warning("   Tokens must be initialized by production environment first")
            return False
        
        logger.info(f"Initializing {self.storage_type} storage from environment variables...")
        return self.save_tokens(access_token, refresh_token)
    
    def get_refresh_token(self) -> Optional[str]:
        """Get the current refresh token"""
        tokens = self.load_tokens()
        return tokens.get('refresh_token') if tokens else None
    
    def get_access_token(self) -> Optional[str]:
        """Get the current access token"""
        tokens = self.load_tokens()
        return tokens.get('access_token') if tokens else None
    
    def get_storage_info(self) -> Dict[str, str]:
        """Get information about current storage configuration"""
        info = {
            'storage_type': self.storage_type,
            'readonly': str(self.readonly),
            'environment': os.getenv('ENVIRONMENT', 'unknown')
        }
        
        if USE_DATABASE:
            # Mask sensitive parts of DATABASE_URL
            db_url = DATABASE_URL[:30] + '...' if DATABASE_URL and len(DATABASE_URL) > 30 else 'None'
            info['database_url'] = db_url
        else:
            info['token_file'] = str(self.token_file)
        
        return info
