from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from lecturevault.config import GroundedQAConfig
from lecturevault.db.connection import open_connection, transaction
from lecturevault.db.repository import LectureVaultRepository, new_pk, utc_now_iso

from .backend import GroundedQABackend
from .models import GroundedQAResult
from .service import GroundedQAService


SESSION_CONTRACT_VERSION = "stage1341-conversation-session-v1"
DIRECT_RESOLVER_VERSION = "stage1341-direct-resolver-v1"
DIRECT_RESOLVER_PROMPT_VERSION = "none"


@dataclass(frozen=True)
class StoredQASession:
    qa_session_pk: str
    search_corpus_run_pk: str
    default_lecture_id: str | None
    contract_version: str
    status: str
    created_at: str
    updated_at: str
    closed_at: str | None


@dataclass(frozen=True)
class StoredQATurn:
    qa_turn_pk: str
    qa_session_pk: str
    turn_number: int
    user_message: str
    lecture_id: str | None
    qa_run_pk: str | None
    status: str
    error_code: str | None
    error_message: str | None
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class StoredTurnResolution:
    qa_turn_resolution_pk: str
    qa_turn_pk: str
    resolution_mode: str
    resolver_version: str
    resolver_prompt_version: str
    original_message: str
    resolved_question: str | None
    context_snapshot_json: str
    resolver_output_json: str | None
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    request_ids_json: str
    created_at: str


@dataclass(frozen=True)
class ConversationalTurnResult:
    session: StoredQASession
    turn: StoredQATurn
    resolution: StoredTurnResolution
    qa_result: GroundedQAResult


class QASessionStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    @staticmethod
    def _session(row) -> StoredQASession:
        return StoredQASession(**dict(row))

    @staticmethod
    def _turn(row) -> StoredQATurn:
        return StoredQATurn(**dict(row))

    @staticmethod
    def _resolution(row) -> StoredTurnResolution:
        return StoredTurnResolution(**dict(row))

    def create_session(
        self, *, search_corpus_run_pk: str, default_lecture_id: str | None = None,
    ) -> StoredQASession:
        now = utc_now_iso()
        pk = new_pk("qasession")
        with transaction(self.db_path) as conn:
            corpus = conn.execute(
                "SELECT status FROM search_corpus_runs WHERE search_corpus_run_pk=?",
                (search_corpus_run_pk,),
            ).fetchone()
            if corpus is None or corpus["status"] != "COMPLETED":
                raise KeyError(f"Completed search corpus not found: {search_corpus_run_pk}")
            if default_lecture_id:
                row = conn.execute(
                    """SELECT 1 FROM search_corpus_memberships m
                       JOIN lectures l ON l.lecture_pk=m.lecture_pk
                       WHERE m.search_corpus_run_pk=? AND l.lecture_id=?""",
                    (search_corpus_run_pk, default_lecture_id),
                ).fetchone()
                if row is None:
                    raise KeyError(
                        f"Lecture is not in search corpus {search_corpus_run_pk}: {default_lecture_id}"
                    )
            conn.execute(
                """INSERT INTO grounded_qa_sessions(
                       qa_session_pk, search_corpus_run_pk, default_lecture_id,
                       contract_version, status, created_at, updated_at, closed_at
                   ) VALUES (?, ?, ?, ?, 'ACTIVE', ?, ?, NULL)""",
                (pk, search_corpus_run_pk, default_lecture_id, SESSION_CONTRACT_VERSION, now, now),
            )
            row = conn.execute(
                "SELECT * FROM grounded_qa_sessions WHERE qa_session_pk=?", (pk,)
            ).fetchone()
        return self._session(row)

    def get_session(self, qa_session_pk: str) -> StoredQASession | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM grounded_qa_sessions WHERE qa_session_pk=?", (qa_session_pk,)
            ).fetchone()
        return None if row is None else self._session(row)

    def list_sessions(self, *, course_pk: str | None = None, limit: int = 50) -> tuple[StoredQASession, ...]:
        with open_connection(self.db_path) as conn:
            if course_pk is None:
                rows = conn.execute(
                    """SELECT * FROM grounded_qa_sessions
                       ORDER BY created_at DESC, qa_session_pk DESC LIMIT ?""",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT s.* FROM grounded_qa_sessions s
                       JOIN search_corpus_runs c ON c.search_corpus_run_pk=s.search_corpus_run_pk
                       WHERE c.course_pk=?
                       ORDER BY s.created_at DESC, s.qa_session_pk DESC LIMIT ?""",
                    (course_pk, limit),
                ).fetchall()
        return tuple(self._session(row) for row in rows)

    def close_session(self, qa_session_pk: str) -> StoredQASession:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM grounded_qa_sessions WHERE qa_session_pk=?", (qa_session_pk,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Q&A session not found: {qa_session_pk}")
            if row["status"] == "ACTIVE":
                conn.execute(
                    """UPDATE grounded_qa_sessions
                       SET status='CLOSED', updated_at=?, closed_at=?
                       WHERE qa_session_pk=?""",
                    (now, now, qa_session_pk),
                )
            row = conn.execute(
                "SELECT * FROM grounded_qa_sessions WHERE qa_session_pk=?", (qa_session_pk,)
            ).fetchone()
        return self._session(row)

    def create_direct_turn(
        self, *, qa_session_pk: str, user_message: str, lecture_id: str | None,
    ) -> tuple[StoredQATurn, StoredTurnResolution]:
        message = user_message.strip()
        if not message:
            raise ValueError("Session message must not be blank")
        now = utc_now_iso()
        turn_pk = new_pk("qaturn")
        resolution_pk = new_pk("qaturnres")
        with transaction(self.db_path) as conn:
            session = conn.execute(
                "SELECT * FROM grounded_qa_sessions WHERE qa_session_pk=?", (qa_session_pk,)
            ).fetchone()
            if session is None:
                raise KeyError(f"Q&A session not found: {qa_session_pk}")
            if session["status"] != "ACTIVE":
                raise RuntimeError(f"Q&A session is not active: {qa_session_pk}")
            effective_lecture_id = lecture_id if lecture_id is not None else session["default_lecture_id"]
            if effective_lecture_id:
                member = conn.execute(
                    """SELECT 1 FROM search_corpus_memberships m
                       JOIN lectures l ON l.lecture_pk=m.lecture_pk
                       WHERE m.search_corpus_run_pk=? AND l.lecture_id=?""",
                    (session["search_corpus_run_pk"], effective_lecture_id),
                ).fetchone()
                if member is None:
                    raise KeyError(
                        f"Lecture is not in session corpus {session['search_corpus_run_pk']}: {effective_lecture_id}"
                    )
            number = conn.execute(
                "SELECT COALESCE(MAX(turn_number), 0) + 1 FROM grounded_qa_session_turns WHERE qa_session_pk=?",
                (qa_session_pk,),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO grounded_qa_session_turns(
                       qa_turn_pk, qa_session_pk, turn_number, user_message, lecture_id,
                       qa_run_pk, status, error_code, error_message, created_at, completed_at
                   ) VALUES (?, ?, ?, ?, ?, NULL, 'PREPARED', NULL, NULL, ?, NULL)""",
                (turn_pk, qa_session_pk, number, message, effective_lecture_id, now),
            )
            conn.execute(
                """INSERT INTO grounded_qa_turn_resolutions(
                       qa_turn_resolution_pk, qa_turn_pk, resolution_mode,
                       resolver_version, resolver_prompt_version, original_message,
                       resolved_question, context_snapshot_json, resolver_output_json,
                       provider_call_count, input_tokens, output_tokens, estimated_cost_usd,
                       request_ids_json, created_at
                   ) VALUES (?, ?, 'DIRECT', ?, ?, ?, ?, '{}', NULL, 0, 0, 0, 0.0, '[]', ?)""",
                (
                    resolution_pk, turn_pk, DIRECT_RESOLVER_VERSION,
                    DIRECT_RESOLVER_PROMPT_VERSION, message, message, now,
                ),
            )
            conn.execute(
                "UPDATE grounded_qa_sessions SET updated_at=? WHERE qa_session_pk=?",
                (now, qa_session_pk),
            )
            turn = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (turn_pk,)
            ).fetchone()
            resolution = conn.execute(
                "SELECT * FROM grounded_qa_turn_resolutions WHERE qa_turn_pk=?", (turn_pk,)
            ).fetchone()
        return self._turn(turn), self._resolution(resolution)

    def complete_turn(self, qa_turn_pk: str, qa_run_pk: str) -> StoredQATurn:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (qa_turn_pk,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Q&A turn not found: {qa_turn_pk}")
            if row["status"] != "PREPARED":
                raise RuntimeError(f"Q&A turn is immutable after PREPARED: {qa_turn_pk}")
            qa_run = conn.execute(
                "SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?", (qa_run_pk,)
            ).fetchone()
            if qa_run is None or qa_run["status"] != "COMPLETED":
                raise RuntimeError(f"Completed Q&A run required for session turn: {qa_run_pk}")
            conn.execute(
                """UPDATE grounded_qa_session_turns
                   SET qa_run_pk=?, status='COMPLETED', completed_at=? WHERE qa_turn_pk=?""",
                (qa_run_pk, now, qa_turn_pk),
            )
            conn.execute(
                """UPDATE grounded_qa_sessions SET updated_at=?
                   WHERE qa_session_pk=(SELECT qa_session_pk FROM grounded_qa_session_turns WHERE qa_turn_pk=?)""",
                (now, qa_turn_pk),
            )
            row = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (qa_turn_pk,)
            ).fetchone()
        return self._turn(row)

    def fail_turn(self, qa_turn_pk: str, *, error_code: str, error_message: str) -> StoredQATurn:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (qa_turn_pk,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Q&A turn not found: {qa_turn_pk}")
            if row["status"] == "PREPARED":
                conn.execute(
                    """UPDATE grounded_qa_session_turns
                       SET status='FAILED', error_code=?, error_message=?, completed_at=?
                       WHERE qa_turn_pk=?""",
                    (error_code, error_message[:4000], now, qa_turn_pk),
                )
            row = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (qa_turn_pk,)
            ).fetchone()
        return self._turn(row)

    def list_turns(self, qa_session_pk: str) -> tuple[StoredQATurn, ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT * FROM grounded_qa_session_turns
                   WHERE qa_session_pk=? ORDER BY turn_number""",
                (qa_session_pk,),
            ).fetchall()
        return tuple(self._turn(row) for row in rows)

    def load_resolution(self, qa_turn_pk: str) -> StoredTurnResolution | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM grounded_qa_turn_resolutions WHERE qa_turn_pk=?", (qa_turn_pk,)
            ).fetchone()
        return None if row is None else self._resolution(row)


class ConversationalQAService:
    """Stage 13.4.1 session wrapper around the existing grounded Q&A service.

    This slice intentionally performs no conversational reference resolution.
    The stored DIRECT resolution is exactly the user's current message, so prior
    turns cannot become implicit answer evidence.
    """

    def __init__(
        self, *, repository: LectureVaultRepository, config: GroundedQAConfig,
        backend: GroundedQABackend,
    ):
        self.repository = repository
        self.config = config
        self.backend = backend
        self.store = QASessionStore(repository.db_path)
        self.qa = GroundedQAService(repository=repository, config=config, backend=backend)

    def start_session(
        self, *, search_corpus_run_pk: str, default_lecture_id: str | None = None,
    ) -> StoredQASession:
        return self.store.create_session(
            search_corpus_run_pk=search_corpus_run_pk,
            default_lecture_id=default_lecture_id,
        )

    def ask_direct(
        self, *, qa_session_pk: str, message: str,
        lecture_id: str | None = None, reuse: bool = True,
    ) -> ConversationalTurnResult:
        session = self.store.get_session(qa_session_pk)
        if session is None:
            raise KeyError(f"Q&A session not found: {qa_session_pk}")
        turn, resolution = self.store.create_direct_turn(
            qa_session_pk=qa_session_pk,
            user_message=message,
            lecture_id=lecture_id,
        )
        try:
            result = self.qa.ask(
                search_corpus_run_pk=session.search_corpus_run_pk,
                question=resolution.resolved_question or message,
                lecture_id=turn.lecture_id,
                reuse=reuse,
            )
            turn = self.store.complete_turn(turn.qa_turn_pk, result.qa_run_pk)
        except Exception as exc:
            self.store.fail_turn(
                turn.qa_turn_pk,
                error_code="GROUNDED_QA_FAILED",
                error_message=str(exc),
            )
            raise
        return ConversationalTurnResult(
            session=session,
            turn=turn,
            resolution=resolution,
            qa_result=result,
        )
