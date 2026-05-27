from __future__ import annotations

import re
from hashlib import md5
from typing import Callable

from datacenter_rag.document_ir.models import DocumentIR
from datacenter_rag.fact_builder.models import CanonicalFact, Evidence, EvidenceLocator, FactBundle
from datacenter_rag.ontology.models import Entity, ScopeStatus, SlotPolicy, ValueType
from datacenter_rag.utils.text import similarity


class RuleBasedFactBuilder:
    def __init__(self, slot_policies: list[SlotPolicy], entities: list[Entity]) -> None:
        self.slot_policies = {item.slot_code: item for item in slot_policies}
        self.entities = entities

    def build(self, document: DocumentIR) -> FactBundle:
        bundle = FactBundle()
        full_text = document.full_text()
        extractions: list[Callable[[DocumentIR, str], list[CanonicalFact]]] = [
            self._extract_data_center_name,
            self._extract_address,
            self._extract_building_code,
            self._extract_utility_count,
            self._extract_generator_count,
            self._extract_generator_unit,
            self._extract_temperature_range,
            self._extract_humidity_range,
            self._extract_rack_spec,
            self._extract_tier_level,
            self._extract_fire_system,
            self._extract_cooling_mode,
        ]
        for extractor in extractions:
            for fact in extractor(document, full_text):
                evidence = self._make_evidence(document, fact.raw_value)
                fact.evidence_ids.append(evidence.evidence_id)
                bundle.evidences.append(evidence)
                bundle.facts.append(fact)
        return bundle

    def _resolve_entity(self, document: DocumentIR, scope_level: str) -> tuple[str | None, float]:
        searchable_text = f"{document.file_name}\n{document.full_text()[:1500]}"
        allowed_types = {
            "data_center": {"data_center"},
            "building": {"building", "data_center"},
            "floor": {"floor", "building", "data_center"},
            "room": {"room", "floor", "building", "data_center"},
            "rack": {"rack", "room", "floor", "building", "data_center"},
        }.get(scope_level, {scope_level, "data_center"})
        best_entity = None
        best_score = 0.0
        for entity in self.entities:
            if entity.entity_type not in allowed_types:
                continue
            score = similarity(searchable_text, entity.canonical_name)
            if entity.aliases:
                score = max(score, max(similarity(searchable_text, alias) for alias in entity.aliases))
            if entity.entity_type == scope_level:
                score += 0.1
            if score > best_score:
                best_entity = entity.entity_id
                best_score = score
        return best_entity, best_score

    def _make_fact(
        self,
        slot_code: str,
        raw_value: str,
        value: object,
        normalized_value: object,
        document: DocumentIR,
        scope_level: str,
        unit: str | None = None,
        confidence: float = 0.8,
    ) -> CanonicalFact:
        entity_id, entity_score = self._resolve_entity(document, scope_level)
        return CanonicalFact(
            fact_id=md5(f"{document.document_id}:{slot_code}:{raw_value}".encode("utf-8")).hexdigest()[:16],
            slot_code=slot_code,
            entity_id=entity_id,
            scope_level=scope_level,
            scope_status=ScopeStatus.EXACT if entity_id else ScopeStatus.UNSCOPED,
            scope_confidence=max(entity_score, 0.51 if entity_id else 0.3),
            candidate_entity_ids=[entity_id] if entity_id else [],
            scope_reason="Matched from document title and aliases" if entity_id else "No stable entity match",
            value_type=str(self.slot_policies[slot_code].value_type),
            value=value,
            normalized_value=normalized_value,
            unit=unit,
            raw_value=raw_value,
            confidence=confidence,
        )

    def _make_evidence(self, document: DocumentIR, quote: str) -> Evidence:
        block_id = None
        sheet = None
        row = None
        paragraph_index = None
        metadata = {}
        for block in document.blocks:
            if quote and quote in block.text:
                block_id = block.block_id
                sheet = block.location.sheet_name
                row = block.location.row_index
                paragraph_index = block.location.paragraph_index
                metadata = dict(block.metadata)
                metadata.setdefault("section_id", block.section_id)
                metadata.setdefault("section_path", list(block.section_path))
                break
        evidence_id = md5(f"{document.document_id}:{quote}".encode("utf-8")).hexdigest()[:16]
        return Evidence(
            evidence_id=evidence_id,
            document_id=document.document_id,
            block_id=block_id,
            quote=quote,
            locator=EvidenceLocator(
                file_path=document.source_path,
                sheet=sheet,
                row=row,
                paragraph_index=paragraph_index,
            ),
            metadata=metadata,
        )

    def _extract_data_center_name(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        entity_id, _ = self._resolve_entity(document, "data_center")
        if not entity_id:
            return []
        entity = next(item for item in self.entities if item.entity_id == entity_id)
        return [
            self._make_fact(
                slot_code="location.data_center_name",
                raw_value=entity.canonical_name,
                value=entity.canonical_name,
                normalized_value=entity.canonical_name,
                document=document,
                scope_level="data_center",
                confidence=0.95,
            )
        ]

    def _extract_address(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        pattern = re.compile(r"位于(?P<address>.+?)(?:。|，总建筑面积|，规划总建筑面积|，分为|，项目总用地)")
        match = pattern.search(full_text)
        if not match:
            return []
        address = match.group("address").strip("，。 ")
        address = re.sub(r"^(位于)+", "", address).strip()
        return [
            self._make_fact(
                slot_code="location.address",
                raw_value=match.group(0),
                value=address,
                normalized_value=address,
                document=document,
                scope_level="data_center",
                confidence=0.92,
            )
        ]

    def _extract_building_code(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        pattern = re.compile(r"(1#生产楼|2#生产楼|第二生产楼|[1-9]#楼|机房楼)")
        match = pattern.search(full_text)
        if not match:
            return []
        value = match.group(1)
        return [
            self._make_fact(
                slot_code="location.building_code",
                raw_value=value,
                value=value,
                normalized_value=value,
                document=document,
                scope_level="building",
                confidence=0.85,
            )
        ]

    def _extract_utility_count(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        pattern = re.compile(r"(?P<count>\d+)路(?:10kV|高压)?市电引入")
        match = pattern.search(full_text)
        if not match:
            return []
        count = int(match.group("count"))
        return [
            self._make_fact(
                slot_code="power.utility_input_count",
                raw_value=match.group(0),
                value=count,
                normalized_value=count,
                document=document,
                scope_level="building",
                confidence=0.9,
            )
        ]

    def _extract_generator_count(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        patterns = [
            re.compile(r"(?:配置(?:有)?|应急电源配置了)(?P<count>\d+)台(?:[0-9A-Za-z一-龥]*?)柴油发电机"),
            re.compile(r"配置(?P<count>\d+)组(?P<power>\d+)(?:kW|KW|kVA|KVA)柴油发电机组"),
        ]
        match = None
        for pattern in patterns:
            match = pattern.search(full_text)
            if match:
                break
        if not match:
            return []
        count = int(match.group("count"))
        return [
            self._make_fact(
                slot_code="power.generator_count",
                raw_value=match.group(0),
                value=count,
                normalized_value=count,
                document=document,
                scope_level="building",
                confidence=0.91,
            )
        ]

    def _extract_generator_unit(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        patterns = [
            re.compile(r"(?:容量为|额定功率(?:是)?)(?P<value>\d+)(?P<unit>kVA|KVA|kW|KW|千瓦)"),
            re.compile(r"配置\d+组(?P<value>\d+)(?P<unit>kVA|KVA|kW|KW)柴油发电机组"),
        ]
        match = None
        for pattern in patterns:
            match = pattern.search(full_text)
            if match:
                break
        if not match:
            return []
        unit = match.group("unit")
        value = int(match.group("value"))
        normalized = value if unit.lower() in {"kw", "千瓦"} else value
        return [
            self._make_fact(
                slot_code="power.generator_unit_kw",
                raw_value=match.group(0),
                value=value,
                normalized_value=normalized,
                document=document,
                scope_level="building",
                unit=unit,
                confidence=0.88,
            )
        ]

    def _extract_temperature_range(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        pattern = re.compile(r"机房温度(?P<low>\d+)℃[～\-~](?P<high>\d+)℃")
        match = pattern.search(full_text)
        if not match:
            return []
        normalized = {"min": int(match.group("low")), "max": int(match.group("high")), "unit": "℃"}
        return [
            self._make_fact(
                slot_code="environment.temperature_range_c",
                raw_value=match.group(0),
                value=normalized,
                normalized_value=normalized,
                document=document,
                scope_level="room",
                confidence=0.9,
            )
        ]

    def _extract_humidity_range(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        pattern = re.compile(r"相对湿度(?P<low>\d+)%[～\-~](?P<high>\d+)%")
        match = pattern.search(full_text)
        if not match:
            return []
        normalized = {"min": int(match.group("low")), "max": int(match.group("high")), "unit": "%"}
        return [
            self._make_fact(
                slot_code="environment.humidity_range_pct",
                raw_value=match.group(0),
                value=normalized,
                normalized_value=normalized,
                document=document,
                scope_level="room",
                confidence=0.9,
            )
        ]

    def _extract_rack_spec(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        pattern = re.compile(
            r"机柜外形尺寸(?:为)?(?P<w>\d+)mm[×xX\*](?P<d>\d+)mm[×xX\*](?P<h>\d+)mm"
        )
        match = pattern.search(full_text)
        if not match:
            return []
        normalized = {
            "width_mm": int(match.group("w")),
            "depth_mm": int(match.group("d")),
            "height_mm": int(match.group("h")),
        }
        return [
            self._make_fact(
                slot_code="rack.spec_mm",
                raw_value=match.group(0),
                value=normalized,
                normalized_value=normalized,
                document=document,
                scope_level="rack",
                confidence=0.87,
            )
        ]

    def _extract_tier_level(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        pattern = re.compile(r"(Tier3|T3|钻石五星)")
        match = pattern.search(full_text)
        if not match:
            return []
        return [
            self._make_fact(
                slot_code="site.tier_level",
                raw_value=match.group(0),
                value=match.group(0),
                normalized_value=match.group(0),
                document=document,
                scope_level="data_center",
                confidence=0.86,
            )
        ]

    def _extract_fire_system(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        pattern = re.compile(r"(七氟丙烷气体灭火系统|气体灭火系统)")
        match = pattern.search(full_text)
        if not match:
            return []
        return [
            self._make_fact(
                slot_code="fire.extinguishing_system",
                raw_value=match.group(0),
                value=match.group(0),
                normalized_value=match.group(0),
                document=document,
                scope_level="room",
                confidence=0.84,
            )
        ]

    def _extract_cooling_mode(self, document: DocumentIR, full_text: str) -> list[CanonicalFact]:
        patterns = [
            r"(水冷制冷方式)",
            r"(背板空调制冷)",
            r"(AHU新技术绿色节能环保制冷系统)",
            r"(空调下送风方式)",
            r"(列间空调)",
        ]
        for pattern in patterns:
            match = re.search(pattern, full_text)
            if match:
                return [
                    self._make_fact(
                        slot_code="cooling.mode",
                        raw_value=match.group(0),
                        value=match.group(0),
                        normalized_value=match.group(0),
                        document=document,
                        scope_level="room",
                        confidence=0.8,
                    )
                ]
        return []
