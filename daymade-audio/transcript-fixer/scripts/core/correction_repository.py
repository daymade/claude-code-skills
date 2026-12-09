#!/usr/bin/env python3
"""
Correction Repository - SQLite Data Access Layer

SINGLE RESPONSIBILITY: Manage database operations with ACID guarantees

Thread-safe, transactional, and follows Repository pattern.
All database operations are atomic and properly handle errors.
"""

from __future__ import annotations

import sqlite3
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union
from contextlib import contextmanager
from dataclasses import dataclass

from .connection_pool import ConnectionPool
from .defaults import SYSTEM_CONFIG_DEFAULTS

# CRITICAL FIX: Import domain validation (SQL injection prevention)
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from utils.domain_validator import (
    validate_correction_inputs,
    validate_confidence,
    ValidationError as DomainValidationError
)

logger = logging.getLogger(__name__)


def normalize_domains(domain: Optional[Union[str, List[str]]]) -> Optional[List[str]]:
    """Normalize a --domain value to an ordered, de-duplicated list.

    The CLI accepts comma-separated domains ("huawei,huawei_lvdian"); library
    callers may already pass a list. None / empty-after-cleaning -> None, so
    every downstream branch keeps its historical "no filter" shape. Order is
    preserved because callers use the first entry as the primary domain for
    write-side attributions.
    """
    if domain is None:
        return None
    raw = [domain] if isinstance(domain, str) else list(domain)
    out: List[str] = []
    for piece in raw:
        for name in str(piece).split(","):
            name = name.strip()
            if name and name not in out:
                out.append(name)
    # "all" is the documented alias for "no filter — every rule in the
    # library" (the hint text itself says "run without --domain to use all N
    # rules", and project configs declare `domain: all` for exactly this).
    # Previously it fell through as a literal domain name, matched zero
    # rules, and exited 0 with input_unchanged — a silent no-op that looked
    # like a clean run (observed 2026-08-17: `--domain all` returned
    # applied=0/input_unchanged=true alongside the hint).
    if any(n.lower() == "all" for n in out):
        return None
    return out or None


@dataclass
class Correction:
    """Correction entity"""
    id: Optional[int]
    from_text: str
    to_text: str
    domain: str
    source: str  # 'manual' | 'learned' | 'imported'
    confidence: float
    added_by: Optional[str]
    added_at: str
    usage_count: int
    last_used: Optional[str]
    notes: Optional[str]
    is_active: bool


@dataclass
class ContextRule:
    """Context-aware rule entity"""
    id: Optional[int]
    pattern: str
    replacement: str
    description: Optional[str]
    priority: int
    is_active: bool
    added_at: str
    added_by: Optional[str]


@dataclass
class LearnedSuggestion:
    """Learned pattern suggestion"""
    id: Optional[int]
    from_text: str
    to_text: str
    domain: str
    frequency: int
    confidence: float
    first_seen: str
    last_seen: str
    status: str  # 'pending' | 'approved' | 'rejected'
    reviewed_at: Optional[str]
    reviewed_by: Optional[str]


class DatabaseError(Exception):
    """Base exception for database errors"""
    pass


class ValidationError(DatabaseError):
    """Data validation error"""
    pass


class CorrectionRepository:
    """
    Thread-safe repository for correction storage using SQLite.

    Features:
    - ACID transactions
    - Connection pooling
    - Prepared statements (SQL injection prevention)
    - Comprehensive error handling
    - Audit logging
    """

    def __init__(
        self,
        db_path: Path,
        max_connections: int = 5,
        initialize_schema: bool = True,
        readonly: bool = False,
    ):
        """
        Initialize repository with database path.

        CRITICAL FIX: Now uses thread-safe connection pool instead of
        unsafe ThreadLocal + check_same_thread=False pattern.

        Args:
            db_path: Path to SQLite database file
            max_connections: Maximum connections in pool (default: 5)
            initialize_schema: Ensure/migrate the schema on construction.
                State-management commands may disable this so an invalid
                database cannot be modified before validation.

        Raises:
            ValueError: If max_connections < 1
            FileNotFoundError: If db_path parent doesn't exist
        """
        self.db_path = Path(db_path)

        # CRITICAL FIX: Replace unsafe ThreadLocal with connection pool
        # OLD: self._local = threading.local() + check_same_thread=False
        # NEW: Proper connection pool with thread safety enforced
        self._pool = ConnectionPool(
            db_path=self.db_path,
            max_connections=max_connections,
            readonly=readonly,
        )

        if initialize_schema and not readonly:
            self._ensure_database_exists()

        logger.info(f"Repository initialized with {max_connections} max connections")

    @contextmanager
    def _transaction(self):
        """
        Context manager for database transactions.

        CRITICAL FIX: Now uses connection from pool, ensuring thread safety.

        Provides ACID guarantees:
        - Atomicity: All or nothing
        - Consistency: Constraints enforced
        - Isolation: Serializable by default
        - Durability: Changes persisted to disk

        Yields:
            sqlite3.Connection: Database connection from pool

        Raises:
            DatabaseError: If transaction fails
            PoolExhaustedError: If no connection available
        """
        with self._pool.get_connection() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")  # Acquire write lock immediately
                yield conn
                conn.commit()
            except DatabaseError:
                conn.rollback()
                raise
            except Exception as e:
                conn.rollback()
                logger.error(f"Transaction rolled back: {e}", exc_info=True)
                raise DatabaseError(f"Database operation failed: {e}") from e

    def _ensure_database_exists(self) -> None:
        """Create database schema if not exists."""
        schema_path = Path(__file__).parent / "schema.sql"

        if not schema_path.exists():
            raise FileNotFoundError(f"Schema file not found: {schema_path}")

        with open(schema_path, 'r', encoding='utf-8') as f:
            schema_sql = f.read()

        with self._transaction() as conn:
            conn.executescript(schema_sql)

        self._migrate_correction_change_metadata()

        # Write canonical defaults from Python SSOT (idempotent).
        # This replaces the historical schema.sql INSERT OR IGNORE block so
        # default values are defined in exactly one place: core.defaults.
        self._initialize_system_config()

        logger.info(f"Database initialized: {self.db_path}")

    def _migrate_correction_change_metadata(self) -> None:
        """Add audit/learning metadata to databases created by older releases."""
        additions = {
            "change_type": "TEXT NOT NULL DEFAULT 'unknown'",
            "learnable": "BOOLEAN NOT NULL DEFAULT 1 CHECK(learnable IN (0, 1))",
            "confidence": (
                "REAL CHECK(confidence IS NULL OR "
                "(confidence >= 0.0 AND confidence <= 1.0))"
            ),
            "model": "TEXT",
        }
        with self._transaction() as conn:
            existing = {
                row[1]
                for row in conn.execute(
                    "PRAGMA table_info(correction_changes)"
                ).fetchall()
            }
            needs_legacy_backfill = (
                "change_type" not in existing or "learnable" not in existing
            )
            for column, declaration in additions.items():
                if column not in existing:
                    conn.execute(
                        f"ALTER TABLE correction_changes ADD COLUMN "
                        f"{column} {declaration}"
                    )

            # Older rows had no learnability field. Backfill unsafe shapes in
            # Python so Unicode letters/digits are handled correctly too;
            # SQLite's built-in character classes are ASCII-only.
            rows = (
                conn.execute(
                    """
                    SELECT id, from_text, to_text, change_type
                    FROM correction_changes
                    WHERE rule_type = 'ai' AND learnable = 1
                    """
                ).fetchall()
                if needs_legacy_backfill
                else []
            )
            for row_id, from_text, to_text, change_type in rows:
                compact_from = "".join(from_text.split()).casefold()
                compact_to = "".join(to_text.split()).casefold()
                unsafe = (
                    not from_text.strip()
                    or not to_text.strip()
                    or compact_from == compact_to
                    or not any(char.isalnum() for char in from_text)
                    or not any(char.isalnum() for char in to_text)
                )
                if unsafe:
                    normalized_type = (
                        "formatting"
                        if change_type == "unknown" and compact_from == compact_to
                        else change_type
                    )
                    conn.execute(
                        """
                        UPDATE correction_changes
                        SET learnable = 0, change_type = ?
                        WHERE id = ?
                        """,
                        (normalized_type, row_id),
                    )

            # Older schemas recorded one model per run in correction_history.
            # Carry that best available provenance into each migrated detail;
            # new runs store the actual per-change primary/fallback model.
            conn.execute(
                """
                UPDATE correction_changes
                SET model = (
                    SELECT h.model
                    FROM correction_history h
                    WHERE h.id = correction_changes.history_id
                )
                WHERE model IS NULL
                  AND EXISTS (
                    SELECT 1
                    FROM correction_history h
                    WHERE h.id = correction_changes.history_id
                      AND h.model IS NOT NULL
                  )
                """
            )
    def _initialize_system_config(self) -> None:
        """Insert or ignore canonical system_config defaults."""
        values = [
            (key, value, value_type, description)
            for key, (value, value_type, description) in SYSTEM_CONFIG_DEFAULTS.items()
        ]
        with self._transaction() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO system_config (key, value, value_type, description)
                VALUES (?, ?, ?, ?)
                """,
                values,
            )
        logger.debug("system_config defaults initialized")

    # ==================== Correction Operations ====================

    def add_correction(
        self,
        from_text: str,
        to_text: str,
        domain: str = "general",
        source: str = "manual",
        confidence: float = 1.0,
        added_by: Optional[str] = None,
        notes: Optional[str] = None,
        force: bool = False,
        update_existing: bool = True,
        requires_corpus_check: bool = False,
    ) -> int:
        """
        Add a new correction with full validation.

        CRITICAL FIX: Now validates all inputs to prevent SQL injection
        and DoS attacks via excessively long inputs.

        Args:
            from_text: Original (incorrect) text
            to_text: Corrected text
            domain: Correction domain
            source: Origin of correction
            confidence: Confidence score (0.0-1.0)
            added_by: User who added it
            notes: Optional notes
            update_existing: Whether a duplicate active row may be updated.
                Automated learning passes False so a concurrent human write
                cannot be overwritten between its read and insert.
            requires_corpus_check: Whether CLI callers must also retain
                ``--check-corpus --corpus <dir>`` when re-running with ``--force``.

        Returns:
            ID of inserted correction

        Raises:
            ValidationError: If validation fails
            DatabaseError: If database operation fails
        """
        # CRITICAL FIX: Validate all inputs before touching database
        try:
            from_text, to_text, domain, source, notes, added_by = \
                validate_correction_inputs(from_text, to_text, domain, source, notes, added_by)
            confidence = validate_confidence(confidence)
        except DomainValidationError as e:
            raise ValidationError(str(e)) from e

        with self._transaction() as conn:
            try:
                cursor = conn.execute("""
                    INSERT INTO corrections
                    (from_text, to_text, domain, source, confidence, added_by, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (from_text, to_text, domain, source, confidence, added_by, notes))

                correction_id = cursor.lastrowid

                # Audit log
                self._audit_log(
                    conn,
                    action="add_correction",
                    entity_type="correction",
                    entity_id=correction_id,
                    user=added_by,
                    details=f"Added: '{from_text}' → '{to_text}' (domain: {domain})"
                )

                logger.info(f"Added correction ID {correction_id}: {from_text} → {to_text}")
                return correction_id

            except sqlite3.IntegrityError as e:
                if "UNIQUE constraint failed" in str(e):
                    # A row for (from_text, domain) already exists. Query it
                    # WITHOUT filtering on is_active so a soft-deleted (e.g.
                    # false-positive-disabled) row is handled deliberately rather
                    # than crashing: the old code updated only is_active=1 rows and
                    # then raised a misleading "Correction not found" when the
                    # existing row was disabled.
                    row = conn.execute("""
                        SELECT id, to_text, is_active, notes, added_at
                        FROM corrections
                        WHERE from_text = ? AND domain = ?
                    """, (from_text, domain)).fetchone()

                    if row is None:
                        # UNIQUE fired but no matching row — a genuine integrity error.
                        raise ValidationError(f"Integrity constraint violated: {e}") from e

                    existing_id, old_to_text, is_active, old_notes, old_added_at = row

                    if not update_existing:
                        raise ValidationError(
                            f"Correction '{from_text}' already exists in domain "
                            f"'{domain}'; refusing automated overwrite"
                        )

                    # A disabled row is a deliberate signal (typically a reported
                    # false positive). Do not silently resurrect it — require force.
                    if not is_active and not force:
                        detail = (
                            f"Correction '{from_text}' -> '{old_to_text}' exists in "
                            f"domain '{domain}' but is DISABLED"
                        )
                        if old_notes:
                            detail += f" ({old_notes})"
                        if old_added_at:
                            detail += f", added {old_added_at}"
                        rerun_hint = (
                            "re-run with --force and keep --check-corpus --corpus <dir>."
                            if requires_corpus_check
                            else "re-run with --force."
                        )
                        raise ValidationError(
                            detail
                            + f".\nTo reactivate it with target '{to_text}', {rerun_hint}"
                        )

                    reactivated = not is_active
                    conn.execute("""
                        UPDATE corrections
                        SET to_text = ?, source = ?, confidence = ?,
                            added_by = ?, notes = ?, added_at = CURRENT_TIMESTAMP,
                            is_active = 1
                        WHERE id = ?
                    """, (to_text, source, confidence, added_by, notes, existing_id))

                    verb = "Reactivated" if reactivated else "Updated"
                    self._audit_log(
                        conn,
                        action="reactivate_correction" if reactivated else "update_correction",
                        entity_type="correction",
                        entity_id=existing_id,
                        user=added_by,
                        details=(
                            f"{verb}: '{from_text}' → '{to_text}' (domain: {domain})"
                            + (f" [was disabled: → '{old_to_text}']" if reactivated else "")
                        )
                    )
                    logger.info(f"{verb} correction ID {existing_id}: {from_text} → {to_text}")
                    return existing_id
                raise ValidationError(f"Integrity constraint violated: {e}") from e

    def get_correction(self, from_text: str, domain: str = "general") -> Optional[Correction]:
        """Get a specific correction."""
        with self._pool.get_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM corrections
                WHERE from_text = ? AND domain = ? AND is_active = 1
            """, (from_text, domain))

            row = cursor.fetchone()
            return self._row_to_correction(row) if row else None

    def get_all_corrections(self, domain: Optional[Union[str, List[str]]] = None, active_only: bool = True) -> List[Correction]:
        """Get all corrections, optionally filtered by domain.

        `domain` accepts a single domain name or a list of names (the CLI's
        comma-separated --domain arrives as a list). A list loads the union —
        the stage-1 use case is sibling project domains whose vocabularies
        belong to the same transcripts (e.g. a project domain plus its
        hyphenated spin-offs) and should fire in one pass, not one rerun each.
        """
        domains = normalize_domains(domain)
        with self._pool.get_connection() as conn:
            if domains:
                placeholders = ", ".join("?" for _ in domains)
                active_clause = " AND is_active = 1" if active_only else ""
                cursor = conn.execute(
                    f"""
                        SELECT * FROM corrections
                        WHERE domain IN ({placeholders}){active_clause}
                        ORDER BY LENGTH(from_text) DESC, from_text
                    """,
                    tuple(domains),
                )
            else:
                if active_only:
                    cursor = conn.execute("""
                        SELECT * FROM corrections
                        WHERE is_active = 1
                        ORDER BY domain, LENGTH(from_text) DESC, from_text
                    """)
                else:
                    cursor = conn.execute("""
                        SELECT * FROM corrections
                        ORDER BY domain, LENGTH(from_text) DESC, from_text
                    """)

            return [self._row_to_correction(row) for row in cursor.fetchall()]

    def get_context_rule_rows(self, domains=None, active_only=True):
        """Original context-rule selection, including disabled rows for overlays."""
        with self._pool.get_connection() as conn:
            columns = {r[1] for r in conn.execute("PRAGMA table_info(context_rules)")}
            clauses, values = [], []
            if active_only:
                clauses.append("is_active = 1")
            if "domain" in columns and domains:
                clauses.append("(domain IS NULL OR domain IN (" + ",".join("?" for _ in domains) + "))")
                values.extend(domains)
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            rows = [dict(row) for row in conn.execute(
                "SELECT * FROM context_rules" + where + " ORDER BY priority DESC", values)]
            for row in rows:
                row.setdefault("domain", None)  # Legacy schemas carry only global rules.
            return rows

    def get_shared_vetoes(self):
        """Read exact-pair shared-source feedback from the existing native audit."""
        with self._pool.get_connection() as conn:
            rows = conn.execute("SELECT details FROM audit_log WHERE action='suppress_shared_pair'").fetchall()
        values = []
        for row in rows:
            detail = json.loads(row[0])
            if not all(isinstance(detail.get(k), str) and detail[k] for k in ("from_text", "to_text", "domain", "source_ref")):
                raise ValidationError("shared feedback audit identity is incomplete")
            values.append(detail)
        return values

    def suppress_shared_pair(self, correction, source_ref, reported_by):
        """Record a native exact-pair veto without treating a foreign ID as local."""
        with self._transaction() as conn:
            existing = conn.execute(
                "SELECT to_text,is_active FROM corrections WHERE from_text=? AND domain=?",
                (correction.from_text, correction.domain)).fetchone()
            if existing is not None and existing[1]:
                return False  # Active native decisions win and use the native path.
            details = json.dumps({"source_ref": source_ref,
                "source_native_id": getattr(correction, "source_native_id", None),
                "from_text": correction.from_text, "to_text": correction.to_text, "domain": correction.domain})
            native_id = None
            if existing is None:
                cursor = conn.execute(
                    "INSERT INTO corrections(from_text,to_text,domain,source,confidence,added_by,notes,is_active) "
                    "VALUES(?,?,?,'manual',0.1,?,?,0)",
                    (correction.from_text, correction.to_text, correction.domain, reported_by,
                     "Shared-source false positive: " + source_ref))
                native_id = cursor.lastrowid
            self._audit_log(conn, action="suppress_shared_pair", entity_type="correction",
                entity_id=native_id, user=reported_by, details=details)
        return True

    def get_corrections_dict(self, domain: str = "general") -> Dict[str, str]:
        """Get corrections as a simple dictionary for processing."""
        corrections = self.get_all_corrections(domain=domain, active_only=True)
        return {c.from_text: c.to_text for c in corrections}

    def update_correction(
        self,
        from_text: str,
        to_text: str,
        domain: str = "general",
        updated_by: Optional[str] = None
    ) -> int:
        """Update an existing correction."""
        with self._transaction() as conn:
            cursor = conn.execute("""
                UPDATE corrections
                SET to_text = ?, added_at = CURRENT_TIMESTAMP
                WHERE from_text = ? AND domain = ? AND is_active = 1
            """, (to_text, from_text, domain))

            if cursor.rowcount == 0:
                raise ValidationError(f"Correction not found: {from_text} in domain {domain}")

            # Audit log
            self._audit_log(
                conn,
                action="update_correction",
                entity_type="correction",
                user=updated_by,
                details=f"Updated: '{from_text}' → '{to_text}' (domain: {domain})"
            )

            logger.info(f"Updated correction: {from_text} → {to_text}")
            return cursor.rowcount

    def delete_correction(self, from_text: str, domain: str = "general", deleted_by: Optional[str] = None) -> bool:
        """Soft delete a correction (mark as inactive)."""
        with self._transaction() as conn:
            cursor = conn.execute("""
                UPDATE corrections
                SET is_active = 0
                WHERE from_text = ? AND domain = ? AND is_active = 1
            """, (from_text, domain))

            if cursor.rowcount > 0:
                self._audit_log(
                    conn,
                    action="delete_correction",
                    entity_type="correction",
                    user=deleted_by,
                    details=f"Deleted: '{from_text}' (domain: {domain})"
                )
                logger.info(f"Deleted correction: {from_text}")
                return True
            return False

    def increment_usage(self, from_text: str, domain: str = "general") -> None:
        """Increment usage count for a correction."""
        with self._transaction() as conn:
            conn.execute("""
                UPDATE corrections
                SET usage_count = usage_count + 1,
                    last_used = CURRENT_TIMESTAMP
                WHERE from_text = ? AND domain = ? AND is_active = 1
            """, (from_text, domain))

    # ==================== Bulk Operations ====================

    def bulk_import_corrections(
        self,
        corrections: Dict[str, str],
        domain: str = "general",
        source: str = "imported",
        imported_by: Optional[str] = None,
        merge: bool = True
    ) -> Tuple[int, int, int]:
        """
        Bulk import corrections with conflict resolution.

        Returns:
            Tuple of (inserted_count, updated_count, skipped_count)
        """
        inserted, updated, skipped = 0, 0, 0

        with self._transaction() as conn:
            for from_text, to_text in corrections.items():
                try:
                    if merge:
                        # Check if exists
                        cursor = conn.execute("""
                            SELECT id, to_text FROM corrections
                            WHERE from_text = ? AND domain = ? AND is_active = 1
                        """, (from_text, domain))
                        existing = cursor.fetchone()

                        if existing:
                            if existing['to_text'] != to_text:
                                # Update
                                conn.execute("""
                                    UPDATE corrections
                                    SET to_text = ?, source = ?, added_at = CURRENT_TIMESTAMP
                                    WHERE from_text = ? AND domain = ? AND is_active = 1
                                """, (to_text, source, from_text, domain))
                                updated += 1
                            else:
                                skipped += 1
                        else:
                            # Insert
                            conn.execute("""
                                INSERT INTO corrections
                                (from_text, to_text, domain, source, confidence, added_by)
                                VALUES (?, ?, ?, ?, 1.0, ?)
                            """, (from_text, to_text, domain, source, imported_by))
                            inserted += 1
                    else:
                        # Replace mode: just insert
                        conn.execute("""
                            INSERT OR REPLACE INTO corrections
                            (from_text, to_text, domain, source, confidence, added_by)
                            VALUES (?, ?, ?, ?, 1.0, ?)
                        """, (from_text, to_text, domain, source, imported_by))
                        inserted += 1

                except sqlite3.Error as e:
                    logger.warning(f"Failed to import '{from_text}': {e}")
                    skipped += 1

            # Audit log
            self._audit_log(
                conn,
                action="bulk_import",
                entity_type="correction",
                user=imported_by,
                details=f"Imported {inserted} new, updated {updated}, skipped {skipped} (domain: {domain})"
            )

        logger.info(f"Bulk import: {inserted} inserted, {updated} updated, {skipped} skipped")
        return (inserted, updated, skipped)

    # ==================== Helper Methods ====================

    def _row_to_correction(self, row: sqlite3.Row) -> Correction:
        """Convert database row to Correction object."""
        return Correction(
            id=row['id'],
            from_text=row['from_text'],
            to_text=row['to_text'],
            domain=row['domain'],
            source=row['source'],
            confidence=row['confidence'],
            added_by=row['added_by'],
            added_at=row['added_at'],
            usage_count=row['usage_count'],
            last_used=row['last_used'],
            notes=row['notes'],
            is_active=bool(row['is_active'])
        )

    def _audit_log(
        self,
        conn: sqlite3.Connection,
        action: str,
        entity_type: str,
        entity_id: Optional[int] = None,
        user: Optional[str] = None,
        details: Optional[str] = None,
        success: bool = True,
        error_message: Optional[str] = None
    ) -> None:
        """Write audit log entry."""
        conn.execute("""
            INSERT INTO audit_log (action, entity_type, entity_id, user, details, success, error_message)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (action, entity_type, entity_id, user, details, success, error_message))

    def close(self) -> None:
        """
        Close all database connections in pool.

        CRITICAL FIX: Now closes connection pool properly.

        Call this on application shutdown to ensure clean cleanup.
        After calling, repository cannot be used anymore.
        """
        logger.info("Closing database connection pool")
        self._pool.close_all()

    def get_pool_statistics(self):
        """
        Get connection pool statistics for monitoring.

        Returns:
            PoolStatistics with current state

        Useful for:
        - Health checks
        - Monitoring dashboards
        - Debugging connection issues
        """
        return self._pool.get_statistics()
