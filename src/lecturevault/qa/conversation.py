from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any

from lecturevault.config import GroundedQAConfig
from lecturevault.db.connection import open_connection, transaction
from lecturevault.db.repository import LectureVaultRepository, new_pk, utc_now_iso

from .backend import FOLLOWUP_RESOLVER_PROMPT_VERSION, GroundedQABackend
from .models import GroundedQAResult
from .service import GroundedQAService


SESSION_CONTRACT_VERSION = "stage1343-conversation-session-v3"
DIRECT_RESOLVER_VERSION = "stage1341-direct-resolver-v1"
DIRECT_RESOLVER_PROMPT_VERSION = "none"
FOLLOWUP_RESOLVER_VERSION = "stage1342-followup-resolver-v1"
DETERMINISTIC_FOLLOWUP_RESOLVER_VERSION = "stage1343-deterministic-followup-v1"
CLARIFICATION_RECOVERY_VERSION = "stage1343-clarification-recovery-v1"
MAX_CONTEXT_TURNS = 6
_CONTEXT_ROLES = {
    "USER_MESSAGE",
    "LECTURE_REFERENT",
    "CONCEPT_REFERENT",
    "RELATION_REFERENT",
}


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
class StoredTurnContextRef:
    qa_turn_context_ref_pk: str
    qa_turn_pk: str
    source_turn_pk: str
    position: int
    context_role: str
    referent_json: str
    created_at: str


@dataclass(frozen=True)
class ConversationalTurnResult:
    session: StoredQASession
    turn: StoredQATurn
    resolution: StoredTurnResolution
    qa_result: GroundedQAResult | None

    @property
    def clarification_question(self) -> str | None:
        if not self.resolution.resolver_output_json:
            return None
        try:
            payload = json.loads(self.resolution.resolver_output_json)
        except Exception:
            return None
        value = payload.get("clarification_question") if isinstance(payload, dict) else None
        return str(value).strip() if value else None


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

    @staticmethod
    def _context_ref(row) -> StoredTurnContextRef:
        return StoredTurnContextRef(**dict(row))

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

    def allowed_lecture_ids(self, search_corpus_run_pk: str) -> tuple[str, ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT l.lecture_id FROM search_corpus_memberships m
                   JOIN lectures l ON l.lecture_pk=m.lecture_pk
                   WHERE m.search_corpus_run_pk=? ORDER BY l.lecture_id""",
                (search_corpus_run_pk,),
            ).fetchall()
        return tuple(str(row[0]) for row in rows)

    def prepare_turn(
        self, *, qa_session_pk: str, user_message: str, lecture_id: str | None,
    ) -> StoredQATurn:
        message = user_message.strip()
        if not message:
            raise ValueError("Session message must not be blank")
        now = utc_now_iso()
        turn_pk = new_pk("qaturn")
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
                "UPDATE grounded_qa_sessions SET updated_at=? WHERE qa_session_pk=?",
                (now, qa_session_pk),
            )
            row = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (turn_pk,)
            ).fetchone()
        return self._turn(row)

    def save_resolution(
        self, *, qa_turn_pk: str, resolution_mode: str, resolver_version: str,
        resolver_prompt_version: str, original_message: str,
        resolved_question: str | None, context_snapshot: dict[str, Any],
        resolver_output: dict[str, Any] | None, provider_call_count: int,
        input_tokens: int | None, output_tokens: int | None,
        estimated_cost_usd: float | None, request_ids: tuple[str, ...],
        context_refs: tuple[dict[str, Any], ...] = (),
    ) -> StoredTurnResolution:
        if resolution_mode not in {"DIRECT", "CONTEXT_RESOLVED", "UNRESOLVED"}:
            raise ValueError(f"Unsupported resolution mode: {resolution_mode}")
        now = utc_now_iso()
        resolution_pk = new_pk("qaturnres")
        with transaction(self.db_path) as conn:
            turn = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (qa_turn_pk,)
            ).fetchone()
            if turn is None:
                raise KeyError(f"Q&A turn not found: {qa_turn_pk}")
            if conn.execute(
                "SELECT 1 FROM grounded_qa_turn_resolutions WHERE qa_turn_pk=?", (qa_turn_pk,)
            ).fetchone() is not None:
                raise RuntimeError(f"Q&A turn resolution already exists: {qa_turn_pk}")
            conn.execute(
                """INSERT INTO grounded_qa_turn_resolutions(
                       qa_turn_resolution_pk, qa_turn_pk, resolution_mode,
                       resolver_version, resolver_prompt_version, original_message,
                       resolved_question, context_snapshot_json, resolver_output_json,
                       provider_call_count, input_tokens, output_tokens, estimated_cost_usd,
                       request_ids_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    resolution_pk, qa_turn_pk, resolution_mode, resolver_version,
                    resolver_prompt_version, original_message, resolved_question,
                    json.dumps(context_snapshot, ensure_ascii=False, sort_keys=True),
                    None if resolver_output is None else json.dumps(resolver_output, ensure_ascii=False, sort_keys=True),
                    provider_call_count, input_tokens, output_tokens, estimated_cost_usd,
                    json.dumps(list(request_ids), ensure_ascii=False), now,
                ),
            )
            for pos, ref in enumerate(context_refs, start=1):
                source_turn_pk = str(ref["source_turn_pk"])
                role = str(ref["context_role"])
                if role not in _CONTEXT_ROLES:
                    raise ValueError(f"Unsupported context role: {role}")
                source = conn.execute(
                    """SELECT qa_session_pk, turn_number FROM grounded_qa_session_turns
                       WHERE qa_turn_pk=?""",
                    (source_turn_pk,),
                ).fetchone()
                if source is None or source["qa_session_pk"] != turn["qa_session_pk"] or source["turn_number"] >= turn["turn_number"]:
                    raise ValueError("Context refs must point to an earlier turn in the same session")
                conn.execute(
                    """INSERT INTO grounded_qa_turn_context_refs(
                           qa_turn_context_ref_pk, qa_turn_pk, source_turn_pk,
                           position, context_role, referent_json, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_pk("qaturnctx"), qa_turn_pk, source_turn_pk, pos, role,
                        json.dumps(ref.get("referent", {}), ensure_ascii=False, sort_keys=True), now,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM grounded_qa_turn_resolutions WHERE qa_turn_pk=?", (qa_turn_pk,)
            ).fetchone()
        return self._resolution(row)

    def create_direct_turn(
        self, *, qa_session_pk: str, user_message: str, lecture_id: str | None,
    ) -> tuple[StoredQATurn, StoredTurnResolution]:
        turn = self.prepare_turn(
            qa_session_pk=qa_session_pk, user_message=user_message, lecture_id=lecture_id,
        )
        resolution = self.save_resolution(
            qa_turn_pk=turn.qa_turn_pk,
            resolution_mode="DIRECT",
            resolver_version=DIRECT_RESOLVER_VERSION,
            resolver_prompt_version=DIRECT_RESOLVER_PROMPT_VERSION,
            original_message=turn.user_message,
            resolved_question=turn.user_message,
            context_snapshot={},
            resolver_output=None,
            provider_call_count=0,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=0.0,
            request_ids=(),
        )
        return turn, resolution

    def set_turn_lecture_id(self, qa_turn_pk: str, lecture_id: str) -> StoredQATurn:
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (qa_turn_pk,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Q&A turn not found: {qa_turn_pk}")
            if row["status"] != "PREPARED":
                raise RuntimeError(f"Q&A turn is immutable after PREPARED: {qa_turn_pk}")
            member = conn.execute(
                """SELECT 1 FROM grounded_qa_sessions s
                   JOIN search_corpus_memberships m ON m.search_corpus_run_pk=s.search_corpus_run_pk
                   JOIN lectures l ON l.lecture_pk=m.lecture_pk
                   WHERE s.qa_session_pk=? AND l.lecture_id=?""",
                (row["qa_session_pk"], lecture_id),
            ).fetchone()
            if member is None:
                raise KeyError(f"Lecture is not in session corpus: {lecture_id}")
            conn.execute(
                "UPDATE grounded_qa_session_turns SET lecture_id=? WHERE qa_turn_pk=?",
                (lecture_id, qa_turn_pk),
            )
            row = conn.execute(
                "SELECT * FROM grounded_qa_session_turns WHERE qa_turn_pk=?", (qa_turn_pk,),
            ).fetchone()
        return self._turn(row)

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
                conn.execute(
                    """UPDATE grounded_qa_sessions SET updated_at=?
                       WHERE qa_session_pk=?""",
                    (now, row["qa_session_pk"]),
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

    def list_context_refs(self, qa_turn_pk: str) -> tuple[StoredTurnContextRef, ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT * FROM grounded_qa_turn_context_refs
                   WHERE qa_turn_pk=? ORDER BY position""",
                (qa_turn_pk,),
            ).fetchall()
        return tuple(self._context_ref(row) for row in rows)

    def latest_unresolved_turn(self, qa_session_pk: str) -> tuple[StoredQATurn, StoredTurnResolution] | None:
        """Return the latest safely-unresolved turn, if it is the session tail."""
        with open_connection(self.db_path) as conn:
            turn_row = conn.execute(
                """SELECT * FROM grounded_qa_session_turns
                   WHERE qa_session_pk=? ORDER BY turn_number DESC LIMIT 1""",
                (qa_session_pk,),
            ).fetchone()
            if (
                turn_row is None
                or turn_row["status"] != "FAILED"
                or turn_row["error_code"] != "FOLLOWUP_UNRESOLVED"
            ):
                return None
            resolution_row = conn.execute(
                "SELECT * FROM grounded_qa_turn_resolutions WHERE qa_turn_pk=?",
                (turn_row["qa_turn_pk"],),
            ).fetchone()
        if resolution_row is None:
            return None
        return self._turn(turn_row), self._resolution(resolution_row)

    def prior_context(self, qa_session_pk: str, *, limit: int = MAX_CONTEXT_TURNS) -> tuple[dict[str, Any], ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT t.qa_turn_pk, t.turn_number, t.user_message, t.lecture_id,
                          r.resolved_question, q.outcome
                   FROM grounded_qa_session_turns t
                   JOIN grounded_qa_turn_resolutions r ON r.qa_turn_pk=t.qa_turn_pk
                   JOIN grounded_qa_runs q ON q.qa_run_pk=t.qa_run_pk
                   WHERE t.qa_session_pk=? AND t.status='COMPLETED'
                     AND r.resolved_question IS NOT NULL
                   ORDER BY t.turn_number DESC LIMIT ?""",
                (qa_session_pk, limit),
            ).fetchall()
        return tuple(
            {
                "qa_turn_pk": str(row["qa_turn_pk"]),
                "turn_number": int(row["turn_number"]),
                "user_message": str(row["user_message"]),
                "resolved_question": str(row["resolved_question"]),
                "lecture_id": row["lecture_id"],
                "outcome": str(row["outcome"]),
            }
            for row in reversed(rows)
        )


class ConversationalQAService:
    """Bounded conversational resolver over the immutable grounded-Q&A pipeline.

    Conversation context can rewrite the current message into a standalone
    question, but prior answers/citations are deliberately absent from resolver
    input and are never copied into the new grounded evidence context.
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

    @staticmethod
    def _needs_context_resolution(message: str) -> bool:
        text = " ".join(message.strip().split())
        lower = text.lower()
        if not text:
            return False
        korean_prefixes = (
            "그럼", "그러면", "그건", "그거", "그것", "그게", "그걸",
            "방금", "앞에서", "아까", "그와", "그것과",
        )
        if text.startswith(korean_prefixes):
            return True
        english_prefixes = (
            "what about ", "how about ", "and in ", "then ",
            "compare that", "compare it", "what did it", "what did they",
        )
        if lower.startswith(english_prefixes):
            return True
        if re.fullmatch(r"(?:그럼\s*)?L\d+\s*(?:에서는|에선|은|는)?\s*[?？]?", text, re.I):
            return True
        if len(text) <= 40 and any(token in text for token in ("비교하면", "비교해보면", "비교해 보면")):
            return True
        return False

    @staticmethod
    def _lecture_tokens(text: str) -> set[str]:
        return {token.upper() for token in re.findall(r"L\d+", text, flags=re.I)}

    @classmethod
    def _unique_scoped_lecture_id(
        cls, resolved_question: str, allowed_lecture_ids: tuple[str, ...],
    ) -> str | None:
        tokens = cls._lecture_tokens(resolved_question)
        if len(tokens) != 1:
            return None
        token = next(iter(tokens))
        matches = [
            lecture_id
            for lecture_id in allowed_lecture_ids
            if token in cls._lecture_tokens(lecture_id)
        ]
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _question_topic(text: str) -> str | None:
        """Extract only conservative, surface-form topics for deterministic follow-ups."""
        compact = " ".join(text.strip().split()).strip(" ?？.!。")
        if not compact:
            return None
        without_lecture = re.sub(r"(?:[A-Z0-9]+-)*L\d+", " ", compact, flags=re.I)
        without_lecture = " ".join(without_lecture.split()).strip(" ,:;-/")
        without_lecture = re.sub(r"^(?:에서는|에선|에서|은|는)\s*", "", without_lecture)
        patterns = (
            r"^(.{1,80}?)(?:이|가|은|는)\s*(?:뭐야|뭔가|뭔데|무엇(?:이야|인가)?|어떤 개념(?:이야|인가)?)$",
            r"^(.{1,80}?)의\s*(?:정의|뜻|의미)(?:가|는)?\s*(?:뭐야|무엇(?:이야|인가)?|뭔데)?$",
            r"^(?:what\s+is|define|explain)\s+(.{1,80}?)$",
            r"^how\s+is\s+(.{1,80}?)\s+(?:defined|described|explained).*$",
        )
        for pattern in patterns:
            match = re.match(pattern, without_lecture, flags=re.I)
            if match:
                value = match.group(1).strip(" '‘’\"“”")
                if value and len(value) <= 80:
                    return value
        return None

    def _prior_topic(self, prior_turn: dict[str, Any]) -> str | None:
        for ref in reversed(self.store.list_context_refs(str(prior_turn["qa_turn_pk"]))):
            if ref.context_role != "CONCEPT_REFERENT":
                continue
            try:
                value = json.loads(ref.referent_json).get("text")
            except Exception:
                value = None
            if value:
                return str(value).strip()
        return self._question_topic(str(prior_turn.get("resolved_question") or "")) or self._question_topic(
            str(prior_turn.get("user_message") or "")
        )

    @classmethod
    def _lecture_id_for_token(cls, token: str, allowed_lecture_ids: tuple[str, ...]) -> str | None:
        normalized = token.upper()
        matches = [lecture_id for lecture_id in allowed_lecture_ids if normalized in cls._lecture_tokens(lecture_id)]
        return matches[0] if len(matches) == 1 else None

    def _prior_lecture(self, prior_turn: dict[str, Any], allowed_lecture_ids: tuple[str, ...]) -> str | None:
        if prior_turn.get("lecture_id") in allowed_lecture_ids:
            return str(prior_turn["lecture_id"])
        text = f"{prior_turn.get('resolved_question') or ''} {prior_turn.get('user_message') or ''}"
        tokens = self._lecture_tokens(text)
        if len(tokens) != 1:
            return None
        return self._lecture_id_for_token(next(iter(tokens)), allowed_lecture_ids)

    def _deterministic_followup(
        self, *, current_message: str, prior_turns: tuple[dict[str, Any], ...],
        allowed_lecture_ids: tuple[str, ...],
    ) -> tuple[str, tuple[dict[str, Any], ...], str] | None:
        if not prior_turns:
            return None
        text = " ".join(current_message.strip().split())
        latest = prior_turns[-1]
        topic = self._prior_topic(latest)
        if not topic:
            return None

        lecture_only = re.fullmatch(
            r"(?:그럼\s*)?(L\d+)\s*(?:에서는|에선|은|는)?\s*[?？]?",
            text,
            flags=re.I,
        )
        if lecture_only:
            lecture_id = self._lecture_id_for_token(lecture_only.group(1), allowed_lecture_ids)
            if lecture_id is None:
                return None
            resolved = f"{lecture_id}에서는 {topic}를 어떻게 설명했어?"
            refs = ({
                "source_turn_pk": latest["qa_turn_pk"],
                "context_role": "CONCEPT_REFERENT",
                "referent": {
                    "text": topic,
                    "source_turn_number": latest["turn_number"],
                    "basis": "prior_user_or_resolved_question",
                },
            },)
            return resolved, refs, "Recovered the prior topic and applied the explicit current lecture scope."

        compare_match = re.fullmatch(
            r"(L\d+)\s*(?:이랑|과|와|하고)?\s*(?:비교하면|비교해보면|비교해\s*보면)\s*[?？]?",
            text,
            flags=re.I,
        )
        if compare_match:
            target_lecture = self._lecture_id_for_token(compare_match.group(1), allowed_lecture_ids)
            prior_lecture = self._prior_lecture(latest, allowed_lecture_ids)
            if target_lecture is None or prior_lecture is None or target_lecture == prior_lecture:
                return None
            resolved = f"{prior_lecture}에서의 {topic}를 {target_lecture}과 비교하면 어떻게 다른가?"
            refs = (
                {
                    "source_turn_pk": latest["qa_turn_pk"],
                    "context_role": "LECTURE_REFERENT",
                    "referent": {
                        "text": prior_lecture,
                        "source_turn_number": latest["turn_number"],
                        "basis": "prior_user_or_resolved_question",
                    },
                },
                {
                    "source_turn_pk": latest["qa_turn_pk"],
                    "context_role": "CONCEPT_REFERENT",
                    "referent": {
                        "text": topic,
                        "source_turn_number": latest["turn_number"],
                        "basis": "prior_user_or_resolved_question",
                    },
                },
            )
            return resolved, refs, "Recovered the prior lecture/topic and applied the explicit comparison target."
        return None

    @staticmethod
    def _clarification_response_question(message: str) -> str | None:
        text = " ".join(message.strip().split()).strip()
        korean = re.fullmatch(r"(.{1,100}?)(?:을|를)?\s*(?:말한|물어본|질문한)\s*거야[.!?？]?", text)
        if korean:
            target = korean.group(1).strip(" ,:;-/")
            if target:
                return f"{target}를 설명해줘."
        english = re.fullmatch(r"(?:i\s+mean|i\s+meant|i(?:'m| am)\s+asking\s+about)\s+(.{1,100}?)[.!?]?", text, re.I)
        if english:
            target = english.group(1).strip(" ,:;-/")
            if target:
                return f"Explain {target}."
        return None

    @classmethod
    def _validate_resolver_payload(
        cls, *, payload: dict[str, Any], current_message: str,
        prior_turns: tuple[dict[str, Any], ...], allowed_lecture_ids: tuple[str, ...],
    ) -> tuple[str, str | None, str, str | None, tuple[dict[str, Any], ...]]:
        if not isinstance(payload, dict):
            raise RuntimeError("Follow-up resolver payload must be an object")
        status = str(payload.get("status", "")).strip().upper()
        if status not in {"RESOLVED", "UNRESOLVED"}:
            raise RuntimeError(f"Unsupported follow-up resolver status: {status or '<blank>'}")
        rationale = str(payload.get("rationale", "")).strip()
        if not rationale:
            raise RuntimeError("Follow-up resolver requires a rationale")
        resolved_raw = payload.get("resolved_question")
        resolved = None if resolved_raw is None else str(resolved_raw).strip() or None
        clarification_raw = payload.get("clarification_question")
        clarification = None if clarification_raw is None else str(clarification_raw).strip() or None
        refs_raw = payload.get("context_refs")
        if not isinstance(refs_raw, list):
            raise RuntimeError("Follow-up resolver context_refs must be an array")
        by_number = {int(item["turn_number"]): item for item in prior_turns}
        refs: list[dict[str, Any]] = []
        seen: set[tuple[int, str, str]] = set()
        for raw in refs_raw:
            if not isinstance(raw, dict):
                raise RuntimeError("Follow-up resolver context ref must be an object")
            number = raw.get("source_turn_number")
            role = str(raw.get("context_role", "")).strip().upper()
            referent = str(raw.get("referent", "")).strip()
            if not isinstance(number, int) or number not in by_number:
                raise RuntimeError("Follow-up resolver referenced a turn outside bounded prior context")
            if role not in _CONTEXT_ROLES or not referent:
                raise RuntimeError("Follow-up resolver returned an invalid context reference")
            source_turn = by_number[number]
            if role != "USER_MESSAGE":
                source_text = f"{source_turn['user_message']} {source_turn['resolved_question']}".casefold()
                if referent.casefold() not in source_text:
                    raise RuntimeError("Follow-up resolver selected a referent not present in the referenced turn")
            key = (number, role, referent.casefold())
            if key in seen:
                continue
            seen.add(key)
            refs.append({
                "source_turn_pk": by_number[number]["qa_turn_pk"],
                "context_role": role,
                "referent": {
                    "text": referent,
                    "source_turn_number": number,
                    "basis": "prior_user_or_resolved_question",
                },
            })
        if status == "RESOLVED":
            if not resolved or not refs:
                raise RuntimeError("RESOLVED follow-up requires a standalone question and at least one context ref")
            if clarification is not None:
                raise RuntimeError("RESOLVED follow-up must not request clarification")
            available_tokens = cls._lecture_tokens(current_message)
            for item in prior_turns:
                available_tokens |= cls._lecture_tokens(item["user_message"])
                available_tokens |= cls._lecture_tokens(item["resolved_question"])
            resolved_tokens = cls._lecture_tokens(resolved)
            allowed_suffixes = {
                token.upper()
                for lecture_id in allowed_lecture_ids
                for token in re.findall(r"\bL\d+\b", lecture_id, flags=re.I)
            }
            if not resolved_tokens <= available_tokens:
                raise RuntimeError("Follow-up resolver invented a lecture reference not present in current/prior context")
            if resolved_tokens and not resolved_tokens <= allowed_suffixes:
                raise RuntimeError("Follow-up resolver referenced a lecture outside the session corpus")
            resolved_folded = resolved.casefold()
            for ref in refs:
                if ref["context_role"] in {"CONCEPT_REFERENT", "LECTURE_REFERENT"}:
                    ref_text = str(ref["referent"].get("text", "")).casefold()
                    if ref_text and ref_text not in resolved_folded:
                        raise RuntimeError("Follow-up resolver did not carry the selected referent into the resolved question")
        else:
            if resolved is not None or not clarification:
                raise RuntimeError("UNRESOLVED follow-up requires clarification_question and no resolved_question")
        return status, resolved, rationale, clarification, tuple(refs)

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
            session=session, turn=turn, resolution=resolution, qa_result=result,
        )

    def ask(
        self, *, qa_session_pk: str, message: str,
        lecture_id: str | None = None, reuse: bool = True,
    ) -> ConversationalTurnResult:
        session = self.store.get_session(qa_session_pk)
        if session is None:
            raise KeyError(f"Q&A session not found: {qa_session_pk}")
        latest_unresolved = self.store.latest_unresolved_turn(qa_session_pk)
        clarification_question = (
            self._clarification_response_question(message)
            if latest_unresolved is not None else None
        )
        needs_context = self._needs_context_resolution(message)
        if not needs_context and clarification_question is None:
            return self.ask_direct(
                qa_session_pk=qa_session_pk, message=message,
                lecture_id=lecture_id, reuse=reuse,
            )

        turn = self.store.prepare_turn(
            qa_session_pk=qa_session_pk, user_message=message, lecture_id=lecture_id,
        )
        prior = self.store.prior_context(qa_session_pk)
        snapshot = {
            "max_context_turns": MAX_CONTEXT_TURNS,
            "turns": [
                {
                    "turn_number": item["turn_number"],
                    "qa_turn_pk": item["qa_turn_pk"],
                    "user_message": item["user_message"],
                    "resolved_question": item["resolved_question"],
                    "lecture_id": item["lecture_id"],
                    "outcome": item["outcome"],
                }
                for item in prior
            ],
            "answer_text_included": False,
            "citation_text_included": False,
        }

        if clarification_question is not None and latest_unresolved is not None:
            source_turn, source_resolution = latest_unresolved
            snapshot["clarification_source"] = {
                "turn_number": source_turn.turn_number,
                "qa_turn_pk": source_turn.qa_turn_pk,
                "user_message": source_turn.user_message,
                "clarification_question": ConversationalTurnResult(
                    session=session, turn=source_turn, resolution=source_resolution, qa_result=None,
                ).clarification_question,
            }
            ref = {
                "source_turn_pk": source_turn.qa_turn_pk,
                "context_role": "USER_MESSAGE",
                "referent": {
                    "text": source_turn.user_message,
                    "source_turn_number": source_turn.turn_number,
                    "basis": "prior_unresolved_turn",
                },
            }
            payload = {
                "status": "RESOLVED",
                "resolved_question": clarification_question,
                "rationale": "The current message supplies the missing target requested by the immediately preceding clarification.",
                "clarification_question": None,
                "context_refs": [{
                    "source_turn_number": source_turn.turn_number,
                    "context_role": "USER_MESSAGE",
                    "referent": source_turn.user_message,
                }],
                "deterministic_rule": "CLARIFICATION_RESPONSE",
            }
            resolution = self.store.save_resolution(
                qa_turn_pk=turn.qa_turn_pk,
                resolution_mode="CONTEXT_RESOLVED",
                resolver_version=CLARIFICATION_RECOVERY_VERSION,
                resolver_prompt_version="none",
                original_message=turn.user_message,
                resolved_question=clarification_question,
                context_snapshot=snapshot,
                resolver_output=payload,
                provider_call_count=0,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=0.0,
                request_ids=(),
                context_refs=(ref,),
            )
            try:
                result = self.qa.ask(
                    search_corpus_run_pk=session.search_corpus_run_pk,
                    question=clarification_question,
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
                session=session, turn=turn, resolution=resolution, qa_result=result,
            )

        if not prior:
            payload = {
                "status": "UNRESOLVED",
                "resolved_question": None,
                "rationale": "No prior completed session turn is available to resolve the follow-up.",
                "clarification_question": "어떤 개념이나 이전 내용을 가리키는지 구체적으로 질문해 주세요.",
                "context_refs": [],
            }
            resolution = self.store.save_resolution(
                qa_turn_pk=turn.qa_turn_pk,
                resolution_mode="UNRESOLVED",
                resolver_version=FOLLOWUP_RESOLVER_VERSION,
                resolver_prompt_version=FOLLOWUP_RESOLVER_PROMPT_VERSION,
                original_message=turn.user_message,
                resolved_question=None,
                context_snapshot=snapshot,
                resolver_output=payload,
                provider_call_count=0,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=0.0,
                request_ids=(),
                context_refs=(),
            )
            turn = self.store.fail_turn(
                turn.qa_turn_pk,
                error_code="FOLLOWUP_UNRESOLVED",
                error_message=payload["clarification_question"],
            )
            return ConversationalTurnResult(
                session=session, turn=turn, resolution=resolution, qa_result=None,
            )

        allowed_lecture_ids = self.store.allowed_lecture_ids(session.search_corpus_run_pk)
        deterministic = self._deterministic_followup(
            current_message=turn.user_message,
            prior_turns=prior,
            allowed_lecture_ids=allowed_lecture_ids,
        )
        if deterministic is not None:
            resolved, refs, rationale = deterministic
            payload = {
                "status": "RESOLVED",
                "resolved_question": resolved,
                "rationale": rationale,
                "clarification_question": None,
                "context_refs": [
                    {
                        "source_turn_number": ref["referent"]["source_turn_number"],
                        "context_role": ref["context_role"],
                        "referent": ref["referent"]["text"],
                    }
                    for ref in refs
                ],
                "deterministic_rule": "BOUNDED_FOLLOWUP",
            }
            resolution = self.store.save_resolution(
                qa_turn_pk=turn.qa_turn_pk,
                resolution_mode="CONTEXT_RESOLVED",
                resolver_version=DETERMINISTIC_FOLLOWUP_RESOLVER_VERSION,
                resolver_prompt_version="none",
                original_message=turn.user_message,
                resolved_question=resolved,
                context_snapshot=snapshot,
                resolver_output=payload,
                provider_call_count=0,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=0.0,
                request_ids=(),
                context_refs=refs,
            )
            if lecture_id is None:
                inferred_lecture_id = self._unique_scoped_lecture_id(resolved, allowed_lecture_ids)
                if inferred_lecture_id is not None and inferred_lecture_id != turn.lecture_id:
                    turn = self.store.set_turn_lecture_id(turn.qa_turn_pk, inferred_lecture_id)
            try:
                result = self.qa.ask(
                    search_corpus_run_pk=session.search_corpus_run_pk,
                    question=resolved,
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
                session=session, turn=turn, resolution=resolution, qa_result=result,
            )

        resolver = getattr(self.backend, "resolve_followup", None)
        if resolver is None:
            self.store.fail_turn(
                turn.qa_turn_pk,
                error_code="FOLLOWUP_RESOLVER_UNAVAILABLE",
                error_message="Configured grounded-QA backend does not implement follow-up resolution",
            )
            raise RuntimeError("Configured grounded-QA backend does not implement follow-up resolution")
        try:
            call = resolver(
                current_message=turn.user_message,
                prior_turns=tuple(
                    {
                        "turn_number": item["turn_number"],
                        "user_message": item["user_message"],
                        "resolved_question": item["resolved_question"],
                        "lecture_id": item["lecture_id"],
                    }
                    for item in prior
                ),
                allowed_lecture_ids=allowed_lecture_ids,
            )
            try:
                status, resolved, rationale, clarification, refs = self._validate_resolver_payload(
                    payload=call.payload,
                    current_message=turn.user_message,
                    prior_turns=prior,
                    allowed_lecture_ids=allowed_lecture_ids,
                )
            except Exception as validation_exc:
                clarification = (
                    "앞선 내용 중 어떤 개념이나 강의를 가리키는지 조금 더 구체적으로 질문해 주세요."
                )
                safe_payload = {
                    "status": "UNRESOLVED",
                    "resolved_question": None,
                    "rationale": (
                        "Follow-up resolver output could not be validated safely; "
                        "no contextual referent was accepted."
                    ),
                    "clarification_question": clarification,
                    "context_refs": [],
                    "validation_error": str(validation_exc),
                    "raw_resolver_payload": dict(call.payload),
                }
                resolution = self.store.save_resolution(
                    qa_turn_pk=turn.qa_turn_pk,
                    resolution_mode="UNRESOLVED",
                    resolver_version=FOLLOWUP_RESOLVER_VERSION,
                    resolver_prompt_version=FOLLOWUP_RESOLVER_PROMPT_VERSION,
                    original_message=turn.user_message,
                    resolved_question=None,
                    context_snapshot=snapshot,
                    resolver_output=safe_payload,
                    provider_call_count=call.provider_call_count,
                    input_tokens=call.input_tokens,
                    output_tokens=call.output_tokens,
                    estimated_cost_usd=call.estimated_cost_usd,
                    request_ids=call.request_ids,
                    context_refs=(),
                )
                turn = self.store.fail_turn(
                    turn.qa_turn_pk,
                    error_code="FOLLOWUP_UNRESOLVED",
                    error_message=clarification,
                )
                return ConversationalTurnResult(
                    session=session, turn=turn, resolution=resolution, qa_result=None,
                )
            stored_payload = dict(call.payload)
            stored_payload["rationale"] = rationale
            stored_payload["clarification_question"] = clarification
            resolution = self.store.save_resolution(
                qa_turn_pk=turn.qa_turn_pk,
                resolution_mode="CONTEXT_RESOLVED" if status == "RESOLVED" else "UNRESOLVED",
                resolver_version=FOLLOWUP_RESOLVER_VERSION,
                resolver_prompt_version=FOLLOWUP_RESOLVER_PROMPT_VERSION,
                original_message=turn.user_message,
                resolved_question=resolved,
                context_snapshot=snapshot,
                resolver_output=stored_payload,
                provider_call_count=call.provider_call_count,
                input_tokens=call.input_tokens,
                output_tokens=call.output_tokens,
                estimated_cost_usd=call.estimated_cost_usd,
                request_ids=call.request_ids,
                context_refs=refs,
            )
        except Exception as exc:
            self.store.fail_turn(
                turn.qa_turn_pk,
                error_code="FOLLOWUP_RESOLVER_FAILED",
                error_message=str(exc),
            )
            raise

        if status == "UNRESOLVED":
            turn = self.store.fail_turn(
                turn.qa_turn_pk,
                error_code="FOLLOWUP_UNRESOLVED",
                error_message=clarification or "Follow-up could not be resolved safely",
            )
            return ConversationalTurnResult(
                session=session, turn=turn, resolution=resolution, qa_result=None,
            )

        if lecture_id is None and resolved:
            inferred_lecture_id = self._unique_scoped_lecture_id(resolved, allowed_lecture_ids)
            if inferred_lecture_id is not None and inferred_lecture_id != turn.lecture_id:
                turn = self.store.set_turn_lecture_id(turn.qa_turn_pk, inferred_lecture_id)

        try:
            result = self.qa.ask(
                search_corpus_run_pk=session.search_corpus_run_pk,
                question=resolved or turn.user_message,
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
            session=session, turn=turn, resolution=resolution, qa_result=result,
        )
