from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import hashlib
import json
import os
import tempfile

import yaml

from lecturevault import __version__
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.notes.foundation import NOTE_CLASS_ORDER, section_audio_evidence_ranges, _fmt_audio_time

PUBLICATION_CONTRACT_VERSION = "stage111-target-scoped-publication-v2"
OBSIDIAN_RENDERER_VERSION = "stage112-obsidian-writer-v1"
PUBLICATION_ARTIFACT_SCHEMA = "stage11-obsidian-note-v1"


class ObsidianPublicationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ObsidianPublicationReport:
    publication_run_pk: str
    published_note_pk: str
    lecture_id: str
    version_number: int
    output_path: Path
    content_sha256: str
    publication_status: str
    held_section_count: int
    warning_count: int
    reused: bool
    wrote_file: bool

@dataclass(frozen=True)
class ObsidianPublicationPreview:
    lecture_id: str
    publication_run_pk: str | None
    published_note_pk: str | None
    version_number: int
    output_path: Path
    content_sha256: str
    publication_status: str
    held_section_count: int
    warning_count: int
    would_reuse: bool
    reuse_reason: str
    input_hash: str
    contract_version: str
    renderer_version: str
    graph_run_pk: str | None
    markdown: str


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _json_hash(value: Any) -> str:
    return _sha256_bytes(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )


def _verified_file(path_text: str | None, expected_sha: str | None, label: str) -> Path:
    if not path_text or not expected_sha:
        raise ObsidianPublicationError(f"{label} provenance is missing")
    path = Path(path_text)
    if not path.is_file():
        raise ObsidianPublicationError(f"{label} file is missing: {path}")
    actual = _sha256_file(path)
    if actual.lower() != expected_sha.lower():
        raise ObsidianPublicationError(f"{label} has been modified: {path}")
    return path


def _safe_yaml(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False).rstrip()


def _atomic_create(path: Path, data: bytes) -> None:
    """Create a new file without ever replacing an existing path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, path)
        except (OSError, NotImplementedError):
            # Cross-platform fallback preserves no-overwrite semantics.
            with path.open("xb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
        if not path.is_file():
            raise ObsidianPublicationError(f"Failed to create published note: {path}")
    finally:
        tmp.unlink(missing_ok=True)


class ObsidianPublisher:
    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        vault_path: str | Path,
        lecture_notes_dir: str = "LectureVault",
    ):
        self.repository = repository
        self.vault_path = Path(vault_path).expanduser().resolve()
        self.lecture_notes_dir = lecture_notes_dir.strip().strip("/\\") or "LectureVault"

    def _publication_context(
        self, *, lecture_id: str, resolution_run_pk: str, concept_links: dict[str, str] | None,
        renderer_version: str, contract_version: str, graph_run_pk: str | None,
    ):
        rr = self.repository.get_verification_resolution_run(resolution_run_pk)
        if rr is None:
            raise ObsidianPublicationError(f"Resolution run not found: {resolution_run_pk}")
        if rr.status != "COMPLETED" or not rr.final_status:
            raise ObsidianPublicationError("Stage 11 requires a COMPLETED Stage 10.3 resolution run")
        if rr.final_status == "HOLD":
            raise ObsidianPublicationError("A fully held resolution run cannot be published")
        if not rr.resolved_note_run_pk or not rr.targeted_verification_run_pk:
            raise ObsidianPublicationError("Resolution run lacks resolved note / targeted verification provenance")

        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None or lecture.lecture_pk != rr.lecture_pk:
            raise ObsidianPublicationError("Lecture does not match the resolution run")
        course = self.repository.get_course_by_pk(lecture.course_pk)
        if course is None:
            raise ObsidianPublicationError("Course missing for lecture")
        note_run = self.repository.get_note_generation_run(rr.resolved_note_run_pk)
        verification_run = self.repository.get_verification_run(rr.targeted_verification_run_pk)
        if note_run is None or note_run.status != "COMPLETED":
            raise ObsidianPublicationError("Resolved note run is not COMPLETED")
        if verification_run is None or verification_run.status != "COMPLETED":
            raise ObsidianPublicationError("Targeted verification run is not COMPLETED")
        if verification_run.note_run_pk != note_run.note_run_pk:
            raise ObsidianPublicationError("Targeted verification does not verify the resolved note")

        _verified_file(note_run.artifact_path, note_run.artifact_sha256, "Resolved note artifact")
        _verified_file(verification_run.report_path, verification_run.report_sha256, "Verification report")
        resolution_artifact = _verified_file(rr.artifact_path, rr.artifact_sha256, "Resolution artifact")
        resolution_payload = json.loads(resolution_artifact.read_text(encoding="utf-8"))
        if resolution_payload.get("resolved_note_run_pk") != note_run.note_run_pk:
            raise ObsidianPublicationError("Resolution artifact note identity mismatch")
        if resolution_payload.get("targeted_verification_run_pk") != verification_run.verification_run_pk:
            raise ObsidianPublicationError("Resolution artifact verification identity mismatch")

        effective_held = set(resolution_payload.get("effective_held_section_pks") or [])
        accepted_warnings = set(resolution_payload.get("accepted_warning_section_pks") or [])
        sections = self.repository.list_note_concept_sections(note_run.note_run_pk)
        section_pks = {x.section_pk for x in sections}
        if not effective_held <= section_pks or not accepted_warnings <= section_pks:
            raise ObsidianPublicationError("Resolution artifact references a section outside the resolved note")

        links = concept_links or {}
        source_snapshot = {
            "resolution_run_pk": rr.resolution_run_pk,
            "resolution_artifact_sha256": rr.artifact_sha256,
            "resolved_note_run_pk": note_run.note_run_pk,
            "resolved_note_artifact_sha256": note_run.artifact_sha256,
            "verification_run_pk": verification_run.verification_run_pk,
            "verification_report_sha256": verification_run.report_sha256,
            "final_status": rr.final_status,
            "effective_held_section_pks": sorted(effective_held),
            "accepted_warning_section_pks": sorted(accepted_warnings),
            "contract_version": contract_version,
            "renderer_version": renderer_version,
            "concept_links": dict(sorted(links.items())),
            "graph_run_pk": graph_run_pk,
            "vault_path": str(self.vault_path),
            "lecture_notes_dir": self.lecture_notes_dir,
        }
        return (
            rr, lecture, course, note_run, verification_run, effective_held, accepted_warnings,
            links, _json_hash(source_snapshot),
        )

    def prepare(
        self, *, lecture_id: str, resolution_run_pk: str, concept_links: dict[str, str] | None = None,
        renderer_version: str = OBSIDIAN_RENDERER_VERSION,
        contract_version: str = PUBLICATION_CONTRACT_VERSION, graph_run_pk: str | None = None,
    ) -> ObsidianPublicationPreview:
        """Render and inspect a publication without mutating SQLite or the Vault."""
        (rr, lecture, course, note_run, verification_run, effective_held, accepted_warnings,
         links, input_hash) = self._publication_context(
            lecture_id=lecture_id, resolution_run_pk=resolution_run_pk, concept_links=concept_links,
            renderer_version=renderer_version, contract_version=contract_version, graph_run_pk=graph_run_pk,
        )
        pub_run = self.repository.find_note_publication_run(
            resolution_run_pk=rr.resolution_run_pk, contract_version=contract_version,
            renderer_version=renderer_version, input_hash=input_hash,
        )
        matching_notes = []
        if pub_run is not None:
            matching_notes = [
                n for n in self.repository.list_published_notes(lecture.lecture_pk)
                if n.publication_run_pk == pub_run.publication_run_pk
            ]
        for existing in reversed(matching_notes):
            path = Path(existing.output_path)
            if path.is_file() and _sha256_file(path).lower() == existing.content_sha256.lower():
                # Reuse means the immutable registered file is authoritative. Reading it also
                # avoids changing historical frontmatter merely because the package version moved on.
                markdown = path.read_text(encoding="utf-8")
                return ObsidianPublicationPreview(
                    lecture_id=lecture.lecture_id, publication_run_pk=pub_run.publication_run_pk,
                    published_note_pk=existing.published_note_pk, version_number=existing.version_number,
                    output_path=path, content_sha256=existing.content_sha256,
                    publication_status=existing.publication_status, held_section_count=existing.held_section_count,
                    warning_count=existing.warning_count, would_reuse=True,
                    reuse_reason="intact semantic publication", input_hash=input_hash,
                    contract_version=contract_version, renderer_version=renderer_version,
                    graph_run_pk=graph_run_pk, markdown=markdown,
                )

        version = self.repository.next_published_note_version(
            lecture.lecture_pk, vault_path=self.vault_path, lecture_notes_dir=self.lecture_notes_dir
        )
        output_dir = self.vault_path / self.lecture_notes_dir / course.course_code / course.term
        while True:
            filename = lecture.lecture_id + (".md" if version == 1 else f"__v{version:03d}.md")
            output_path = output_dir / filename
            if not output_path.exists():
                break
            version += 1
        markdown = self._render(
            lecture=lecture, course=course, note_run=note_run, verification_run=verification_run, rr=rr,
            version_number=version, effective_held=effective_held, accepted_warnings=accepted_warnings,
            concept_links=links, graph_run_pk=graph_run_pk,
        )
        reason = "no matching semantic publication" if pub_run is None else "matching publication is missing or user-edited"
        return ObsidianPublicationPreview(
            lecture_id=lecture.lecture_id,
            publication_run_pk=None if pub_run is None else pub_run.publication_run_pk,
            published_note_pk=None, version_number=version, output_path=output_path,
            content_sha256=_sha256_bytes(markdown.encode("utf-8")), publication_status=rr.final_status,
            held_section_count=len(effective_held), warning_count=len(accepted_warnings),
            would_reuse=False, reuse_reason=reason, input_hash=input_hash,
            contract_version=contract_version, renderer_version=renderer_version,
            graph_run_pk=graph_run_pk, markdown=markdown,
        )

    def publish(
        self, *, lecture_id: str, resolution_run_pk: str, concept_links: dict[str, str] | None = None,
        renderer_version: str = OBSIDIAN_RENDERER_VERSION,
        contract_version: str = PUBLICATION_CONTRACT_VERSION, graph_run_pk: str | None = None,
    ) -> ObsidianPublicationReport:
        preview = self.prepare(
            lecture_id=lecture_id, resolution_run_pk=resolution_run_pk, concept_links=concept_links,
            renderer_version=renderer_version, contract_version=contract_version, graph_run_pk=graph_run_pk,
        )
        rr, lecture, _, note_run, verification_run, _, _, _, _ = self._publication_context(
            lecture_id=lecture_id, resolution_run_pk=resolution_run_pk, concept_links=concept_links,
            renderer_version=renderer_version, contract_version=contract_version, graph_run_pk=graph_run_pk,
        )
        pub_run, _ = self.repository.create_note_publication_run(
            lecture_pk=lecture.lecture_pk, resolution_run_pk=rr.resolution_run_pk,
            resolved_note_run_pk=note_run.note_run_pk, verification_run_pk=verification_run.verification_run_pk,
            contract_version=contract_version, renderer_version=renderer_version, input_hash=preview.input_hash,
            vault_path=self.vault_path, lecture_notes_dir=self.lecture_notes_dir,
        )
        # Re-evaluate after the run row exists. This keeps publication race-safe while prepare() itself remains pure.
        preview = self.prepare(
            lecture_id=lecture_id, resolution_run_pk=resolution_run_pk, concept_links=concept_links,
            renderer_version=renderer_version, contract_version=contract_version, graph_run_pk=graph_run_pk,
        )
        if preview.would_reuse and preview.published_note_pk:
            return ObsidianPublicationReport(
                publication_run_pk=pub_run.publication_run_pk, published_note_pk=preview.published_note_pk,
                lecture_id=lecture.lecture_id, version_number=preview.version_number,
                output_path=preview.output_path, content_sha256=preview.content_sha256,
                publication_status=preview.publication_status, held_section_count=preview.held_section_count,
                warning_count=preview.warning_count, reused=True, wrote_file=False,
            )

        data = preview.markdown.encode("utf-8")
        _atomic_create(preview.output_path, data)
        if _sha256_file(preview.output_path) != preview.content_sha256:
            raise ObsidianPublicationError("Published file hash mismatch after write")
        published = self.repository.add_published_note(
            publication_run_pk=pub_run.publication_run_pk, lecture_pk=lecture.lecture_pk,
            version_number=preview.version_number, output_path=preview.output_path,
            content_sha256=preview.content_sha256, source_input_hash=preview.input_hash,
            publication_status=preview.publication_status, held_section_count=preview.held_section_count,
            warning_count=preview.warning_count,
        )
        self.repository.finalize_note_publication_run(pub_run.publication_run_pk)
        self.repository.create_artifact(
            lecture_pk=lecture.lecture_pk, artifact_type="OBSIDIAN_LECTURE_NOTE",
            file_path=preview.output_path, schema_version=PUBLICATION_ARTIFACT_SCHEMA,
            sha256=preview.content_sha256, producer="LectureVault", producer_version=renderer_version,
        )
        return ObsidianPublicationReport(
            publication_run_pk=pub_run.publication_run_pk, published_note_pk=published.published_note_pk,
            lecture_id=lecture.lecture_id, version_number=preview.version_number,
            output_path=preview.output_path, content_sha256=preview.content_sha256,
            publication_status=preview.publication_status, held_section_count=preview.held_section_count,
            warning_count=preview.warning_count, reused=False, wrote_file=True,
        )

    def _omitted_enrichments(self, rr, note_run_pk: str) -> set[str]:
        applied = {
            r.resolution_pk: r
            for r in self.repository.list_verification_resolutions(rr.resolution_run_pk)
            if r.approval_state == "APPLIED" and r.action == "OMIT_AI_ENRICHMENT"
        }
        if not applied:
            return set()
        overrides = {
            o.resolution_pk: o
            for o in self.repository.list_verification_resolution_overrides(rr.resolution_run_pk)
        }
        source_sections = {
            s.section_pk: s.concept_id
            for s in self.repository.list_note_concept_sections(rr.source_note_run_pk)
        }
        resolved_sections = {
            s.concept_id: s.section_pk
            for s in self.repository.list_note_concept_sections(note_run_pk)
        }
        source_enrich = {
            e.enrichment_pk: e for e in self.repository.list_note_ai_enrichments(rr.source_note_run_pk)
        }
        resolved_by_key = {
            (s.section_pk, e.position): e.enrichment_pk
            for s in self.repository.list_note_concept_sections(note_run_pk)
            for e in self.repository.list_note_ai_enrichments(note_run_pk)
            if e.section_pk == s.section_pk
        }
        omitted: set[str] = set()
        for pk in applied:
            ov = overrides.get(pk)
            if ov is None or not ov.omit_flag:
                continue
            src = source_enrich.get(ov.original_target_pk)
            if src is None:
                continue
            concept_id = source_sections[src.section_pk]
            resolved_section_pk = resolved_sections[concept_id]
            resolved_pk = resolved_by_key.get((resolved_section_pk, src.position))
            if resolved_pk:
                omitted.add(resolved_pk)
        return omitted

    def _render(self, *, lecture, course, note_run, verification_run, rr, version_number: int,
                effective_held: set[str], accepted_warnings: set[str], concept_links: dict[str, str],
                graph_run_pk: str | None) -> str:
        sections = self.repository.list_note_concept_sections(note_run.note_run_pk)
        units = self.repository.list_note_summary_units(note_run.note_run_pk)
        enrichments = self.repository.list_note_ai_enrichments(note_run.note_run_pk)
        omitted = self._omitted_enrichments(rr, note_run.note_run_pk)
        units_by_section: dict[str, list[Any]] = {}
        for unit in units:
            units_by_section.setdefault(unit.section_pk, []).append(unit)
        enrich_by_section: dict[str, list[Any]] = {}
        for item in enrichments:
            if item.enrichment_pk not in omitted:
                enrich_by_section.setdefault(item.section_pk, []).append(item)

        speaker_roles = {
            (c.speaker_role, c.speaker_label)
            for c in self.repository.list_atomic_claims(note_run.claim_run_pk)
            if c.speaker_role or c.speaker_label
        }
        speaker_role = next(iter(speaker_roles))[0] if len(speaker_roles) == 1 else ("MIXED" if speaker_roles else "UNKNOWN")
        speaker_label = next(iter(speaker_roles))[1] if len(speaker_roles) == 1 else None
        frontmatter = {
            "lecture_id": lecture.lecture_id,
            "course": course.course_code,
            "term": course.term,
            "lecture_date": lecture.lecture_date.isoformat(),
            "lecture_sequence": lecture.lecture_sequence,
            "speaker_role": speaker_role,
            "speaker_label": speaker_label,
            "lecturevault_version": __version__,
            "publication_version": version_number,
            "publication_status": rr.final_status,
            "canonical_pk": note_run.canonical_pk,
            "claim_run_pk": note_run.claim_run_pk,
            "grouping_run_pk": note_run.grouping_run_pk,
            "source_note_run_pk": rr.source_note_run_pk,
            "resolved_note_run_pk": note_run.note_run_pk,
            "verification_run_pk": verification_run.verification_run_pk,
            "resolution_run_pk": rr.resolution_run_pk,
            "held_section_count": len(effective_held),
            "warning_count": len(accepted_warnings),
            "tags": ["lecturevault/lecture"],
        }
        if graph_run_pk:
            frontmatter["concept_graph_run_pk"] = graph_run_pk
        lines = ["---", _safe_yaml(frontmatter), "---", "", f"# {course.name_en}", "", f"**{lecture.lecture_date.isoformat()} · L{lecture.lecture_sequence:02d}**", ""]
        if effective_held:
            lines.extend([f"> Verified publication with {len(effective_held)} section(s) held for review.", ""])
        elif accepted_warnings:
            lines.extend([f"> Verified publication with {len(accepted_warnings)} accepted verification warning(s).", ""])
        else:
            lines.extend(["> Verified LectureVault publication.", ""])

        headings = {
            "ACADEMIC": "Academic Concepts",
            "LAB_PROCEDURE": "Lab Practice",
            "ADMINISTRATIVE": "Course Administration",
            "OTHER": "Other",
        }
        by_class: dict[str, list[Any]] = {key: [] for key in NOTE_CLASS_ORDER}
        for section in sections:
            if section.section_pk not in effective_held:
                by_class.setdefault(section.concept_class, []).append(section)
        for klass in NOTE_CLASS_ORDER:
            rows = by_class.get(klass, [])
            if not rows:
                continue
            lines.extend([f"## {headings[klass]}", ""])
            for section in sorted(rows, key=lambda x: x.section_order):
                title = f"{section.display_name_en} · {section.display_name_ko}"
                target = concept_links.get(section.concept_id)
                heading = f"### [[{target}|{title}]]" if target else f"### {title}"
                lines.extend([heading, "", "#### English"])
                pair_map: dict[str, dict[str, Any]] = {}
                for u in units_by_section.get(section.section_pk, []):
                    pair_map.setdefault(u.pair_id, {})[u.language] = u
                for pair in sorted(pair_map.values(), key=lambda x: (x["EN"].position, x["EN"].pair_id)):
                    prefix = "1." if pair["EN"].unit_type == "STEP" else "-"
                    lines.append(f"{prefix} {pair['EN'].text}")
                lines.extend(["", "#### 한국어"])
                for pair in sorted(pair_map.values(), key=lambda x: (x["KO"].position, x["KO"].pair_id)):
                    prefix = "1." if pair["KO"].unit_type == "STEP" else "-"
                    lines.append(f"{prefix} {pair['KO'].text}")
                ai = sorted(enrich_by_section.get(section.section_pk, []), key=lambda x: x.position)
                if ai:
                    lines.extend(["", "#### Additional Explanation — AI"])
                    for item in ai:
                        lines.append(f"- {item.text}")
                audio = section_audio_evidence_ranges(
                    self.repository,
                    grouping_run_pk=note_run.grouping_run_pk,
                    concept_pk=section.concept_pk,
                )
                lines.extend(["", "<details>", "<summary>Lecture Evidence</summary>", "", "🎧 Original audio"])
                for item in audio:
                    lines.append(f"- {_fmt_audio_time(item.start_sec)}–{_fmt_audio_time(item.end_sec)} · {item.segment_id}")
                lines.extend(["", "※ Chunk-level evidence ranges; not exact sentence timestamps.", "", "</details>", ""])

        if accepted_warnings:
            lines.extend(["## Verification Warnings", ""])
            results = self.repository.list_verification_results(verification_run.verification_run_pk)
            for section in sorted((s for s in sections if s.section_pk in accepted_warnings), key=lambda x: x.section_order):
                lines.extend([f"### {section.display_name_en} · {section.display_name_ko}", ""])
                for result in results:
                    if result.section_pk == section.section_pk and result.dimension == "RESOURCE_CONSISTENCY" and result.verdict != "SUPPORTED":
                        lines.append(f"- {result.rationale}")
                lines.append("")

        if effective_held:
            lines.extend(["## Held for Review", ""])
            gates = {g.target_pk: g for g in self.repository.list_publication_gates(verification_run.verification_run_pk)}
            results = self.repository.list_verification_results(verification_run.verification_run_pk)
            for section in sorted((s for s in sections if s.section_pk in effective_held), key=lambda x: x.section_order):
                lines.extend([f"### {section.display_name_en} · {section.display_name_ko}", "", "**Publication status:** HOLD", ""])
                reasons = [r.rationale for r in results if r.section_pk == section.section_pk and r.severity == "BLOCKING"]
                if reasons:
                    lines.append("**Reason:**")
                    for reason in reasons:
                        # Targeted re-verification preserves source-result identity in
                        # an internal prefix. Keep that provenance in JSON/DB, but do
                        # not expose an implementation PK in the human-facing note.
                        if reason.startswith("[reused:") and "] " in reason:
                            reason = reason.split("] ", 1)[1]
                        lines.append(f"- {reason}")
                elif section.section_pk in gates and gates[section.section_pk].reason:
                    lines.append(f"**Reason:** {gates[section.section_pk].reason}")
                else:
                    lines.append("**Reason:** Held by the Stage 10 publication gate.")
                lines.extend(["", "This section is not included in the verified lecture-note body.", ""])
        return "\n".join(lines).rstrip() + "\n"
