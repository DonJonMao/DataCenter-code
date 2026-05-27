# 实体树主数据种子

## 1. 文档目的

本文件用于把当前 `知识数据/` 里的样例资料整理成一版可执行的实体树主数据种子，供后续 `entity`、`entity_relation`、`canonical_fact` 三类表初始化时直接使用。

这不是最终版资管主数据，而是当前语料可稳定沉淀出的第一版骨架。

## 2. 状态定义

- `high-confidence`: 资料中明确出现实体名称、层级或位置关系，可以直接建主数据节点。
- `needs-human-confirmation`: 资料里出现了实体，但命名、归属或层级还需要业务人员确认。
- `ambiguous`: 当前资料不足以稳定挂载到唯一节点，不应强行入树，应先作为 `scope_status=ambiguous` 的事实保留。

## 3. 实体树主数据建议字段

| 字段 | 含义 |
| --- | --- |
| `entity_id` | 稳定主键，建议业务无关、可版本化，如 `room_xianyang_2prod_3f_north` |
| `entity_type` | `province / city / data_center / building / floor / room / rack` |
| `canonical_name` | 标准名称 |
| `aliases` | 别名、简称、表格常见写法 |
| `parent_entity_id` | 父节点 |
| `status` | 当前确认状态 |
| `source_documents` | 证据来源文件列表 |
| `location_text` | 原文地址或位置描述 |
| `operational_status` | 如 `active / not_delivered / unknown` |
| `notes` | 备注，如“名称来自 sheet 名而非正文” |

## 4. 挂载原则

- 主路径采用 `城市 -> 数据中心 -> 楼宇 -> 楼层 -> 房间 -> 机柜`。
- 只有当资料中明确出现实体名称时才创建对应节点，不用推理出来的名称污染主数据。
- 不确定该挂在哪一层的内容，不进入实体树主数据，进入 `canonical_fact`，并写入：
  - `scope_status`
  - `scope_confidence`
  - `candidate_entity_ids`
  - `scope_reason`
- `rack` 层当前不能大量自动落库。没有机柜平面图、机柜清单、资管导出或明确房间内机柜编号映射时，不建立正式 `rack` 主数据。

## 5. 当前样例可沉淀出的实体树

### 5.1 树形预览

- 陕西省
  - 西安市
    - 中国移动（陕西西安）数据中心
      - 1#生产楼
        - 5F
          - 南机房
          - 北机房
    - 中国移动（西安）灞桥城东数据中心
      - 机房楼
        - 3F
          - 301机房
          - 302机房
        - 4F
          - 402机房
  - 咸阳市
    - 中国移动（陕西咸阳）数据中心
      - 2#生产楼
        - 2F
          - 南机房
          - 北机房
        - 3F
          - 南机房
          - 北机房
        - 4F
          - 南机房
          - 北机房
        - 5F
          - 南机房（未交付）
  - 西咸新区（行政挂载待确认）
    - 中国移动（陕西西咸）数据中心
      - 1#楼
      - 2#楼
      - 3#楼
      - 4#楼
      - 5#楼
      - 6#楼

### 5.2 节点清单

| entity_id | entity_type | parent_entity_id | canonical_name | aliases | status | source_documents | notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `province_shaanxi` | `province` | - | 陕西省 | 陕西 | `high-confidence` | 全部样例资料 | 根节点 |
| `city_xian` | `city` | `province_shaanxi` | 西安市 | 西安 | `high-confidence` | 西安、灞桥资料 | 作为城市维度主挂点 |
| `city_xianyang` | `city` | `province_shaanxi` | 咸阳市 | 咸阳 | `high-confidence` | 咸阳资料 | 作为城市维度主挂点 |
| `city_xixian_candidate` | `city` | `province_shaanxi` | 西咸新区 | 西咸 | `needs-human-confirmation` | `中国移动（陕西西咸）数据中心机房情况说明介绍.docx` | 文本地址写到咸阳市秦都区，但业务命名持续使用“西咸” |
| `dc_xian_main` | `data_center` | `city_xian` | 中国移动（陕西西安）数据中心 | 锦业路数据中心、锦业路 | `high-confidence` | `中国移动（陕西西安）数据中心机房情况说明介绍.docx`、`中国移动（陕西西安）数据中心机房维护能力知识库.xlsx` | 维护能力库 sheet 名为“锦业路” |
| `bld_xian_1prod` | `building` | `dc_xian_main` | 1#生产楼 | 1号生产楼 | `high-confidence` | `中国移动（陕西西安）数据中心机房情况说明介绍.docx` | 文中明确写明位于 1#生产楼五楼 |
| `floor_xian_1prod_5f` | `floor` | `bld_xian_1prod` | 5F | 五层 | `high-confidence` | `中国移动（陕西西安）数据中心机房情况说明介绍.docx` | 该层有南北两个机房 |
| `room_xian_1prod_5f_south` | `room` | `floor_xian_1prod_5f` | 南机房 | 五层南机房 | `high-confidence` | `中国移动（陕西西安）数据中心机房情况说明介绍.docx` | 与北机房并列出现 |
| `room_xian_1prod_5f_north` | `room` | `floor_xian_1prod_5f` | 北机房 | 五层北机房 | `high-confidence` | `中国移动（陕西西安）数据中心机房情况说明介绍.docx` | 与南机房并列出现 |
| `dc_baqiao_chengdong` | `data_center` | `city_xian` | 中国移动（西安）灞桥城东数据中心 | 城东数据中心、灞桥城东数据中心 | `high-confidence` | `中国移动（西安灞桥）数据中心机房情况说明介绍.docx`、`城东数据中心维护能力知识库.xlsx` | 文档与维护能力库一致 |
| `bld_baqiao_machine_room` | `building` | `dc_baqiao_chengdong` | 机房楼 | 城东机房楼 | `high-confidence` | `中国移动（西安灞桥）数据中心机房情况说明介绍.docx` | 当前资料仅体现为单栋机房楼 |
| `floor_baqiao_3f` | `floor` | `bld_baqiao_machine_room` | 3F | 三层 | `high-confidence` | `中国移动（西安灞桥）数据中心机房情况说明介绍.docx` | 已启用 301/302 机房 |
| `room_baqiao_301` | `room` | `floor_baqiao_3f` | 301机房 | 301机房（传输机房） | `high-confidence` | `中国移动（西安灞桥）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `room_baqiao_302` | `room` | `floor_baqiao_3f` | 302机房 | 302机房（自有业务机房） | `high-confidence` | `中国移动（西安灞桥）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `floor_baqiao_4f` | `floor` | `bld_baqiao_machine_room` | 4F | 四层 | `high-confidence` | `中国移动（西安灞桥）数据中心机房情况说明介绍.docx` | 已启用 402 机房 |
| `room_baqiao_402` | `room` | `floor_baqiao_4f` | 402机房 | 402机房（IDC业务机房） | `high-confidence` | `中国移动（西安灞桥）数据中心机房情况说明介绍.docx`、`城东数据中心维护能力知识库.xlsx` | 维护能力库还出现“证明材料图片为城东402机房” |
| `dc_xianyang_main` | `data_center` | `city_xianyang` | 中国移动（陕西咸阳）数据中心 | 咸阳数据中心 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx`、`中国移动（陕西咸阳）数据中心维护能力知识库 .xlsx` | 名称稳定 |
| `bld_xianyang_2prod` | `building` | `dc_xianyang_main` | 2#生产楼 | 第二生产楼、2号生产楼 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `floor_xianyang_2prod_2f` | `floor` | `bld_xianyang_2prod` | 2F | 二层 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | IDC 机房分布明确 |
| `room_xianyang_2prod_2f_south` | `room` | `floor_xianyang_2prod_2f` | 南机房 | 2层南机房 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `room_xianyang_2prod_2f_north` | `room` | `floor_xianyang_2prod_2f` | 北机房 | 2层北机房 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `floor_xianyang_2prod_3f` | `floor` | `bld_xianyang_2prod` | 3F | 三层 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | IDC 机房分布明确 |
| `room_xianyang_2prod_3f_south` | `room` | `floor_xianyang_2prod_3f` | 南机房 | 3层南机房 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `room_xianyang_2prod_3f_north` | `room` | `floor_xianyang_2prod_3f` | 北机房 | 3层北机房 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `floor_xianyang_2prod_4f` | `floor` | `bld_xianyang_2prod` | 4F | 四层 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | IDC 机房分布明确 |
| `room_xianyang_2prod_4f_south` | `room` | `floor_xianyang_2prod_4f` | 南机房 | 4层南机房 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `room_xianyang_2prod_4f_north` | `room` | `floor_xianyang_2prod_4f` | 北机房 | 4层北机房 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 文中显式出现 |
| `floor_xianyang_2prod_5f` | `floor` | `bld_xianyang_2prod` | 5F | 五层 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 仅出现南机房 |
| `room_xianyang_2prod_5f_south` | `room` | `floor_xianyang_2prod_5f` | 南机房 | 5层南机房 | `high-confidence` | `中国移动（陕西咸阳）数据中心机房情况说明介绍.docx` | 文中注明尚未交付，`operational_status=not_delivered` |
| `dc_xixian_main` | `data_center` | `city_xixian_candidate` | 中国移动（陕西西咸）数据中心 | 西咸数据中心 | `needs-human-confirmation` | `中国移动（陕西西咸）数据中心机房情况说明介绍.docx` | 数据中心本身确定，城市挂载需确认 |
| `bld_xixian_1` | `building` | `dc_xixian_main` | 1#楼 | 西咸数据中心1号楼 | `needs-human-confirmation` | `西咸数据中心1号楼维护能力知识库.xlsx` | 目前主要证据来自文件名和 sheet 名 |
| `bld_xixian_2` | `building` | `dc_xixian_main` | 2#楼 | 西咸数据中心2号楼 | `high-confidence` | `中国移动（陕西西咸）数据中心机房情况说明介绍.docx`、`西咸数据中心2号楼维护能力知识库.xlsx` | 文中明确给出功能和层数 |
| `bld_xixian_3` | `building` | `dc_xixian_main` | 3#楼 | 西咸数据中心3号楼 | `needs-human-confirmation` | `西咸数据中心3号楼维护能力知识库.xlsx` | 目前主要证据来自文件名和 sheet 名 |
| `bld_xixian_4` | `building` | `dc_xixian_main` | 4#楼 | 西咸数据中心4号楼 | `high-confidence` | `中国移动（陕西西咸）数据中心机房情况说明介绍.docx`、`西咸数据中心4号楼维护能力知识库.xlsx` | 文中明确给出功能和层数 |
| `bld_xixian_5` | `building` | `dc_xixian_main` | 5#楼 | 西咸数据中心5号楼 | `high-confidence` | `中国移动（陕西西咸）数据中心机房情况说明介绍.docx`、`西咸数据中心5号楼维护能力知识库.xlsx` | 文中明确存在，但机房到楼层分布未展开 |
| `bld_xixian_6` | `building` | `dc_xixian_main` | 6#楼 | 西咸数据中心6号楼 | `high-confidence` | `中国移动（陕西西咸）数据中心机房情况说明介绍.docx`、`西咸数据中心6号楼维护能力知识库.xlsx` | 文中明确为模块化机楼，共五层 |

## 6. 当前不建议直接入树的对象

| 对象 | 原因 | 建议处理 |
| --- | --- | --- |
| 机柜编号 `A01`、`B01`、`A10-A12` 等 | 当前主要来自工勘模板示例，不是数据中心知识库中的稳定主数据 | 等拿到机柜平面图、机柜分配表或资管导出后再建 `rack` 节点 |
| 西咸各楼的具体楼层到机房分布 | 文中只给总数或部分楼层描述，无法稳定命名每个房间 | 先做 `canonical_fact(scope_status=ambiguous)`，不要生成房间主数据 |
| 城东 201/202/401 等房间 | 文中说明 2-4 层每层两个机房，但仅显式点名 301、302、402 | 补机房平面图或维护库附图后再入树 |
| “锦业路”“城东”“西咸 2#楼”等简称体系 | 可作为别名，但不宜替代标准名 | 统一写入 `aliases`，主名仍用正式名称 |

## 7. 人工优先确认清单

1. `中国移动（陕西西咸）数据中心` 在实体树中到底挂 `咸阳市` 还是 `西咸新区`。
2. 西咸 `1#楼`、`3#楼` 是否真的对外提供当前工勘业务所需能力，以及它们的正式楼宇命名。
3. 灞桥城东数据中心 2F/4F 未显式命名房间的正式编号。
4. 机柜层是否已有外部资管系统、平面图或标准导出表可以直接接入，避免用文档抽取得到“半真半假”的 `rack` 主数据。

## 8. 后续落库建议

- 先以本文件初始化 `province / city / data_center / building / floor / room` 层的最小实体树。
- 所有事实写入时都必须关联 `entity_id`；若不能唯一关联，则不要写主数据节点，改写 `candidate_entity_ids`。
- 后续如果拿到以下资料，应立即触发主数据补全:
  - 机房平面图
  - 机柜分配清单
  - 资管系统导出
  - 楼宇/房间正式编码表
