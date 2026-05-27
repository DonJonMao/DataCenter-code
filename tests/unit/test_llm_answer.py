from datacenter_rag.filling_engine.engine import FillingEngine
from datacenter_rag.filling_engine.direct_answer import DirectAnswerCandidate
from datacenter_rag.filling_engine.llm_answer import LLMAnswerBuilder


class _DummyLLM:
    def generate(self, messages):
        raise AssertionError("generate should not be called in normalization tests")


def test_llm_normalize_answer_rejects_short_binary_for_structured_value():
    builder = LLMAnswerBuilder(_DummyLLM())

    assert builder._normalize_answer("机房名称", "是") is None
    assert builder._normalize_answer("PDU配置", "满足要求") is None


def test_llm_normalize_answer_keeps_structured_value_detail():
    builder = LLMAnswerBuilder(_DummyLLM())

    assert builder._normalize_answer("机房机柜数量", "是 / 目前剩余1928") == "目前剩余1928"
    assert (
        builder._normalize_answer("机房地址", "陕西省咸阳市秦都区康定路与秦皇大道十字西南角中国移动数据中心")
        == "陕西省咸阳市秦都区康定路与秦皇大道十字西南角中国移动数据中心"
    )


def test_structured_value_answer_only_flags_short_binary_as_needing_refinement(container):
    engine = FillingEngine(None, container.validator, container.settings)

    assert engine._answer_needs_refinement("机房名称", "是")
    assert not engine._answer_needs_refinement("机房名称", "中国移动（陕西西咸）数据中心4号楼-301机房")


def test_engine_skips_mas_for_high_confidence_structured_value(container):
    engine = FillingEngine(None, container.validator, container.settings)
    engine.mas_answer_builder = object()
    direct_candidate = DirectAnswerCandidate(
        value="中国移动（陕西西咸）数据中心4号楼-301机房",
        confidence=container.settings.validation.auto_fill_min_confidence,
        primary_hit=None,
        strategy="table_row_direct",
    )

    assert not engine._should_try_mas_v2(
        type("Field", (), {"display_name": "机房名称"})(),
        direct_candidate,
    )


def test_engine_keeps_mas_for_missing_or_binary_candidate(container):
    engine = FillingEngine(None, container.validator, container.settings)
    engine.mas_answer_builder = object()

    assert engine._should_try_mas_v2(type("Field", (), {"display_name": "机房名称"})(), None)
    assert engine._should_try_mas_v2(
        type("Field", (), {"display_name": "是否开放北向接口，将包括但不限于机房内温湿度等数据实时传输"})(),
        DirectAnswerCandidate(
            value="已开放北向接口并支持机房内温湿度等数据实时传输",
            confidence=0.62,
            primary_hit=None,
            strategy="table_row_direct",
        ),
    )


def test_engine_skips_mas_for_simple_fact_field_with_direct_candidate(container):
    engine = FillingEngine(None, container.validator, container.settings)
    engine.mas_answer_builder = object()

    assert not engine._should_try_mas_v2(
        type("Field", (), {"display_name": "机房是否完成竣工验收"})(),
        DirectAnswerCandidate(
            value="是",
            confidence=0.58,
            primary_hit=None,
            strategy="table_row_direct",
        ),
    )
