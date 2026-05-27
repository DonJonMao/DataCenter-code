# 字段本体与 Slot 策略种子

## 1. 文档目的

本文件用于把当前工勘单模板里的待填字段，收敛成稳定的 `slot_code`、作用域、继承规则和自动填写策略。

核心原则是:

- 表头原词不是系统主字段，`slot_code` 才是。
- 同一语义的不同表头，都要映射到同一个 `slot_code`。
- 每个 `slot` 都要先定义“它属于哪一层实体”，再讨论能不能自动填。

## 2. Slot 主数据建议字段

| 字段 | 含义 |
| --- | --- |
| `slot_code` | 稳定编码，如 `location.address` |
| `display_name` | 标准显示名称 |
| `aliases` | 常见表头、变体表述、同义词 |
| `value_type` | `text / enum / number / bool / range / json` |
| `default_scope_level` | 默认作用域，如 `data_center / building / floor / room / rack` |
| `allow_inheritance` | 是否允许从父层继承 |
| `ambiguity_policy` | 作用域不明确时如何处理 |
| `conflict_policy` | 多来源冲突时如何处理 |
| `normalizer` | 单位、格式标准化方法 |
| `validator` | 数值、逻辑、格式校验器 |
| `status` | 当前是否已可进入 MVP |

## 3. Slot 策略总则

- 位置标识类字段必须 `exact_only`，不能靠祖先回溯自动猜。
- 站点公共属性类字段可以允许祖先继承，但要保留证据链。
- 数值类字段必须经过单位标准化再进入事实层。
- 联系人、电话、IP 段等强时效字段，即便语料里偶尔出现，也默认高风险。
- 对 `service` 级字段采用“逻辑作用域”，它不属于物理实体树，后续应单独维护 `service/project` 维表。
- 同一 `slot` 如果出现多个冲突值，默认进入 `review_required`，不做“择优猜测”。

## 4. 核心 Slot 清单

### 4.1 位置与实体标识

| slot_code | display_name | 常见表头/别名 | value_type | default_scope_level | allow_inheritance | 自动填写策略 | 主要来源 | status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `location.city` | 城市 | 城市、地市、所属城市 | `text` | `city` | 否 | `exact_only` | 多模板通用；数据中心介绍文档地址 | `mvp-ready` |
| `location.data_center_name` | 数据中心名称 | 机房名称、数据中心名称、站点名称 | `text` | `data_center` | 否 | `exact_only` | `CDN机房工勘调研.xlsx`、各机房介绍文档 | `mvp-ready` |
| `location.address` | 数据中心地址 | 机房地址、机房位置、详细地址 | `text` | `data_center` | 是，向下继承到楼宇/房间 | `exact_or_inherited` | `CDN机房工勘调研.xlsx`、各机房介绍文档 | `mvp-ready` |
| `location.building_code` | 楼宇编号 | 机楼编号、楼栋、楼宇、生产楼编号 | `text` | `building` | 否 | `exact_only` | 各机房介绍文档 | `mvp-ready` |
| `location.floor_no` | 楼层 | 机房楼层、楼层、所在楼层 | `text` | `floor` | 否 | `exact_only` | 各机房介绍文档 | `mvp-ready` |
| `location.room_name` | 房间名称 | 机房房间、机房名称、房间编号、房间名称 | `text` | `room` | 否 | `exact_only` | 城东/咸阳介绍文档 | `mvp-ready` |
| `location.rack_id` | 机柜编号 | 机柜编号、可分配机柜编号、可用机柜、机柜位置 | `text` | `rack` | 否 | `manual_or_exact_fact_only` | `CDN机房工勘调研.xlsx` | `needs-more-source` |

### 4.2 机柜与空间

| slot_code | display_name | 常见表头/别名 | value_type | default_scope_level | allow_inheritance | 自动填写策略 | 主要来源 | status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `rack.spec_mm` | 机柜规格 | 机柜规格、机柜尺寸、机柜宽高深 | `json` | `rack` | 可从 `room/data_center` 模板继承 | `exact_or_template_review` | 西安、西咸、咸阳、城东介绍文档 | `mvp-ready` |
| `rack.u_capacity` | 机柜总 U 数 | 机柜U数、机柜可上架最大U数 | `number` | `rack` | 可从房间模板继承 | `exact_or_template_review` | `城东数据中心维护能力知识库.xlsx` | `mvp-ready` |
| `rack.available_u` | 机柜可用 U 数 | 柜内可用空间、可用U位 | `text` | `rack` | 否 | `manual_or_exact_fact_only` | `CDN机房工勘调研.xlsx` | `needs-more-source` |
| `rack.dual_feed` | 机柜双路供电 | 双路供电、A+B 路供电、是否双路供电 | `bool` | `rack` | 可从房间或楼宇供电模板继承 | `exact_or_inherited` | 西咸、城东介绍文档 | `mvp-ready` |
| `rack.power_input_type` | 机柜输入电源类型 | 交流/直流、高压直流、两路交流供电 | `enum` | `rack` | 可从房间模板继承 | `exact_or_inherited` | `城东数据中心维护能力知识库.xlsx` | `mvp-ready` |
| `rack.pdu_spec` | PDU 规格 | 机柜PDU规格、PDU插孔类型数量、PDU类型 | `json` | `rack` | 否 | `manual_or_exact_fact_only` | `CDN机房工勘调研.xlsx`、`城东数据中心维护能力知识库.xlsx` | `mvp-ready` |
| `rack.power_capacity_kw` | 单柜功率 | 单柜设计平均功率、机柜功率、稳定运行功率 | `number` | `rack` | 可从房间模板继承，但需显式单位转换 | `exact_or_template_review` | `CDN机房工勘调研.xlsx`、`城东数据中心维护能力知识库.xlsx` | `mvp-ready` |

### 4.3 供电

| slot_code | display_name | 常见表头/别名 | value_type | default_scope_level | allow_inheritance | 自动填写策略 | 主要来源 | status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `power.utility_input_count` | 市电引入路数 | 市电路数、外市电路数、市电引入 | `number` | `building` | 可向楼层/房间继承 | `exact_or_inherited` | 西安、咸阳、灞桥介绍文档 | `mvp-ready` |
| `power.transformer_capacity_kva` | 变压器容量 | 变压器容量、变压器规格 | `json` | `building` | 可向下继承 | `exact_or_inherited` | 西安、咸阳介绍文档 | `mvp-ready` |
| `power.generator_count` | 柴油发电机数量 | 柴发数量、油机数量、发电机数量 | `number` | `building` | 可向下继承 | `exact_or_inherited` | 西安、西咸、灞桥、咸阳资料 | `mvp-ready` |
| `power.generator_unit_kw` | 单台柴发功率 | 单台柴发功率、发电机额定功率 | `number` | `building` | 可向下继承 | `exact_or_inherited` | 西安、灞桥、咸阳资料 | `mvp-ready` |
| `power.ups_topology` | UPS 拓扑 | UPS方式、UPS架构、双总线、2+2、2N | `text` | `building` | 可向下继承 | `exact_or_inherited` | 咸阳介绍文档、城东维护能力库 | `mvp-ready` |
| `power.ups_runtime` | UPS/HVDC 后备时长 | UPS后备时间、后备时长 | `number` | `building` | 否 | `manual_or_exact_fact_only` | 城东维护能力库 | `needs-more-source` |

### 4.4 制冷与环境

| slot_code | display_name | 常见表头/别名 | value_type | default_scope_level | allow_inheritance | 自动填写策略 | 主要来源 | status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `cooling.mode` | 制冷方式 | 制冷方式、空调方式、冷却方式 | `text` | `room` | 可从楼宇继承，但需保留具体来源 | `exact_or_inherited_review` | 西咸、城东、咸阳介绍文档 | `mvp-ready` |
| `cooling.equipment_brand` | 制冷设备品牌 | 冷水机组品牌、空调品牌 | `text` | `building` | 否 | `exact_fact_only` | 城东维护能力库 | `mvp-ready` |
| `cooling.equipment_count` | 制冷设备数量 | 冷水机组数量、机组数量 | `number` | `building` | 否 | `exact_fact_only` | 城东维护能力库 | `mvp-ready` |
| `environment.temperature_range_c` | 温度范围 | 机房温度、温度要求 | `range` | `room` | 可从数据中心模板继承 | `exact_or_inherited` | 各机房介绍文档 | `mvp-ready` |
| `environment.humidity_range_pct` | 湿度范围 | 相对湿度、湿度要求 | `range` | `room` | 可从数据中心模板继承 | `exact_or_inherited` | 各机房介绍文档 | `mvp-ready` |
| `environment.floor_height_mm` | 地板架空高度 | 地板距地高度、防静电地板架空高度 | `number` | `room` | 可从楼宇继承 | `exact_or_inherited` | 各机房介绍文档、城东维护能力库 | `mvp-ready` |

### 4.5 网络与对接

| slot_code | display_name | 常见表头/别名 | value_type | default_scope_level | allow_inheritance | 自动填写策略 | 主要来源 | status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `network.uplink_bandwidth` | 单上联带宽 | 上联带宽、机房带宽、单上联带宽 | `text` | `room` | 否 | `manual_or_exact_fact_only` | 各机房介绍文档目录中有带宽章节，但当前未做细抽取 | `needs-more-source` |
| `network.peer_device_model` | 对接设备型号 | 对接网络设备型号、客户侧网络设备型号 | `text` | `room` | 否 | `manual_or_exact_fact_only` | `CDN机房工勘调研.xlsx` | `mvp-ready` |
| `network.odf_type` | ODF 类型 | ODF类型、ODF参数、是否经过ODF | `text` | `room` | 否 | `manual_or_exact_fact_only` | `CDN机房工勘调研.xlsx`、`城东数据中心维护能力知识库.xlsx` | `mvp-ready` |
| `network.public_ipv4_segment` | 服务网段 IPv4 | 公网IPv4地址、服务网段IP | `text` | `service` | 否 | `manual_only` | `CDN机房工勘调研.xlsx` | `schema-only` |
| `network.gateway_ip` | 服务网段网关 | 网关IP、服务网段网关IP | `text` | `service` | 否 | `manual_only` | 多工勘模板常见 | `schema-only` |

### 4.6 运维与交付

| slot_code | display_name | 常见表头/别名 | value_type | default_scope_level | allow_inheritance | 自动填写策略 | 主要来源 | status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ops.delivery_contact` | 收货联系人及电话 | 机房收货联系人及电话、收货联系人 | `text` | `data_center` | 否 | `manual_only` | `CDN机房工勘调研.xlsx` | `schema-only` |
| `ops.maintenance_contact` | 运维联系人及电话 | 日常运维及报障联系人和电话、技术接口人、商务接口人 | `text` | `data_center` | 否 | `manual_only` | `CDN机房工勘调研.xlsx`、其他工勘模板 | `schema-only` |
| `ops.oncall_phone` | 值班电话 | 值班电话、7x24 电话 | `text` | `data_center` | 否 | `manual_only` | 其他工勘模板常见 | `schema-only` |
| `logistics.has_freight_elevator` | 是否有货梯 | 货梯、电梯、运输通道 | `bool` | `building` | 否 | `exact_fact_only` | `城东数据中心维护能力知识库.xlsx` | `mvp-ready` |
| `logistics.has_loading_dock` | 是否具备卸货平台 | 卸货平台、收货平台 | `bool` | `building` | 否 | `exact_fact_only` | `城东数据中心维护能力知识库.xlsx` | `mvp-ready` |
| `logistics.supports_receiving` | 是否支持代收货 | 代收、收货流程、代收货物 | `bool` | `data_center` | 否 | `exact_fact_only` | `城东数据中心维护能力知识库.xlsx` | `mvp-ready` |

### 4.7 资质与消防

| slot_code | display_name | 常见表头/别名 | value_type | default_scope_level | allow_inheritance | 自动填写策略 | 主要来源 | status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `site.tier_level` | 机房等级 | T3、Tier3、钻石五星、机房等级 | `text` | `data_center` | 否 | `exact_fact_only` | 西咸介绍文档 | `mvp-ready` |
| `fire.extinguishing_system` | 灭火系统类型 | 消防类型、气体灭火、七氟丙烷 | `text` | `room` | 可从楼宇继承，但需证据 | `exact_or_inherited_review` | 西安、城东介绍文档 | `mvp-ready` |
| `fire.vesda_enabled` | 是否具备 VESDA | VESDA、极早期烟感 | `bool` | `room` | 否 | `exact_fact_only` | 工勘模板与维护能力库可扩展抽取 | `needs-more-source` |

## 5. 当前语料能做什么，不能做什么

### 5.1 当前可以直接整理并进入 MVP 的

- 数据中心名称、地址、楼宇编号、楼层、部分房间名称
- 机柜规格、双路供电、单柜功率、PDU 规格
- 市电路数、变压器容量、柴发数量/功率、UPS 拓扑
- 制冷方式、温湿度范围、防静电地板高度
- ODF 类型、运输条件、是否有货梯/卸货平台

### 5.2 当前只能先定义 schema，不能稳定自动填值的

- 机柜编号与可分配机柜范围
- 服务网段 IP、网关 IP
- 商务接口人、技术接口人、值班电话
- 明确到单业务的网络带宽、开通口径、端口放通策略

## 6. 建议的自动填写分级

| 分级 | 说明 | 代表 slot |
| --- | --- | --- |
| `A: exact_only` | 必须命中同层实体，且证据唯一 | `location.building_code`、`location.room_name`、`location.rack_id` |
| `B: exact_or_inherited` | 允许从父层继承，但必须写明来源节点 | `location.address`、`power.generator_count`、`environment.temperature_range_c` |
| `C: exact_or_template_review` | 可用模板级默认值，但默认进入复核 | `rack.spec_mm`、`rack.power_capacity_kw`、`cooling.mode` |
| `D: manual_only` | 默认不自动填，由人工或外部系统补齐 | `network.gateway_ip`、`ops.delivery_contact` |

## 7. 首批建议落地的 20 个高价值 Slot

1. `location.data_center_name`
2. `location.address`
3. `location.building_code`
4. `location.floor_no`
5. `location.room_name`
6. `rack.spec_mm`
7. `rack.dual_feed`
8. `rack.pdu_spec`
9. `rack.power_capacity_kw`
10. `power.utility_input_count`
11. `power.transformer_capacity_kva`
12. `power.generator_count`
13. `power.generator_unit_kw`
14. `power.ups_topology`
15. `cooling.mode`
16. `environment.temperature_range_c`
17. `environment.humidity_range_pct`
18. `fire.extinguishing_system`
19. `logistics.has_freight_elevator`
20. `site.tier_level`
