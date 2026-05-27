from datacenter_rag.document_ir.models import BlockLocation, BlockType, DocumentBlock, DocumentIR, ParseTrace


def test_fact_builder_extracts_core_facts(container, sample_docx):
    document = container.parser_factory.parse(sample_docx)
    bundle = container.fact_builder.build(document)
    slot_codes = {fact.slot_code for fact in bundle.facts}
    assert "location.address" in slot_codes
    assert "power.generator_count" in slot_codes
    assert "environment.temperature_range_c" in slot_codes


def test_fact_builder_evidence_carries_row_locator_and_block_metadata(container):
    document = DocumentIR(
        document_id="doc-test",
        file_name="西咸数据中心2号楼维护能力知识库.xlsx",
        doc_type="excel",
        source_path="/tmp/fake.xlsx",
        sheet_names=["能力表"],
        blocks=[
            DocumentBlock(
                block_id="blk-1",
                block_type=BlockType.TABLE_ROW,
                text="A2=市电引入 | B2=2路10kV市电引入",
                section_path=["能力表"],
                location=BlockLocation(sheet_name="能力表", row_index=2),
                metadata={"proof_refs": [{"proof_id": "proof-1", "kind": "image"}]},
            )
        ],
        parse_trace=ParseTrace(parser_name="test"),
    )

    bundle = container.fact_builder.build(document)
    utility_fact = next(fact for fact in bundle.facts if fact.slot_code == "power.utility_input_count")
    evidence = next(item for item in bundle.evidences if item.evidence_id in utility_fact.evidence_ids)

    assert evidence.locator.sheet == "能力表"
    assert evidence.locator.row == 2
    assert evidence.metadata["proof_refs"][0]["proof_id"] == "proof-1"
