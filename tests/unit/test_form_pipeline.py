from datacenter_rag.bootstrap import build_runtime_knowledge_base
from datacenter_rag.filling_engine.engine import FillingEngine
from datacenter_rag.filling_engine.models import PatchStatus
from datacenter_rag.form_understanding.parser import FormInspector


def test_form_mapping_and_fill(container, sample_docx, sample_form):
    runtime_kb = build_runtime_knowledge_base(container, [sample_docx])
    inspector = FormInspector()
    template = inspector.inspect(sample_form)
    mapped = container.slot_mapper.map_template(template)
    assert any(field.slot_code == "location.address" for field in mapped.fields)

    engine = FillingEngine(runtime_kb, container.validator, container.settings)
    fill_run = engine.fill_template(mapped)
    address_patches = [patch for patch in fill_run.patches if patch.slot_code == "location.address"]
    assert address_patches
    assert any(patch.value for patch in address_patches)
    assert any(patch.source_evidence for patch in address_patches)
    assert any(
        (patch.source_evidence[0].get("metadata") or {}).get("section_id")
        for patch in address_patches
        if patch.source_evidence
    )


def test_low_mapping_confidence_blocks_auto_fill(container, sample_docx, sample_form):
    runtime_kb = build_runtime_knowledge_base(container, [sample_docx])
    inspector = FormInspector()
    template = inspector.inspect(sample_form)
    mapped = container.slot_mapper.map_template(template)
    target_field = next(field for field in mapped.fields if field.slot_code == "location.address")
    lowered_fields = [
        field.model_copy(update={"mapping_confidence": 0.0}) if field.field_id == target_field.field_id else field
        for field in mapped.fields
    ]
    template = mapped.model_copy(update={"fields": lowered_fields})

    engine = FillingEngine(runtime_kb, container.validator, container.settings)
    fill_run = engine.fill_template(template)

    patch = next(item for item in fill_run.patches if item.field_id == target_field.field_id)
    assert patch.value
    assert patch.source_evidence
    assert patch.status == PatchStatus.REVIEW_REQUIRED
    assert patch.review_reason == "Field-to-slot mapping confidence is below auto-fill threshold."
