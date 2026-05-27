from __future__ import annotations

from datacenter_rag.form_understanding.models import FormField, FormTemplate
from datacenter_rag.ontology.models import GlossaryTerm, SlotPolicy
from datacenter_rag.utils.text import similarity


class SlotMapper:
    def __init__(self, slot_policies: list[SlotPolicy], glossary_terms: list[GlossaryTerm]) -> None:
        self.slot_policies = slot_policies
        self.glossary_terms = glossary_terms

    def map_template(self, template: FormTemplate) -> FormTemplate:
        mapped_fields = [self.map_field(field) for field in template.fields]
        return template.model_copy(update={"fields": mapped_fields})

    def map_field(self, field: FormField) -> FormField:
        best_slot = None
        best_score = 0.0
        context_text = " ".join([field.display_name, *field.row_context])
        for slot_policy in self.slot_policies:
            alias_scores = [similarity(context_text, slot_policy.display_name)]
            alias_scores.extend(similarity(context_text, alias) for alias in slot_policy.aliases)
            score = max(alias_scores)
            glossary_boost = 0.0
            for term in self.glossary_terms:
                if slot_policy.slot_code not in term.related_slot_codes:
                    continue
                glossary_boost = max(glossary_boost, similarity(context_text, term.term))
                glossary_boost = max(glossary_boost, similarity(context_text, term.normalized_term))
            score += glossary_boost * 0.15
            if score > best_score:
                best_slot = slot_policy
                best_score = score
        if best_slot is None:
            return field
        return field.model_copy(
            update={
                "slot_code": best_slot.slot_code,
                "mapping_confidence": min(best_score, 1.0),
                "risk_level": best_slot.risk_level,
            }
        )
