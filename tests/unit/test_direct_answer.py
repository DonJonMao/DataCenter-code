from datacenter_rag.filling_engine.direct_answer import answer_is_compatible, canonicalize_answer_for_question


def test_address_question_requires_location_like_answer():
    assert not answer_is_compatible("机房地址", "满足", "本项满足要求")
    assert answer_is_compatible("机房地址", "陕西省西咸新区沣西新城康定路", "位于陕西省西咸新区沣西新城康定路")


def test_northbound_interface_question_rejects_unrelated_sentence():
    assert not answer_is_compatible(
        "是否开放北向接口，将包括但不限于机房内温湿度等数据实时传输",
        "开启群控，告警不关机。",
        "开启群控，告警不关机。",
    )
    assert answer_is_compatible(
        "是否开放北向接口，将包括但不限于机房内温湿度等数据实时传输",
        "开放北向接口并支持实时传输",
        "已开放北向接口并支持实时传输",
    )


def test_network_monitor_question_rejects_port_type_sentence():
    assert not answer_is_compatible(
        "网络监控（流量监控、丢包和时延拨测监控）",
        "满足不同类型和速率的端口进行对接。",
        "提供的业务端口类型：1G电口、10G光口、100G光口。",
    )
    assert answer_is_compatible(
        "网络监控（流量监控、丢包和时延拨测监控）",
        "满足",
        "丢包率0%，时延小于30ms，满足。",
    )


def test_requirement_question_canonicalizes_positive_statement():
    assert (
        canonicalize_answer_for_question(
            "机房模块应维持正压。主机房与其它房间、走廊的压差不应小于 5Pa，与室外静压差不应小于 10Pa",
            "主机房与其他房间、走廊压差≥5Pa，与室外静压差≥10Pa",
        )
        == "满足要求"
    )


def test_canonicalization_does_not_turn_evidence_gap_into_negative_answer():
    assert (
        canonicalize_answer_for_question(
            "机房是否有完善的动环监控系统？",
            "证据未覆盖动环系统整体完善性描述，无法验证。",
        )
        == "证据未覆盖动环系统整体完善性描述，无法验证。"
    )


def test_structured_value_question_does_not_compress_into_binary_answer():
    assert canonicalize_answer_for_question("机房机柜数量", "是 / 目前剩余1928") == "目前剩余1928"
    assert canonicalize_answer_for_question("UPS品牌型号", "满足要求") == "满足要求"


def test_structured_value_question_rejects_short_binary_answer():
    assert not answer_is_compatible("机房名称", "是", "机房平面图（提供机房平面图） 是")
    assert not answer_is_compatible("PDU配置", "是", "PDU配置满足要求")


def test_structured_value_question_requires_subject_binding_for_model_like_fields():
    assert not answer_is_compatible(
        "UPS品牌型号",
        "有靠外墙，无窗户",
        "IT机房是否有靠建筑外墙，是否无窗户",
    )
    assert answer_is_compatible(
        "UPS品牌型号",
        "维谛 EPM 500k",
        "UPS品牌型号：维谛 EPM 500k",
    )


def test_numeric_value_question_requires_numeric_signal():
    assert not answer_is_compatible("变压器容量", "是", "变压器容量满足要求")
    assert answer_is_compatible("变压器容量", "2500KVA*20", "变压器容量 2500KVA*20")
