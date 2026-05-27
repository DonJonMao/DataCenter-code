from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re

from datacenter_rag.document_ir.models import DocumentIR
from datacenter_rag.ingestion.scanner import scan_paths
from datacenter_rag.llm.providers import LLMResponse, SupportsLLM
from datacenter_rag.parsers.factory import ParserFactory
from datacenter_rag.section_ner_string.hierarchy import build_section_hierarchy
from datacenter_rag.section_ner_string.models import SectionIndexArtifact, SectionIndexEntry
from datacenter_rag.section_ner_string.prompts import build_messages, normalize_payload, prompt_input_hash


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCED_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


class SectionNERStringPipeline:
    def __init__(
        self,
        *,
        parser_factory: ParserFactory,
        llm_client: SupportsLLM,
        llm_model: str,
        output_dir: str | Path,
    ) -> None:
        self.parser_factory = parser_factory
        self.llm_client = llm_client
        self.llm_model = llm_model
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def build_paths(self, paths: list[str | Path], *, force: bool = False) -> list[dict]:
        results: list[dict] = []
        for source_document in scan_paths(paths):
            try:
                document = self.parser_factory.parse(source_document.file_path)
                artifact = self.build_document(document, force=force)
                artifact_path = self.output_dir / f"{artifact.document_id}.section_ner_string.json"
                results.append(
                    {
                        "document_id": artifact.document_id,
                        "file_name": artifact.file_name,
                        "doc_type": artifact.doc_type,
                        "artifact_path": str(artifact_path),
                        "section_count": len(artifact.entries),
                    }
                )
            except Exception as exc:
                results.append(
                    {
                        "file_name": source_document.file_name,
                        "file_path": source_document.file_path,
                        "error": str(exc),
                    }
                )
        return results

    def build_document(self, document: DocumentIR, *, force: bool = False) -> SectionIndexArtifact:
        artifact_path = self.output_dir / f"{document.document_id}.section_ner_string.json"
        if artifact_path.exists() and not force:
            return SectionIndexArtifact.model_validate_json(artifact_path.read_text(encoding="utf-8"))

        hierarchy = build_section_hierarchy(document)
        cache_dir = self.output_dir / "cache" / document.document_id
        cache_dir.mkdir(parents=True, exist_ok=True)

        built_entries: dict[str, SectionIndexEntry] = {}
        for node in hierarchy.post_order_nodes():
            child_entries = [
                built_entries[section_id]
                for section_id in node.child_section_ids
                if section_id in built_entries
            ]
            messages, prompt_text, direct_excerpt, truncated = build_messages(
                document,
                node,
                child_entries=child_entries,
            )
            input_hash = prompt_input_hash(prompt_text)
            cache_path = cache_dir / f"{node.section_id}.json"

            if cache_path.exists() and not force:
                cached_entry = SectionIndexEntry.model_validate_json(cache_path.read_text(encoding="utf-8"))
                if cached_entry.prompt_input_hash == input_hash:
                    built_entries[node.section_id] = cached_entry
                    continue

            has_incremental_direct_content = any(
                block.text.strip() and block.block_type.value not in {"heading", "sheet"}
                for block in node.direct_blocks
            )
            if child_entries and not has_incremental_direct_content:
                response = LLMResponse(text='{"summary":"","index_terms":[],"index_string":""}')
                payload = {"summary": "", "index_terms": [], "index_string": ""}
            else:
                response = self.llm_client.generate(messages)
                payload = self._parse_json_payload(response)
            summary, index_terms, index_string = normalize_payload(
                payload,
                node=node,
                child_entries=child_entries,
            )
            entry = SectionIndexEntry(
                section_id=node.section_id,
                title=node.title,
                section_path=node.section_path,
                level=node.level,
                parent_section_id=node.parent_section_id,
                child_section_ids=node.child_section_ids,
                source_kind=node.source_kind,
                is_leaf=node.is_leaf,
                direct_block_ids=[block.block_id for block in node.direct_blocks],
                direct_block_count=len(node.direct_blocks),
                direct_text_excerpt=direct_excerpt,
                direct_text_truncated=truncated,
                child_index_strings=[child.index_string for child in child_entries],
                summary=summary,
                index_terms=index_terms,
                index_string=index_string,
                prompt_input_hash=input_hash,
                llm_model=self.llm_model,
                metadata={
                    "content_hash": self._content_hash(node, child_entries),
                    "response_preview": response.text[:500],
                },
            )
            cache_path.write_text(entry.model_dump_json(indent=2), encoding="utf-8")
            built_entries[node.section_id] = entry

        artifact = SectionIndexArtifact(
            document_id=document.document_id,
            file_name=document.file_name,
            doc_type=document.doc_type,
            source_path=document.source_path,
            llm_model=self.llm_model,
            entries=sorted(
                built_entries.values(),
                key=lambda item: (item.level, item.section_path, item.section_id),
            ),
            metadata={"root_section_id": hierarchy.root_section_id},
        )
        artifact_path.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
        return artifact

    def _parse_json_payload(self, response: LLMResponse) -> dict:
        candidates = self._json_candidates(response.text)
        for candidate in candidates:
            try:
                payload = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                return payload
        raise ValueError("LLM response is not valid JSON.")

    def _json_candidates(self, text: str) -> list[str]:
        cleaned = text.strip()
        without_think = _THINK_BLOCK_RE.sub("", cleaned).strip()
        candidates: list[str] = []
        for candidate in (without_think, cleaned):
            self._append_candidate(candidates, candidate)
            for fenced in _FENCED_BLOCK_RE.findall(candidate):
                self._append_candidate(candidates, fenced.strip())
            for obj in self._extract_json_objects(candidate):
                self._append_candidate(candidates, obj)
        return candidates

    def _append_candidate(self, candidates: list[str], candidate: str) -> None:
        normalized = candidate.strip()
        if not normalized or normalized in candidates:
            return
        candidates.append(normalized)

    def _extract_json_objects(self, text: str) -> list[str]:
        objects: list[str] = []
        start_index: int | None = None
        depth = 0
        in_string = False
        escaped = False
        for index, char in enumerate(text):
            if escaped:
                escaped = False
                continue
            if char == "\\" and in_string:
                escaped = True
                continue
            if char == '"':
                in_string = not in_string
                continue
            if in_string:
                continue
            if char == "{":
                if depth == 0:
                    start_index = index
                depth += 1
                continue
            if char == "}" and depth > 0:
                depth -= 1
                if depth == 0 and start_index is not None:
                    objects.append(text[start_index : index + 1].strip())
                    start_index = None
        return objects

    def _content_hash(self, node, child_entries: list[SectionIndexEntry]) -> str:
        payload = {
            "section_id": node.section_id,
            "section_path": node.section_path,
            "title": node.title,
            "direct_blocks": [
                {
                    "block_id": block.block_id,
                    "text": block.text,
                    "block_type": block.block_type.value,
                    "metadata": block.metadata,
                }
                for block in node.direct_blocks
            ],
            "child_index_strings": [entry.index_string for entry in child_entries],
        }
        return sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
