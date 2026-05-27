# 术语表与缩写表种子

## 1. 文档目的

本文件用于把当前知识资料和工勘模板里已经出现的专业术语、缩写和内部表达先整理成第一版术语表，服务于三件事：

1. 查询归一化
2. 表头映射
3. Prompt 注入与证据解释

这份文档是“从语料里挖出来的术语种子”，不是完整的中国移动数据中心术语大全。

## 2. 状态定义

- `high-confidence`: 术语在当前语料里出现频繁，且含义基本稳定。
- `needs-human-confirmation`: 术语出现了，但定义需要结合移动内部口径再确认。
- `ambiguous`: 当前只能知道它是重要术语，不适合直接用作自动解释。

## 3. 术语主数据建议字段

| 字段 | 含义 |
| --- | --- |
| `term` | 原始术语 |
| `normalized_term` | 标准化术语 |
| `term_type` | `abbr / alias / device / topology / concept / process` |
| `definition` | 建议定义 |
| `aliases` | 同义词、常见中文化表达 |
| `related_slot_codes` | 与哪些 `slot` 相关 |
| `source_evidence` | 来源文件与短语证据 |
| `status` | 当前确认状态 |

## 4. 缩写与英文术语

| term | normalized_term | term_type | definition | related_slot_codes | source_evidence | status |
| --- | --- | --- | --- | --- | --- | --- |
| `IDC` | 互联网数据中心 | `abbr` | 数据中心业务/机房能力场景中的通用缩写 | `location.data_center_name`、`site.tier_level` | 多份介绍文档均出现“IDC机房” | `high-confidence` |
| `PDU` | Power Distribution Unit / 机柜配电单元 | `device` | 机柜内为设备供电的配电单元，通常按路数、插孔类型、插孔数描述 | `rack.pdu_spec`、`rack.dual_feed` | `CDN机房工勘调研.xlsx`、`城东数据中心维护能力知识库.xlsx` | `high-confidence` |
| `UPS` | 不间断电源 | `device` | 机房关键负载的后备供电设备，常与双总线、2N、2+2 等拓扑一起出现 | `power.ups_topology`、`power.ups_runtime` | 咸阳介绍文档、城东维护能力库 | `high-confidence` |
| `HVDC` | 高压直流 | `device` | 数据中心供电体系中的高压直流供电方式 | `rack.power_input_type`、`power.ups_runtime` | `城东数据中心维护能力知识库.xlsx` | `needs-human-confirmation` |
| `ODF` | 光纤配线架 | `device` | 光纤配线与跳接设备，工勘中经常关心是否经过 ODF、ODF 接口类型等 | `network.odf_type` | `CDN机房工勘调研.xlsx`、`城东数据中心维护能力知识库.xlsx` | `high-confidence` |
| `DDF` | 数字配线架 | `device` | 传统数字电路配线设备，若后续语料出现需要与 ODF 区分处理 | `network.odf_type` | 当前样例中属于候选术语，尚缺稳定证据 | `needs-human-confirmation` |
| `AHU` | 间接蒸发冷却系统/AHU 机组 | `device` | 西咸 6# 楼文中提到的绿色节能制冷系统缩写 | `cooling.mode` | `中国移动（陕西西咸）数据中心机房情况说明介绍.docx` 中“AHU新技术绿色节能环保制冷系统” | `high-confidence` |
| `ATS` | 自动转换开关 | `device` | 电源切换设备，常出现在供电可靠性检查项 | `power.ups_topology` | `城东数据中心维护能力知识库.xlsx` | `needs-human-confirmation` |
| `BA` | 楼宇自控/Building Automation | `concept` | 制冷与动环自控中的楼宇自动化控制系统 | `cooling.mode` | `城东数据中心维护能力知识库.xlsx` 中“制冷单元是否接入BA自动控制” | `needs-human-confirmation` |
| `DDC` | 直接数字控制器 | `device` | 楼宇自控或冷站控制中的控制器 | `cooling.mode` | `城东数据中心维护能力知识库.xlsx` | `needs-human-confirmation` |
| `PLC` | 可编程逻辑控制器 | `device` | 工业控制器，常与 DDC 一起出现于冷站和配电控制 | `cooling.mode` | `城东数据中心维护能力知识库.xlsx` | `high-confidence` |
| `CCTV` | 视频监控系统 | `abbr` | 机房安防监控系统 | `ops.maintenance_contact`、`fire.extinguishing_system` | 城东维护能力库中安全要求项 | `high-confidence` |
| `SFP` | 小型可插拔光模块 | `device` | 网络对接中涉及的光模块类型 | `network.peer_device_model`、`network.odf_type` | 当前为候选术语，后续可从服务知识库补强 | `needs-human-confirmation` |

## 5. 中文专业术语

| term | normalized_term | term_type | definition | related_slot_codes | source_evidence | status |
| --- | --- | --- | --- | --- | --- | --- |
| `柴发` | 柴油发电机 | `alias` | 数据中心后备应急电源的常用简称 | `power.generator_count`、`power.generator_unit_kw` | 西安、西咸、灞桥、咸阳资料均出现 | `high-confidence` |
| `双路供电` | A/B 双路供电 | `topology` | 机柜或 IT 负载由两路独立电源供电 | `rack.dual_feed`、`rack.power_input_type` | 西咸、城东介绍文档 | `high-confidence` |
| `双总线` | 双总线供电拓扑 | `topology` | 供电系统双母线/双总线运行方式 | `power.ups_topology` | 咸阳介绍文档中“2+2 双总线方式” | `high-confidence` |
| `2N` | 2N 供电架构 | `topology` | 两套完全独立的供电链路，强调高可用性 | `power.ups_topology` | 西咸、灞桥介绍文档 | `high-confidence` |
| `2+2` | 2+2 UPS 方式 | `topology` | 一种双总线或分组 UPS 运行方式，需要结合现场口径解释 | `power.ups_topology` | 咸阳介绍文档 | `needs-human-confirmation` |
| `N+1` | N+1 冗余 | `topology` | 一类设备冗余设计方式，机房空调和冷源常见 | `cooling.mode` | 西咸、城东介绍文档 | `high-confidence` |
| `列头柜` | 列头配电柜 | `device` | 机柜列级配电设备，常与取电方式、支路监控绑定 | `rack.dual_feed`、`rack.pdu_spec` | `城东数据中心维护能力知识库.xlsx` | `high-confidence` |
| `分线箱` | 上端分线箱 | `device` | 西咸、城东文中用于替代列头柜取电的分配设备 | `rack.dual_feed` | 西咸、灞桥介绍文档 | `high-confidence` |
| `小母线` | 机柜上方母线槽 | `device` | 灞桥城东文中用于机柜取电的小母线系统 | `rack.dual_feed`、`rack.power_input_type` | `中国移动（西安灞桥）数据中心机房情况说明介绍.docx` | `high-confidence` |
| `精密空调` | 机房专用精密空调 | `device` | 数据中心末端空调设备 | `cooling.mode` | 维护能力库中大量出现 | `high-confidence` |
| `列间空调` | 列间空调 | `device` | 机柜列间部署的末端制冷设备 | `cooling.mode` | 西咸、灞桥介绍文档 | `high-confidence` |
| `背板空调` | 热管背板/背板制冷 | `device` | 贴近机柜热源的制冷方式 | `cooling.mode` | 西咸介绍文档、咸阳介绍文档 | `high-confidence` |
| `冷水机组` | 冷水机组 | `device` | 冷站核心制冷设备 | `cooling.equipment_brand`、`cooling.equipment_count` | 城东维护能力库 | `high-confidence` |
| `冷冻站` | 冷站 | `concept` | 集中制冷区域或系统 | `cooling.mode` | 城东介绍文档、维护能力库 | `high-confidence` |
| `动环` | 动力环境监控系统 | `concept` | 监测供电、空调、温湿度、告警等环境指标的系统 | `environment.temperature_range_c`、`power.ups_topology` | 多份介绍文档出现“动力环境监控系统” | `high-confidence` |
| `防静电地板` | 防静电活动地板 | `device` | 机房地板系统，涉及架空高度与静电要求 | `environment.floor_height_mm` | 各机房介绍文档 | `high-confidence` |
| `尾纤槽` | 光纤槽道 | `device` | 机房内用于承载尾纤走线的专用槽道 | `network.odf_type` | `CDN机房工勘调研.xlsx`、城东维护能力库 | `high-confidence` |
| `卸货平台` | 设备卸货平台 | `process` | 设备进场物流能力相关设施 | `logistics.has_loading_dock` | `城东数据中心维护能力知识库.xlsx` | `high-confidence` |
| `货梯` | 货运电梯 | `device` | 设备运输能力相关设施 | `logistics.has_freight_elevator` | 城东维护能力库 | `high-confidence` |
| `U电` | UPS 侧供电/不间断电源供电 | `alias` | 当前语料中多次出现，但具体内部口径建议人工确认 | `power.ups_topology`、`cooling.mode` | `城东数据中心维护能力知识库.xlsx` 中多处出现“U电供电” | `ambiguous` |

## 6. 当前建议优先人工确认的术语

1. `U电` 的正式定义和可替换标准术语。
2. `2+2`、`双总线`、`2N` 在你们内部评估表口径下是否严格区分。
3. `HVDC` 在当前工勘场景里是否作为独立字段管理，还是只作为 `rack.power_input_type` 的枚举值。
4. `DDF` 是否仍在当前目标数据中心范围内有实质使用，如果没有，可以先不纳入 MVP。

## 7. 当前语料里还没整理全，但建议补齐的内部术语

以下内容可以后续由你或现场专家补一版“组织内部口径表”，再并入正式术语库：

- 动力包
- 综资 / 资管系统中的专有简称
- 不同专业组对同一设备的别称
- 各数据中心内部楼宇/房间简称体系

## 8. 使用建议

- 检索前先做术语归一，把 `柴发 -> 柴油发电机`、`城东 -> 中国移动（西安）灞桥城东数据中心` 这类映射前置。
- 表头映射时优先匹配 `normalized_term`，不要直接拿原始表头做 embedding。
- Prompt 注入只注入与当前表头或当前候选证据相关的术语，避免把整份术语表塞给模型。
