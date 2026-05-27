from datacenter_rag.bootstrap import build_runtime_knowledge_base


def test_database_seed_and_fact_persistence(container, sample_docx):
    stats_before = container.repository.stats()
    assert stats_before["entities"] >= 1
    assert stats_before["slot_policies"] >= 1
    assert stats_before["glossary_terms"] >= 1

    build_runtime_knowledge_base(container, [sample_docx])
    stats_after = container.repository.stats()
    assert stats_after["source_documents"] >= 1
    assert stats_after["canonical_facts"] >= 1
