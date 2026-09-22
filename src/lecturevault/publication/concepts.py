from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import hashlib
import os
import tempfile

import yaml

from lecturevault.db.repository import LectureVaultRepository
from lecturevault.notes.foundation import section_audio_evidence_ranges, _fmt_audio_time
from lecturevault.publication.obsidian import ObsidianPublisher, ObsidianPublicationReport

CONCEPT_PUBLICATION_VERSION = "stage1122-concept-note-publication-v2"
CONCEPT_MANAGED_BEGIN = "<!-- LECTUREVAULT:BEGIN MANAGED -->"
CONCEPT_MANAGED_END = "<!-- LECTUREVAULT:END MANAGED -->"
CONCEPT_LINKED_RENDERER_VERSION = "stage112-concept-linked-obsidian-v1"
CONCEPT_LINKED_CONTRACT_VERSION = "stage112-concept-linked-publication-v1"
LECTURE_ANCHOR_PUBLICATION_VERSION = "stage1122-stable-lecture-anchor-v1"


class ConceptPublicationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ConceptGraphPublicationReport:
    graph_run_pk: str
    lecture_id: str
    concept_note_count: int
    concept_note_created_count: int
    concept_note_updated_count: int
    lecture_version_number: int
    lecture_output_path: Path
    lecture_reused: bool
    anchor_output_path: Path
    anchor_created: bool
    anchor_updated: bool
    conflicts: tuple[str, ...]

@dataclass(frozen=True)
class ConceptProjectionInspection:
    graph_run_pk: str
    lecture_id: str
    concept_count: int
    relation_count: int
    conflicts: tuple[str, ...]
    anchor_status: str | None
    anchor_target_published_note_pk: str | None


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_managed_text(text: str) -> str:
    # Markdown may be rewritten by Windows editors with CRLF line endings.
    # Newline style is not user-owned managed content and must not create a
    # false managed-block conflict or force an otherwise-idempotent rewrite.
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _managed_sha256(text: str) -> str:
    return _sha256_bytes(_canonical_managed_text(text).encode("utf-8"))


def _managed_equal(left: str | None, right: str) -> bool:
    return left is not None and _canonical_managed_text(left) == _canonical_managed_text(right)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _atomic_create(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except FileExistsError as exc:
        raise ConceptPublicationError(f"Refusing to overwrite untracked managed note: {path}") from exc


def _managed_bounds(full_text: str) -> tuple[int, int] | None:
    if full_text.count(CONCEPT_MANAGED_BEGIN) != 1 or full_text.count(CONCEPT_MANAGED_END) != 1:
        return None
    start = full_text.find(CONCEPT_MANAGED_BEGIN)
    end = full_text.find(CONCEPT_MANAGED_END)
    if start < 0 or end < start:
        return None
    return start, end + len(CONCEPT_MANAGED_END)


def _managed_text(full_text: str) -> str | None:
    bounds = _managed_bounds(full_text)
    if bounds is None:
        return None
    start, end = bounds
    return full_text[start:end]


def _replace_managed(full_text: str, managed: str) -> str:
    bounds = _managed_bounds(full_text)
    if bounds is None:
        raise ConceptPublicationError("Managed block markers are missing, duplicated, or malformed")
    start, end = bounds
    return full_text[:start] + managed + full_text[end:]


def _wiki_target(path: Path, vault: Path) -> str:
    rel = path.resolve().relative_to(vault.resolve()).with_suffix("")
    return "/".join(rel.parts)


def _yaml(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False).rstrip()


def _frontmatter(text: str) -> dict[str, Any]:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}
    try:
        loaded = yaml.safe_load(text[4:end]) or {}
    except yaml.YAMLError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


class ConceptGraphPublisher:
    def __init__(self, *, repository: LectureVaultRepository, vault_path: str | Path,
                 lecture_notes_dir: str = "LectureVault", concepts_dir: str | None = None):
        self.repository = repository
        self.vault_path = Path(vault_path).expanduser().resolve()
        self.lecture_notes_dir = lecture_notes_dir.strip().strip("/\\") or "LectureVault"
        self.concepts_dir = concepts_dir.strip().strip("/\\") if concepts_dir else f"{self.lecture_notes_dir}/Concepts"

    def _graph_context(self, graph_run_pk: str):
        run = self.repository.get_concept_graph_run(graph_run_pk)
        if run is None or run.status != "COMPLETED":
            raise ConceptPublicationError("Concept graph run must be COMPLETED")
        lecture = self.repository.get_lecture_by_pk(run.lecture_pk)
        if lecture is None:
            raise ConceptPublicationError("Lecture missing for concept graph")
        rr = self.repository.get_verification_resolution_run(run.resolution_run_pk)
        if rr is None or rr.status != "COMPLETED":
            raise ConceptPublicationError("Resolution provenance missing for concept graph")
        return run, lecture, rr

    def _concept_path(self, concept) -> Path:
        return self.vault_path / self.concepts_dir / f"{concept.note_slug}.md"

    def _anchor_path(self, lecture) -> Path:
        return self.vault_path / self.lecture_notes_dir / "Lectures" / f"{lecture.lecture_id}.md"

    def _anchor_target(self, lecture) -> str:
        return _wiki_target(self._anchor_path(lecture), self.vault_path)

    def _intact_graph_publication(self, note) -> str | None:
        path = Path(note.output_path)
        if not path.is_file() or _sha256_file(path).lower() != note.content_sha256.lower():
            return None
        meta = _frontmatter(path.read_text(encoding="utf-8"))
        graph_run_pk = meta.get("concept_graph_run_pk")
        if not isinstance(graph_run_pk, str) or not graph_run_pk:
            return None
        graph = self.repository.get_concept_graph_run(graph_run_pk)
        if graph is None or graph.status != "COMPLETED" or graph.lecture_pk != note.lecture_pk:
            return None
        return graph_run_pk

    def _active_graphs_with_legacy_bootstrap(self, *, lecture_pk: str, graph_run_pk: str) -> tuple[dict[str, str], dict[str, str]]:
        """Return prospective lecture->graph selection and any legacy selections safe to persist.

        v16 had no explicit active-projection table. For a target with existing concept notes,
        bootstrap only from intact graph-linked lecture publications whose frontmatter names a
        COMPLETED graph belonging to that lecture. The current lecture is always replaced by the
        explicitly requested graph.
        """
        selected = {
            row.lecture_pk: row.graph_run_pk
            for row in self.repository.list_concept_graph_projection_selections(
                vault_path=self.vault_path,
                lecture_notes_dir=self.lecture_notes_dir,
                concepts_dir=self.concepts_dir,
            )
        }
        inferred: dict[str, str] = {}
        for note in self.repository.list_published_notes_for_target(
            vault_path=self.vault_path, lecture_notes_dir=self.lecture_notes_dir
        ):
            if note.lecture_pk in selected:
                continue
            candidate = self._intact_graph_publication(note)
            if candidate is not None:
                inferred[note.lecture_pk] = candidate
        selected.update(inferred)
        selected[lecture_pk] = graph_run_pk
        return selected, inferred

    def _mentions_for_active(self, active_graphs: dict[str, str], concept_pk: str | None = None):
        rows = []
        for lecture_pk, graph_run_pk in active_graphs.items():
            mentions = self.repository.list_knowledge_concept_mentions(
                graph_run_pk=graph_run_pk, knowledge_concept_pk=concept_pk
            )
            rows.extend(m for m in mentions if m.lecture_pk == lecture_pk and m.publication_state == "READY")
        return rows

    def _relation_rows(self, concept_pk: str, active_graphs: dict[str, str]):
        rows = []
        concepts = {x.knowledge_concept_pk: x for x in self.repository.list_knowledge_concepts()}
        active_ids = set(active_graphs.values())
        for graph_run_pk in active_ids:
            for rel in self.repository.list_knowledge_relations(graph_run_pk):
                if rel.source_knowledge_concept_pk == concept_pk and rel.target_knowledge_concept_pk in concepts:
                    rows.append(("OUT", rel, concepts[rel.target_knowledge_concept_pk]))
                elif rel.target_knowledge_concept_pk == concept_pk and rel.source_knowledge_concept_pk in concepts:
                    rows.append(("IN", rel, concepts[rel.source_knowledge_concept_pk]))
        return rows

    def _managed_block(self, concept, active_graphs: dict[str, str]) -> str:
        lines = [CONCEPT_MANAGED_BEGIN, "", "## Lecture-grounded Knowledge", ""]
        mentions = self._mentions_for_active(active_graphs, concept.knowledge_concept_pk)
        by_lecture = {m.lecture_pk: m for m in mentions}
        if by_lecture:
            for lecture_pk, mention in sorted(by_lecture.items(), key=lambda x: x[1].created_at):
                lecture = self.repository.get_lecture_by_pk(lecture_pk)
                run = self.repository.get_concept_graph_run(mention.graph_run_pk)
                if lecture is None or run is None:
                    continue
                sections = self.repository.list_note_concept_sections(run.resolved_note_run_pk)
                section = next((s for s in sections if s.section_pk == mention.section_pk), None)
                if section is None:
                    continue
                course = self.repository.get_course_by_pk(lecture.course_pk)
                if course is None:
                    continue
                lines.extend([f"### {course.course_code} · {course.term} · L{lecture.lecture_sequence:02d}", ""])
                units = [
                    u for u in self.repository.list_note_summary_units(run.resolved_note_run_pk)
                    if u.section_pk == section.section_pk and u.language == "EN"
                ]
                for unit in sorted(units, key=lambda x: (x.position, x.pair_id)):
                    lines.append(f"- {unit.text}")
                lines.append("")
        else:
            lines.extend(["- No active lecture-grounded knowledge in this projection.", ""])

        lines.extend(["## Related Concepts", ""])
        labels_out = {
            "PART_OF": "Part of", "EXAMPLE_OF": "Example of", "USED_FOR": "Used for",
            "EVALUATES": "Evaluates", "CONTRASTS_WITH": "Contrasts with",
        }
        labels_in = {
            "PART_OF": "Has part", "EXAMPLE_OF": "Has example", "USED_FOR": "Uses",
            "EVALUATES": "Evaluated by", "CONTRASTS_WITH": "Contrasts with",
        }
        rel_rows = self._relation_rows(concept.knowledge_concept_pk, active_graphs)
        seen = set()
        rendered = []
        for direction, rel, other in rel_rows:
            key = (direction, rel.relation_type, other.knowledge_concept_pk)
            if key in seen:
                continue
            seen.add(key)
            label = labels_out[rel.relation_type] if direction == "OUT" else labels_in[rel.relation_type]
            target = f"{self.concepts_dir}/{other.note_slug}".replace("\\", "/")
            rendered.append(f"- **{label}:** [[{target}|{other.canonical_name_en} · {other.canonical_name_ko}]]")
        lines.extend(rendered or ["- No verified concept relations yet."])
        lines.append("")

        lines.extend(["## Appears In", ""])
        if by_lecture:
            for lecture_pk, mention in sorted(by_lecture.items(), key=lambda x: x[1].created_at):
                lecture = self.repository.get_lecture_by_pk(lecture_pk)
                if lecture is None:
                    continue
                lines.append(f"- [[{self._anchor_target(lecture)}|{lecture.lecture_id}]]")
        else:
            lines.append("- No active lecture projection.")
        lines.append("")

        lines.extend(["## Evidence", ""])
        if by_lecture:
            for lecture_pk, mention in sorted(by_lecture.items(), key=lambda x: x[1].created_at):
                lecture = self.repository.get_lecture_by_pk(lecture_pk)
                run = self.repository.get_concept_graph_run(mention.graph_run_pk)
                if lecture is None or run is None:
                    continue
                note_run = self.repository.get_note_generation_run(run.resolved_note_run_pk)
                if note_run is None:
                    continue
                lines.append(f"### {lecture.lecture_id}")
                audio = section_audio_evidence_ranges(
                    self.repository,
                    grouping_run_pk=note_run.grouping_run_pk,
                    concept_pk=mention.concept_pk,
                )
                for item in audio:
                    lines.append(f"- {_fmt_audio_time(item.start_sec)}–{_fmt_audio_time(item.end_sec)} · {item.segment_id}")
                lines.append("")
        else:
            lines.extend(["- No active evidence in this projection.", ""])
        lines.append(CONCEPT_MANAGED_END)
        return "\n".join(lines)

    def _new_note_text(self, concept, managed: str) -> str:
        frontmatter = {
            "lecturevault_type": "concept",
            "knowledge_concept_pk": concept.knowledge_concept_pk,
            "canonical_name_en": concept.canonical_name_en,
            "canonical_name_ko": concept.canonical_name_ko,
            "tags": ["lecturevault/concept"],
        }
        return "\n".join([
            "---", _yaml(frontmatter), "---", "", f"# {concept.canonical_name_en} · {concept.canonical_name_ko}",
            "", managed, "", "## Personal Notes", "", "",
        ])

    def _anchor_managed(self, lecture, lecture_pub: ObsidianPublicationReport, active_graphs: dict[str, str]) -> str:
        target = _wiki_target(lecture_pub.output_path, self.vault_path)
        mentions = self._mentions_for_active({lecture.lecture_pk: active_graphs[lecture.lecture_pk]})
        concepts = []
        seen = set()
        for mention in mentions:
            concept = self.repository.get_knowledge_concept(mention.knowledge_concept_pk)
            if concept is not None and concept.knowledge_concept_pk not in seen:
                seen.add(concept.knowledge_concept_pk)
                concepts.append(concept)
        concepts.sort(key=lambda c: (c.canonical_name_en.casefold(), c.knowledge_concept_pk))
        lines = [
            CONCEPT_MANAGED_BEGIN, "", "## Latest Verified Publication", "",
            f"- [[{target}|{lecture.lecture_id} · v{lecture_pub.version_number:03d}]]",
            f"- Publication status: `{lecture_pub.publication_status}`",
            "", "## Active Academic Concepts", "",
        ]
        for concept in concepts:
            concept_target = f"{self.concepts_dir}/{concept.note_slug}".replace("\\", "/")
            lines.append(f"- [[{concept_target}|{concept.canonical_name_en} · {concept.canonical_name_ko}]]")
        if not concepts:
            lines.append("- No active academic concepts.")
        lines.extend(["", CONCEPT_MANAGED_END])
        return "\n".join(lines)

    def _new_anchor_text(self, lecture, managed: str) -> str:
        frontmatter = {
            "lecturevault_type": "lecture_anchor",
            "lecture_id": lecture.lecture_id,
            "tags": ["lecturevault/lecture-anchor"],
        }
        return "\n".join([
            "---", _yaml(frontmatter), "---", "", f"# {lecture.lecture_id}", "", managed,
            "", "## Personal Notes", "", "",
        ])

    def concept_link_map(self, graph_run_pk: str) -> dict[str, str]:
        """Return the graph-linked lecture heading map without mutating projection state."""
        links: dict[str, str] = {}
        for mention in self.repository.list_knowledge_concept_mentions(graph_run_pk=graph_run_pk):
            if mention.publication_state != "READY":
                continue
            concept = self.repository.get_knowledge_concept(mention.knowledge_concept_pk)
            if concept is not None:
                links[mention.concept_id] = f"{self.concepts_dir}/{concept.note_slug}".replace("\\", "/")
        return links

    def inspect_projection(self, *, lecture_id: str, graph_run_pk: str) -> ConceptProjectionInspection:
        """Inspect managed Concept/Anchor files without DB writes or Markdown mutation."""
        _, lecture, _ = self._graph_context(graph_run_pk)
        if lecture.lecture_id != lecture_id:
            raise ConceptPublicationError("Lecture does not match concept graph run")
        active_graphs = {
            row.lecture_pk: row.graph_run_pk
            for row in self.repository.list_concept_graph_projection_selections(
                vault_path=self.vault_path, lecture_notes_dir=self.lecture_notes_dir, concepts_dir=self.concepts_dir
            )
        }
        active_graphs[lecture.lecture_pk] = graph_run_pk
        active_mentions = self._mentions_for_active(active_graphs)
        desired = {m.knowledge_concept_pk for m in active_mentions}
        records = self.repository.list_concept_note_publications(
            vault_path=self.vault_path, concepts_dir=self.concepts_dir
        )
        plan_pks = desired | {r.knowledge_concept_pk for r in records}
        concepts = [self.repository.get_knowledge_concept(pk) for pk in plan_pks]
        conflicts: list[str] = []
        for concept in (c for c in concepts if c is not None):
            path = self._concept_path(concept)
            record = self.repository.get_concept_note_publication(
                knowledge_concept_pk=concept.knowledge_concept_pk,
                vault_path=self.vault_path, concepts_dir=self.concepts_dir,
            )
            if record is None:
                if path.exists():
                    conflicts.append(f"Untracked concept note exists: {path}")
                continue
            if Path(record.output_path).resolve() != path.resolve() or not path.is_file():
                conflicts.append(f"Tracked concept note is missing or moved: {path}")
                continue
            try:
                full = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                conflicts.append(f"Concept note cannot be read: {path}: {exc}")
                continue
            managed = _managed_text(full)
            if managed is None or _managed_sha256(managed) != record.managed_sha256:
                conflicts.append(f"Managed concept block differs from registry: {path}")

        anchor = self.repository.get_lecture_anchor_publication(
            lecture_pk=lecture.lecture_pk, vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir, concepts_dir=self.concepts_dir,
        )
        anchor_path = self._anchor_path(lecture)
        if anchor is None:
            if anchor_path.exists():
                conflicts.append(f"Untracked lecture anchor exists: {anchor_path}")
        elif Path(anchor.output_path).resolve() != anchor_path.resolve() or not anchor_path.is_file():
            conflicts.append(f"Tracked lecture anchor is missing or moved: {anchor_path}")
        else:
            try:
                anchor_text = anchor_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                conflicts.append(f"Lecture anchor cannot be read: {anchor_path}: {exc}")
            else:
                managed = _managed_text(anchor_text)
                if managed is None or _managed_sha256(managed) != anchor.managed_sha256:
                    conflicts.append(f"Managed lecture anchor differs from registry: {anchor_path}")

        current_ready = {
            m.knowledge_concept_pk
            for m in self.repository.list_knowledge_concept_mentions(graph_run_pk=graph_run_pk)
            if m.lecture_pk == lecture.lecture_pk and m.publication_state == "READY"
        }
        return ConceptProjectionInspection(
            graph_run_pk=graph_run_pk, lecture_id=lecture.lecture_id, concept_count=len(current_ready),
            relation_count=len(self.repository.list_knowledge_relations(graph_run_pk)),
            conflicts=tuple(conflicts), anchor_status=None if anchor is None else anchor.status,
            anchor_target_published_note_pk=None if anchor is None else anchor.target_published_note_pk,
        )

    def _preflight_concepts(self, concepts) -> list[tuple[Any, Path, str | None, str | None]]:
        plan = []
        conflicts = []
        for concept in concepts:
            path = self._concept_path(concept)
            record = self.repository.get_concept_note_publication(
                knowledge_concept_pk=concept.knowledge_concept_pk,
                vault_path=self.vault_path,
                concepts_dir=self.concepts_dir,
            )
            if record is None:
                if path.exists():
                    conflicts.append(str(path))
                plan.append((concept, path, None, None))
                continue
            if Path(record.output_path).resolve() != path.resolve() or not path.is_file():
                conflicts.append(str(path))
                continue
            raw = path.read_bytes()
            full = raw.decode("utf-8")
            existing_managed = _managed_text(full)
            if existing_managed is None or _managed_sha256(existing_managed) != record.managed_sha256:
                self.repository.upsert_concept_note_publication(
                    knowledge_concept_pk=concept.knowledge_concept_pk,
                    vault_path=self.vault_path,
                    concepts_dir=self.concepts_dir,
                    output_path=path,
                    managed_sha256=record.managed_sha256,
                    full_sha256=_sha256_bytes(raw),
                    status="CONFLICT",
                )
                conflicts.append(str(path))
                continue
            plan.append((concept, path, full, _sha256_bytes(raw)))
        if conflicts:
            raise ConceptPublicationError(
                "Managed concept note was modified, malformed, or untracked; refusing overwrite: " + "; ".join(conflicts)
            )
        return plan

    def _preflight_anchor(self, lecture) -> tuple[Path, str | None, str | None]:
        path = self._anchor_path(lecture)
        record = self.repository.get_lecture_anchor_publication(
            lecture_pk=lecture.lecture_pk,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
        )
        if record is None:
            if path.exists():
                raise ConceptPublicationError(f"Refusing to overwrite untracked lecture anchor: {path}")
            return path, None, None
        if Path(record.output_path).resolve() != path.resolve() or not path.is_file():
            raise ConceptPublicationError(f"Tracked lecture anchor is missing or moved: {path}")
        raw = path.read_bytes()
        full = raw.decode("utf-8")
        managed = _managed_text(full)
        if managed is None or _managed_sha256(managed) != record.managed_sha256:
            self.repository.upsert_lecture_anchor_publication(
                lecture_pk=lecture.lecture_pk,
                vault_path=self.vault_path,
                lecture_notes_dir=self.lecture_notes_dir,
                concepts_dir=self.concepts_dir,
                output_path=path,
                managed_sha256=record.managed_sha256,
                full_sha256=_sha256_bytes(raw),
                target_published_note_pk=record.target_published_note_pk,
                status="CONFLICT",
            )
            raise ConceptPublicationError(f"Managed lecture anchor was modified or malformed; refusing overwrite: {path}")
        return path, full, _sha256_bytes(raw)

    @staticmethod
    def _assert_unchanged(path: Path, expected_sha: str | None) -> None:
        if expected_sha is None:
            if path.exists():
                raise ConceptPublicationError(f"Managed path appeared after preflight; refusing overwrite: {path}")
            return
        if not path.is_file() or _sha256_file(path) != expected_sha:
            raise ConceptPublicationError(f"Managed file changed after preflight; refusing overwrite: {path}")

    def _persist_anchor(self, *, lecture, lecture_pub: ObsidianPublicationReport, active_graphs: dict[str, str],
                        preflight: tuple[Path, str | None, str | None]) -> tuple[Path, bool, bool]:
        path, previous, preflight_sha = preflight
        managed = self._anchor_managed(lecture, lecture_pub, active_graphs)
        created = updated = False
        if previous is None:
            self._assert_unchanged(path, None)
            full = self._new_anchor_text(lecture, managed)
            _atomic_create(path, full.encode("utf-8"))
            created = True
        else:
            current_managed = _managed_text(previous)
            if _managed_equal(current_managed, managed):
                self._assert_unchanged(path, preflight_sha)
                full = previous
            else:
                self._assert_unchanged(path, preflight_sha)
                full = _replace_managed(previous, managed)
                _atomic_replace(path, full.encode("utf-8"))
                updated = True
        self.repository.upsert_lecture_anchor_publication(
            lecture_pk=lecture.lecture_pk,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
            output_path=path,
            managed_sha256=_managed_sha256(managed),
            full_sha256=_sha256_file(path),
            target_published_note_pk=lecture_pub.published_note_pk,
            status="ACTIVE",
        )
        return path, created, updated

    def sync_anchor_for_publication(self, *, lecture_id: str, lecture_pub: ObsidianPublicationReport) -> tuple[Path, bool, bool] | None:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise ConceptPublicationError(f"Lecture not found: {lecture_id}")
        selection = self.repository.get_concept_graph_projection_selection(
            lecture_pk=lecture.lecture_pk,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
        )
        if selection is None:
            return None
        active_graphs = {
            row.lecture_pk: row.graph_run_pk
            for row in self.repository.list_concept_graph_projection_selections(
                vault_path=self.vault_path,
                lecture_notes_dir=self.lecture_notes_dir,
                concepts_dir=self.concepts_dir,
            )
        }
        preflight = self._preflight_anchor(lecture)
        return self._persist_anchor(
            lecture=lecture, lecture_pub=lecture_pub, active_graphs=active_graphs, preflight=preflight
        )

    def publish(self, *, lecture_id: str, graph_run_pk: str) -> ConceptGraphPublicationReport:
        run, lecture, rr = self._graph_context(graph_run_pk)
        if lecture.lecture_id != lecture_id:
            raise ConceptPublicationError("Lecture does not match concept graph run")

        active_graphs, inferred = self._active_graphs_with_legacy_bootstrap(
            lecture_pk=lecture.lecture_pk, graph_run_pk=graph_run_pk
        )
        active_mentions = self._mentions_for_active(active_graphs)
        desired_concept_pks = {m.knowledge_concept_pk for m in active_mentions}
        existing_records = self.repository.list_concept_note_publications(
            vault_path=self.vault_path, concepts_dir=self.concepts_dir
        )
        existing_pks = {r.knowledge_concept_pk for r in existing_records}

        # If legacy managed Concept Notes cannot be explained by any intact graph-linked
        # publication, do not silently erase their contents during first v17 projection.
        unexplained = existing_pks - desired_concept_pks
        if unexplained and not self.repository.list_concept_graph_projection_selections(
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
        ):
            raise ConceptPublicationError(
                "Existing concept publications cannot be safely mapped to active graph runs; "
                "refusing destructive bootstrap: " + ", ".join(sorted(unexplained))
            )

        plan_concept_pks = desired_concept_pks | existing_pks
        concepts = [self.repository.get_knowledge_concept(pk) for pk in plan_concept_pks]
        concepts = sorted(
            (c for c in concepts if c is not None),
            key=lambda c: (c.canonical_name_en.casefold(), c.knowledge_concept_pk),
        )
        plan = self._preflight_concepts(concepts)
        anchor_preflight = self._preflight_anchor(lecture)

        current_mentions = self.repository.list_knowledge_concept_mentions(graph_run_pk=graph_run_pk)
        link_map = {}
        for mention in current_mentions:
            concept = self.repository.get_knowledge_concept(mention.knowledge_concept_pk)
            if concept is not None:
                link_map[mention.concept_id] = f"{self.concepts_dir}/{concept.note_slug}".replace("\\", "/")

        lecture_pub = ObsidianPublisher(
            repository=self.repository,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
        ).publish(
            lecture_id=lecture_id,
            resolution_run_pk=rr.resolution_run_pk,
            concept_links=link_map,
            renderer_version=CONCEPT_LINKED_RENDERER_VERSION,
            contract_version=CONCEPT_LINKED_CONTRACT_VERSION,
            graph_run_pk=graph_run_pk,
        )

        created = updated = 0
        for concept, path, previous, preflight_sha in plan:
            managed = self._managed_block(concept, active_graphs)
            if previous is None:
                self._assert_unchanged(path, None)
                full = self._new_note_text(concept, managed)
                _atomic_create(path, full.encode("utf-8"))
                created += 1
            else:
                existing_managed = _managed_text(previous)
                self._assert_unchanged(path, preflight_sha)
                if _managed_equal(existing_managed, managed):
                    full = previous
                else:
                    full = _replace_managed(previous, managed)
                    _atomic_replace(path, full.encode("utf-8"))
                    updated += 1
            self.repository.upsert_concept_note_publication(
                knowledge_concept_pk=concept.knowledge_concept_pk,
                vault_path=self.vault_path,
                concepts_dir=self.concepts_dir,
                output_path=path,
                managed_sha256=_managed_sha256(managed),
                full_sha256=_sha256_file(path),
                status="ACTIVE",
            )

        anchor_path, anchor_created, anchor_updated = self._persist_anchor(
            lecture=lecture,
            lecture_pub=lecture_pub,
            active_graphs=active_graphs,
            preflight=anchor_preflight,
        )

        # Selection becomes active only after all Markdown writes and registry updates succeed.
        for legacy_lecture_pk, legacy_graph_run_pk in inferred.items():
            if legacy_lecture_pk == lecture.lecture_pk:
                continue
            self.repository.set_concept_graph_projection_selection(
                lecture_pk=legacy_lecture_pk,
                graph_run_pk=legacy_graph_run_pk,
                vault_path=self.vault_path,
                lecture_notes_dir=self.lecture_notes_dir,
                concepts_dir=self.concepts_dir,
            )
        self.repository.set_concept_graph_projection_selection(
            lecture_pk=lecture.lecture_pk,
            graph_run_pk=graph_run_pk,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
        )

        return ConceptGraphPublicationReport(
            graph_run_pk=graph_run_pk,
            lecture_id=lecture_id,
            concept_note_count=len(desired_concept_pks),
            concept_note_created_count=created,
            concept_note_updated_count=updated,
            lecture_version_number=lecture_pub.version_number,
            lecture_output_path=lecture_pub.output_path,
            lecture_reused=lecture_pub.reused,
            anchor_output_path=anchor_path,
            anchor_created=anchor_created,
            anchor_updated=anchor_updated,
            conflicts=(),
        )
