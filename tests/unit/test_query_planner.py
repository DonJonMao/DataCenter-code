from datacenter_rag.filling_engine.engine import FillingEngine
from datacenter_rag.filling_engine.query_planner import QueryPlanner, normalize_phrase_query
from datacenter_rag.form_understanding.models import FormField
from datacenter_rag.llm.providers import LLMResponse


class _StaticLLM:
    def __init__(self, text: str) -> None:
        self.text = text

    def generate(self, messages):
        return LLMResponse(text=self.text)


class _CaptureKnowledgeBase:
    def __init__(self) -> None:
        self.last_query = None
        self.last_queries = None
        self.last_settings = None
        self.last_per_query_block_k = None
        self.last_neighbor_window = None
        self.last_neighbor_limit = None
        self.last_final_rerank_query = None
        self.last_final_top_k = None
        self.last_single_rerank_query = None
        self.last_single_rerank_top_k = None

    def retrieve_blocks(self, query, retrieval_settings):
        self.last_query = query
        self.last_settings = retrieval_settings
        return []

    def retrieve_blocks_multi(
        self,
        queries,
        retrieval_settings,
        *,
        per_query_block_k=None,
        neighbor_window=1,
        neighbor_limit=None,
        final_rerank_query=None,
        final_top_k=None,
    ):
        self.last_queries = list(queries)
        self.last_settings = retrieval_settings
        self.last_per_query_block_k = per_query_block_k
        self.last_neighbor_window = neighbor_window
        self.last_neighbor_limit = neighbor_limit
        self.last_final_rerank_query = final_rerank_query
        self.last_final_top_k = final_top_k
        return []

    def rerank_blocks(self, query, block_hits, *, top_k=None):
        self.last_single_rerank_query = query
        self.last_single_rerank_top_k = top_k
        return list(block_hits[: top_k or len(block_hits)])


def _field(display_name: str = "是否具备双路供电") -> FormField:
    return FormField(
        field_id="field-1",
        sheet_name="机房Checklist信息",
        cell_coordinate="C2",
        display_name=display_name,
        row_index=2,
        row_context=["供电系统", "电力保障能力"],
    )


def test_query_planner_returns_normalized_variants_with_fallback_padding():
    planner = QueryPlanner(
        _StaticLLM(
            """```json
            {"query_variants":["是否具备 双路供电","两路市电引入","供电系统冗余","双路供电"]}
            ```"""
        )
    )

    plan = planner.build(
        _field(),
        fallback_variants=[
            "供电系统 两路市电 双路供电",
            "变电站 10kV 两路进线",
        ],
    )

    assert plan is not None
    assert plan.query_variants == [
        "具备 双路供电",
        "两路市电引入",
        "供电系统冗余",
        "双路供电",
        "供电系统 两路市电 双路供电",
    ]


def test_engine_falls_back_to_rule_variants_when_planner_response_is_invalid(container):
    field = _field("是否开放北向接口，将包括但不限于机房内温湿度等数据实时传输")
    engine = FillingEngine(None, container.validator, container.settings, llm_client=_StaticLLM("not-json"))

    assert engine._build_query_variants(field) == engine._build_rule_query_variants(field)


def test_engine_uses_planner_variants_for_multi_query_retrieval(container):
    knowledge_base = _CaptureKnowledgeBase()
    engine = FillingEngine(
        knowledge_base,
        container.validator,
        container.settings,
        llm_client=_StaticLLM(
            '{"query_variants":["双路供电","两路市电","供电系统冗余","双电源引入"]}'
        ),
    )

    engine._retrieve_blocks_v2(_field())

    assert knowledge_base.last_queries == [
        "双路供电",
        "两路市电",
        "供电系统冗余",
        "双电源引入",
        "具备双路供电 机房Checklist信息 供电系统 电力保障能力 双路供电 两路市电 两路进线 10kV 变电站",
    ]
    assert knowledge_base.last_query is None
    assert knowledge_base.last_neighbor_window == 1
    assert knowledge_base.last_per_query_block_k is not None
    assert knowledge_base.last_final_rerank_query == "是否具备双路供电"
    assert knowledge_base.last_final_top_k == 3


def test_engine_prefixes_query_variants_with_form_scope_hints(container):
    knowledge_base = _CaptureKnowledgeBase()
    engine = FillingEngine(
        knowledge_base,
        container.validator,
        container.settings,
        llm_client=_StaticLLM(
            '{"query_variants":["机房 面积","机房面积 ㎡","机房面积 410","机房 410 面积"]}'
        ),
    )
    field = _field("机房面积")
    field.metadata = {"query_scope_hints": ["西咸4号楼", "4#"]}

    engine._retrieve_blocks_v2(field)

    assert knowledge_base.last_queries[:5] == [
        "西咸4号楼 机房 面积",
        "4# 机房 面积",
        "机房 面积",
        "西咸4号楼 机房面积 ㎡",
        "4# 机房面积 ㎡",
    ]


def test_query_planner_filters_unsupported_latin_acronym():
    planner = QueryPlanner(
        _StaticLLM(
            '{"query_variants":["末端空调高温保护停机机制启用情况","AHU高温保护停机功能配置状态","空调送风/回风温度保护停机机制","机房空调系统送回风高温保护设置"]}'
        )
    )

    plan = planner.build(
        FormField(
            field_id="demo",
            sheet_name="机房Checklist信息",
            cell_coordinate="C2",
            display_name="末端空调是否启用送/回风高温保护停机机制",
            row_index=2,
            row_context=["空调系统", "机房环境"],
        ),
        fallback_variants=["末端空调 送风 回风 高温保护 停机机制"],
    )

    assert plan is not None
    assert "AHU高温保护停机功能配置状态" not in plan.query_variants


def test_normalize_phrase_query_removes_question_style_tokens():
    assert normalize_phrase_query("末端空调是否启用送/回风高温保护停机机制") == "末端空调 启用送/回风高温保护停机机制"
