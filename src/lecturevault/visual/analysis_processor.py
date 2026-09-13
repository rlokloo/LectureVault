from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from lecturevault.config import AppConfig
from lecturevault.db.repository import LectureVaultRepository

from .models import VisualAnalysisResult, VisualImportance
from .openai_vision import OpenAIVisualAnalyzer


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


class VisualAnalysisProcessor:
    def __init__(
        self,
        *,
        app_config: AppConfig,
        repository: LectureVaultRepository,
        analyzer: OpenAIVisualAnalyzer | None = None,
    ):
        self.app_config = app_config
        self.repository = repository
        self.config = app_config.visual_grounding
        self.analyzer = analyzer or OpenAIVisualAnalyzer(
            model=self.config.ai_model,
            api_key_env=self.config.api_key_env,
            timeout_sec=self.config.timeout_sec,
            max_retries=self.config.max_retries,
            image_detail=self.config.image_detail,
        )

    @staticmethod
    def _hash_input(*, image_sha256: str, context: str, prompt_version: str) -> str:
        digest = hashlib.sha256()
        digest.update(image_sha256.encode())
        digest.update(b"\0")
        digest.update(context.encode("utf-8"))
        digest.update(b"\0")
        digest.update(prompt_version.encode())
        return digest.hexdigest()

    def _context_for_visual(self, visual) -> str:
        locator = json.loads(visual.locator_json)
        blocks = self.repository.list_resource_blocks(version_pk=visual.version_pk)
        parts: list[str] = []
        for block in blocks:
            try:
                block_locator = json.loads(block.locator_json)
            except Exception:
                continue
            same = False
            if "slide" in locator and block_locator.get("slide") == locator["slide"]:
                same = True
            elif "page" in locator and block_locator.get("page") == locator["page"]:
                same = True
            if same and block.text.strip():
                parts.append(block.text.strip())
        return "\n\n".join(parts)[:16000]

    def _analysis_path(self, *, resource_pk: str, visual_pk: str, input_hash: str) -> Path:
        return (
            self.app_config.paths.data_dir
            / "resources"
            / "visual_analysis"
            / resource_pk
            / visual_pk
            / f"{input_hash[:12]}_{self.config.prompt_version}.json"
        )

    def analyze_resource(
        self,
        *,
        resource_pk: str,
        min_importance: str | VisualImportance | None = None,
        force: bool = False,
        max_visuals: int | None = None,
    ) -> list[VisualAnalysisResult]:
        resource = self.repository.get_resource(resource_pk)
        if resource is None:
            raise KeyError(f"Resource not found: {resource_pk}")
        version = self.repository.get_latest_resource_version(resource_pk)
        if version is None:
            return []
        threshold = VisualImportance.parse(min_importance or self.config.ai_min_importance)
        visuals = self.repository.list_resource_visuals(version_pk=version.version_pk)
        selected = [v for v in visuals if VisualImportance.parse(v.importance).rank >= threshold.rank]
        if max_visuals is not None:
            selected = selected[: max(0, int(max_visuals))]

        results: list[VisualAnalysisResult] = []
        for visual in selected:
            context = self._context_for_visual(visual)
            input_hash = self._hash_input(
                image_sha256=visual.image_sha256,
                context=context,
                prompt_version=self.config.prompt_version,
            )
            existing = None if force else self.repository.get_resource_visual_analysis(
                visual_pk=visual.visual_pk,
                provider=self.analyzer.provider,
                model=self.analyzer.model,
                prompt_version=self.config.prompt_version,
                input_hash=input_hash,
            )
            if existing is not None and existing.status == "COMPLETED" and Path(existing.output_path).exists():
                results.append(
                    VisualAnalysisResult(
                        visual_pk=visual.visual_pk,
                        analysis_pk=existing.analysis_pk,
                        resource_pk=resource_pk,
                        visual_id=visual.visual_id,
                        model=existing.model,
                        reused=True,
                        output=json.loads(existing.output_json),
                        input_tokens=existing.input_tokens,
                        output_tokens=existing.output_tokens,
                        estimated_cost_usd=existing.estimated_cost,
                    )
                )
                continue

            payload, input_tokens, output_tokens, request_id = self.analyzer.analyze(
                image_path=Path(visual.image_path),
                context_text=context,
                resource_name=resource.file_name or resource.file_path_or_url,
                locator=json.loads(visual.locator_json),
            )
            estimated = (
                (float(input_tokens or 0) / 1_000_000.0) * self.config.input_price_per_million_usd
                + (float(output_tokens or 0) / 1_000_000.0) * self.config.output_price_per_million_usd
            )
            analysis_path = self._analysis_path(
                resource_pk=resource_pk,
                visual_pk=visual.visual_pk,
                input_hash=input_hash,
            )
            _atomic_json(
                analysis_path,
                {
                    "schema_version": "1.0",
                    "visual_pk": visual.visual_pk,
                    "resource_pk": resource_pk,
                    "visual_id": visual.visual_id,
                    "locator": json.loads(visual.locator_json),
                    "image_path": visual.image_path,
                    "image_sha256": visual.image_sha256,
                    "importance": visual.importance,
                    "provider": self.analyzer.provider,
                    "model": self.analyzer.model,
                    "prompt_version": self.config.prompt_version,
                    "request_id": request_id,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "estimated_cost_usd": estimated,
                    "analysis": payload,
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                },
            )
            saved = self.repository.create_resource_visual_analysis(
                visual_pk=visual.visual_pk,
                provider=self.analyzer.provider,
                model=self.analyzer.model,
                prompt_version=self.config.prompt_version,
                input_hash=input_hash,
                output_json=json.dumps(payload, ensure_ascii=False, sort_keys=True),
                output_path=analysis_path,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                estimated_cost=estimated,
                status="COMPLETED",
            )
            results.append(
                VisualAnalysisResult(
                    visual_pk=visual.visual_pk,
                    analysis_pk=saved.analysis_pk,
                    resource_pk=resource_pk,
                    visual_id=visual.visual_id,
                    model=saved.model,
                    reused=False,
                    output=payload,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    estimated_cost_usd=estimated,
                )
            )
        return results
