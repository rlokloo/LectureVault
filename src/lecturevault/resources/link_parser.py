from __future__ import annotations

from .base import ResourceParser
from .models import ParsedResourceData, ResourceBlockData, ResourceCandidate


class LinkResourceParser(ResourceParser):
    name = "lecturevault-link"
    version = "stage5-v1"

    def supports(self, candidate: ResourceCandidate) -> bool:
        return candidate.is_url

    def parse(self, candidate: ResourceCandidate, *, max_block_chars: int) -> ParsedResourceData:
        title = candidate.metadata.get("title") or candidate.display_name
        text = f"{title}\n{candidate.source}".strip()
        return ParsedResourceData(
            parser_name=self.name,
            parser_version=self.version,
            metadata={"url": candidate.source, **candidate.metadata},
            blocks=(
                ResourceBlockData(
                    block_id="LINK",
                    ordinal=0,
                    block_type="REFERENCE_LINK",
                    text=text,
                    locator={"url": candidate.source},
                    metadata=candidate.metadata,
                ),
            ),
        )
