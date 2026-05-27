# 中国移动数据中心工勘单自动填写系统技术设计文档

## 1. 文档信息

- 项目名称: 中国移动数据中心工勘单自动填写系统
- 文档类型: 技术设计文档
- 当前阶段: 方案收敛 / 架构设计
- 目标读者: 项目开发者、算法工程师、产品负责人、实施交付人员
- 文档目的: 明确系统边界、核心数据模型、技术架构、精度策略、评测方案与分阶段落地路径，作为后续项目搭建的单一设计基线

## 2. 背景与目标

### 2.1 业务背景

例子:
现场同事拿到 `工堪表-v2.32（20240612）.xlsx` 后，为了填写“单柜设计功率”这一格，往往要先翻 `中国移动（陕西西咸）数据中心机房情况说明介绍.docx`，再打开维护能力知识库确认数值和单位，最后还要人工判断这到底是楼宇级信息还是机房级信息。

当前中国移动数据中心相关工勘资料主要来自以下几类材料:

- 对外服务知识库 Excel
- 机房情况说明 Word
- 维护能力说明 Excel
- 资质与运营类调研表 Excel
- 各类客户侧工勘单 Excel

这些资料用于支撑面向不同客户、不同业务场景的工勘单填写。现有流程高度依赖人工理解、检索和复制整理，存在以下问题:

- 知识来源分散，格式不统一
- 同一字段在不同资料中表达方式不同
- 同一园区内存在楼宇、楼层、机房、机柜等多级实体，容易串填
- 专业术语、枚举值、数值单位和事实时间版本容易混淆
- 工勘单格式差异大，无法通过简单模板映射解决
- 业务要求极高事实准确度，不能接受无依据的生成式回答

### 2.2 项目目标

例子:
理想状态下，系统面对“机房地址”这个字段时，应该先认出目标单元格，再去知识库里找最合适的证据，最后写回 Excel，并告诉审核人“这个值来自哪份文档的哪一段”。

构建一个以证据为中心的工勘单自动填写系统，核心能力包括:

- 自动接入并解析多来源知识材料
- 将原始文档转化为可检索、可校验、可追踪的规范化事实层
- 自动理解不同 Excel 工勘单中的字段语义与填写要求
- 针对每个字段检索证据、生成候选答案、校验一致性，并安全回写
- 对每个填写结果提供证据链、置信度、冲突信息与人工复核建议

### 2.3 非目标

例子:
如果知识库里没有某机房联系人手机号，第一阶段系统就应该明确标记 `review_required`，而不是凭常识补一个看起来像手机号的数字。

以下内容不作为第一阶段目标:

- 做一个开放式问答机器人
- 对所有历史文档进行全自动零人工清洗
- 完全替代人工审核
- 在没有证据的情况下给出“合理猜测”

## 3. 样本现状与约束总结

基于当前 `projects/DataCenter` 中的样本材料，可归纳出以下设计约束。

### 3.1 知识材料现状

例子:
同一个对象可能在不同资料里写成“西咸数据中心1号楼”“1#生产楼”“一期1号楼”，这说明系统不能只靠字符串精确匹配，而要能做实体归一和作用域判断。

1. Word 说明书类材料结构相对稳定

- 典型文件:
  - `知识数据/中国移动（陕西西安）数据中心机房情况说明介绍.docx`
  - `知识数据/中国移动（陕西西咸）数据中心机房情况说明介绍.docx`
  - `知识数据/中国移动（陕西咸阳）数据中心机房情况说明介绍.docx`
- 常见章节:
  - 机房基本情况
  - 供电情况
  - 环境情况
  - 网络拓扑与带宽
  - 消防
  - 客户入住情况

2. Excel 维护能力知识库天然带有半结构化问答特征

- 常见列结构:
  - `类别`
  - `能力描述`
  - `是否满足（具体数值）`
  - `证明材料`
- 典型文件:
  - `知识数据/中国移动（陕西西安）数据中心机房维护能力知识库.xlsx`
  - `知识数据/城东数据中心维护能力知识库.xlsx`
  - `知识数据/西咸数据中心1号楼维护能力知识库.xlsx`

3. 存在异构 Office 文件与嵌入对象

- 部分文件带图片、嵌入文档、OLE 对象
- 存在 WPS 或非标准 OOXML 变体
- 样本中已出现异常文件结构，例如 `西咸数据中心6号楼维护能力知识库.xlsx` 无法按标准 `xl/workbook.xml` 结构解析

### 3.2 待填写工勘单现状

例子:
同样是地址字段，有的模板写“机房地址”，有的写“机楼位置”，有的直接写“站址/详细地址”，表头样子不同，但本质上都在问同一个 `location.address`。

1. 模板风格差异明显

- 问卷式: `工勘项 / 子项 / 实际情况 / 答复示例`
- Checklist 式: `类别 / 确认项 / 信息来源 / 实际信息`
- 横评式: `类别 / 子类 / 指标名称 / 机房信息`
- 排查式: 多 sheet，多层表头，强业务语义

2. 不同模板下字段语义高度重叠

尽管表格样式不同，但高频字段集中在以下主题:

- 基础信息: 机房名称、地址、楼宇、楼层、房间
- 机柜信息: 数量、尺寸、编号、可用空间、托盘、导轨
- 供电信息: 双路供电、UPS、柴发、单柜功率、PDU
- 网络信息: 带宽、上联链路、IP 网段、端口限制
- 资质与消防: 验收、备案、认证、消防系统
- 运维与管理: 值守、联系人、流程、维护能力
- 风险与不满足项: 不满足项、部分满足项、整改建议

### 3.3 关键设计结论

例子:
换句话说，这个系统不该是“丢一堆资料给模型自由发挥”，而应该像一条有质检的自动填表流水线: 先建事实台账，再做字段匹配，最后带证据回写。

从当前样本出发，本项目不应设计成“通用问答 RAG”，而应设计成:

`实体树主骨架 + 轻量关系图增强 + 原生 Office 解析优先 + Layout-Aware 兜底 + 规范化事实层 + Schema Mapping + JSON Patch 回写 + 校验驱动填表`

## 4. 设计原则

### 4.1 Evidence First

例子:
要填写 `location.address` 时，系统不能因为模型大概知道“西咸在咸阳附近”就直接落值，而必须拿出 `中国移动（陕西西咸）数据中心机房情况说明介绍.docx` 中对应段落或表格单元格作为证据。

所有填写结果必须能回溯到原始证据，不允许仅依赖模型常识输出。

### 4.2 Extract Before Generate

例子:
资料里写着“单台柴发容量2250KVA”，系统应先把它抽成一条结构化事实，后续无论模板写“柴发容量”“发电机功率”还是“备用电源单机能力”，都复用这条事实，而不是每次重新读原句。

优先抽取规范化事实，再做字段填写。生成式能力只用于:

- 结构理解
- 同义归一
- 复杂字段表述重写
- 多证据摘要

不直接作为最终事实来源。

### 4.3 Typed Field Routing

例子:
“是否双路供电”适合走布尔校验链路，“入场施工流程”适合走长文本受限生成链路，“机柜尺寸”则应走数值加单位链路，这三种字段不能让一个 Prompt 一把梭。

不同字段走不同决策路径，而非一个统一 Prompt 处理所有字段。

### 4.4 Safe Abstention

例子:
如果一份知识库写剩余机柜 80 个，另一份 Word 写 100 个，系统最安全的动作不是拍脑袋选一个，而是标成黄色待复核并把两条证据都挂出来。

证据不足、冲突未解、格式不确定时，应明确拒答或转人工复核，而不是强行填写。

### 4.5 Entity-Scoped Reasoning

例子:
“楼层净高 4.5m”如果只出现在“6号楼供电与环境”章节里，就不能被系统拿去填写“1号楼 A 机房”的净高字段，否则就是典型的跨实体串填。

所有事实、检索和填写都必须绑定实体作用域，至少覆盖:

- 园区
- 楼宇
- 楼层
- 机房
- 机柜

### 4.6 Version Awareness

例子:
如果 2024 版维护知识库写上联带宽是 10G，而 2025 版更新成 20G，且两者作用域完全一致，那么系统默认应优先采纳 2025 版，并保留旧值作为冲突审计信息。

事实必须带来源时间与抽取时间，发生冲突时优先近期、优先明确、优先高质量来源。

### 4.7 Native First, Layout Fallback

例子:
标准 `xlsx` 能直接拿到 `D4`、`E4` 这样的单元格坐标和合并关系，比先转成 Markdown 再猜行列更稳；只有遇到 WPS 坏文件或异常 OLE 嵌入时，才让 Docling 这类布局解析器兜底。

对当前样本中的 `docx/xlsx/xls`，优先使用原生 Office 结构解析，直接保留段落、sheet、行列、单元格坐标等高保真结构信息。

对于以下情况，再引入布局感知解析作为增强或兜底链路:

- WPS 异构文件
- 扫描件或图片型资料
- 嵌入对象较多的复杂文档
- 原生解析失败或结构严重破损的文档

### 4.8 Patch, Don’t Rewrite

例子:
系统应该像在原表上贴一张“只改 F2 这一格”的便利贴，而不是把整个 Excel 重新生成一遍，这样模板里的 Logo、边框、公式和隐藏列都不会被误伤。

模型和填表引擎只输出结构化补丁，不直接生成新的 Excel 文件。

回写必须满足:

- 保留原始模板样式、公式、批注、合并单元格和图片
- 对每个单元格输出结构化写入记录
- 所有写入均可回滚、可审计、可复核

### 4.9 Tree First, Graph Assisted

例子:
当用户要填“西咸 4 号楼 3 层 A 机房”的字段时，先沿实体树把搜索范围圈在这条路径附近，再用关系图把“柴发”和“柴油发电机”“A/B 路不同源”和“双路供电”这些别名关系补上召回。

知识组织的主骨架使用实体树，而不是从一开始就依赖通用知识图谱:

- 树负责空间作用域、继承边界、祖先回溯和冲突控制
- 轻量关系图负责术语别名、实体同一、设备依赖、证据关联等非层级关系

实体树用于主存储和主检索，轻量关系图用于增强召回和解释，不替代实体树。

### 4.10 Scope Uncertainty Is First-Class

例子:
文档如果只写“本楼支持双路供电”，却没有明确到具体哪一层或哪一机房，这条信息可以保留下来，但它的 `scope_status` 应该是 `inherited` 或 `ambiguous`，不能假装成机房级确定事实。

当事实无法安全判断属于哪一层时，不允许强行挂载到某个实体节点。

作用域不确定必须被显式建模，并影响后续检索和自动填写权限。

### 4.11 Preserve Parent Context For Embedded Attachments

例子:
如果 Excel 某一行标题写着“消防系统说明”，右侧单元格里嵌了一个 Word，子 Word 里的每一段都应该带着这行标题和所属楼宇信息一起被理解，而不是被当成一篇脱离场景的普通文档。

表格中嵌入的 Word、图片、附件，不得被当成完全独立的知识文档处理。

所有嵌入附件都必须继承其宿主表格的父上下文，包括:

- 来源 sheet / row / cell
- 所属类别和行标题
- slot 提示
- 实体范围提示
- 原始宿主文件定位

## 5. 总体架构

### 5.1 总体流程

例子:
可以把整条流程想成一条装配线: 左边吃进 Word、Excel、嵌入附件，右边吐出已填写的工勘单、字段级证据链和人工复核清单。

```text
原始资料接入
  -> 文件识别与解析
  -> 原生 Office 解析 / Layout-Aware 兜底解析
  -> 统一文档中间表示 Document IR
  -> 文档层级树 / 附件锚点构建 / 术语归一 / 实体识别
  -> 实体树构建 / 轻量关系边补充
  -> 规范化事实抽取 Canonical Facts
  -> 事实存储 / 文档树索引 / 语义索引
  -> 工勘单模板解析 Form Understanding
  -> 字段语义映射 Slot Mapping
  -> 术语注入 / 范例召回 / 字段路由检索
  -> 层级回溯 / Attachment Anchor 检索 / Small-to-Big Retrieval
  -> 候选答案生成
  -> 规则校验 / 单位校验 / 逻辑校验 / LLM Reviewer
  -> JSON Patch 生成
  -> Excel 回写 + 证据链输出 + 人工复核
```

### 5.2 模块划分

例子:
如果把系统比作一个工勘填报班组，`parsers` 负责把资料拆开看懂，`fact_builder` 负责记成标准台账，`filling_engine` 负责真正落笔，`export_audit` 负责留下“为什么这么填”的痕迹。

系统拆分为以下九个核心模块:

1. `ingestion` 原始资料接入
2. `parsers` 多格式解析器
3. `document_ir` 统一文档中间表示
4. `ontology` 术语、实体、字段本体层
5. `fact_builder` 规范化事实构建
6. `retrieval` 检索与候选证据召回
7. `form_understanding` 工勘单字段理解
8. `filling_engine` 字段填写与验证
9. `export_audit` 回写与审计输出

## 6. 模块详细设计

### 6.1 原始资料接入层 `ingestion`

例子:
把 `知识数据/` 整个目录扔进系统后，这一层先给每个文件登记身份，区分“这是标准 Word 说明书”“这是异常 WPS Excel”“这是待填写模板”，再决定后续走哪条解析链路。

#### 6.1.1 职责

- 扫描知识库目录与工勘单目录
- 计算文件指纹与版本信息
- 检测真实文件类型
- 记录采集时间、文件时间、来源目录
- 将文件送入适配解析器

#### 6.1.2 输入

- 目录路径
- 单文件上传
- 后续可扩展为业务系统推送

#### 6.1.3 输出

- `SourceDocument` 记录
- 文件元信息
- 原始文件路径
- 解析任务

#### 6.1.4 关键点

例子:
一个文件名字叫 `.xlsx`，实际却是 WPS 变体或损坏包时，这一层要先把它识别成“异常可疑文件”，而不是盲目交给标准 Excel 解析器然后整条链路报错。

- 不能只看扩展名，必须做真实类型探测
- 对临时文件、锁文件、损坏文件做隔离
- 对重复文件做哈希去重

### 6.2 多格式解析层 `parsers`

例子:
一份标准的 `西咸数据中心1号楼维护能力知识库.xlsx` 可以直接走 `openpyxl` 拿到单元格结构；一份损坏的异构 Office 文件则走降级链路，至少先把表格骨架和文本块救出来。

#### 6.2.1 支持优先级

第一阶段建议优先支持:

- `.docx`
- 标准 `.xlsx`
- 标准 `.xls`

第二阶段补充:

- WPS 异构 Office 文件
- 嵌入图片 OCR
- OLE 附件解包
- PDF
- Layout-Aware 解析器，例如 Docling / MinerU

#### 6.2.2 解析策略

例子:
标准 Word 说明书最好直接保留“章节标题 + 段落顺序”，这样后面抽“供电说明”时知道它来自哪个章节；而坏掉的 Excel 则哪怕只救出一张 Markdown 表，也比整份文件完全不可用强。

1. 原生 Word / Excel 解析为主链路

- 抽取段落、标题层级、表格、页眉页脚
- 保留段落顺序、章节路径
- 识别目录与正文的对应关系
- 抽取 sheet、合并单元格、单元格内容、公式、图片占位、超链接
- 识别表头区、数据区、备注区
- 保留单元格坐标与行列结构

2. Layout-Aware 解析作为兜底链路

- 在原生解析失败或结构损坏时，引入 Docling、MinerU 等布局感知工具
- 将复杂表格、嵌套内容、版面块转为结构化 Markdown 或中间 JSON
- Markdown 仅作为增强中间表示和调试视图，不作为唯一真相源

3. 异常文件处理

- 对非标准 OOXML 走降级路径
- 允许“解析成功但仅部分可用”
- 记录解析告警，不阻断后续流程

#### 6.2.3 输出对象

统一输出为 `DocumentIR`，并可选附带:

- `doc_tree` 文档层级树
- `attachment_anchors` 附件锚点
- `markdown_snapshot` 调试用结构化 Markdown
- `parse_trace` 解析链路与告警

### 6.3 统一文档中间表示 `document_ir`

例子:
无论输入是 Word 里的“二、机房供电情况说明”，还是 Excel 的 “D4=单台柴发容量2250KVA”，到了这一层都会被表示成统一的 block，后面的抽取器就不用再关心原文件到底来自哪个格式。

#### 6.3.1 目标

屏蔽 Word / Excel / 其他格式差异，为事实抽取和检索提供统一输入。

#### 6.3.2 核心结构

```json
{
  "document_id": "doc_xxx",
  "file_name": "中国移动（陕西西安）数据中心机房情况说明介绍.docx",
  "doc_type": "word",
  "source_path": "知识数据/...",
  "doc_date": "2025-08-18",
  "doc_tree": {
    "root_title": "中国移动（陕西西安）数据中心机房情况说明介绍"
  },
  "parent_context": null,
  "child_document_ids": [],
  "markdown_snapshot": null,
  "blocks": [
    {
      "block_id": "blk_001",
      "block_type": "heading",
      "text": "二、机房供电情况说明",
      "section_path": ["二、机房供电情况说明"],
      "page_hint": null,
      "location": {"paragraph_index": 21}
    },
    {
      "block_id": "blk_002",
      "block_type": "paragraph",
      "text": "1#生产楼现有2路10kV高压市电引入...",
      "section_path": ["二、机房供电情况说明"],
      "location": {"paragraph_index": 22}
    }
  ]
}
```

#### 6.3.3 Block 类型

- `sheet`
- `heading`
- `paragraph`
- `table`
- `table_row`
- `table_cell`
- `merged_region`
- `image_ref`
- `attachment_anchor`
- `attachment_ref`
- `note`

#### 6.3.4 表格嵌入附件的父子文档模型

例子:
假设 `城东数据中心维护能力知识库.xlsx` 里某行标题是“消防系统说明”，右侧单元格嵌了一个 Word。子 Word 切成多个 chunk 后，每个 chunk 都应该知道自己来自“消防系统说明”这一行，而不是失去宿主语义后被拿去回答别的字段。

对于“Excel 单元格中嵌入 Word / 附件”的情况，采用父子文档模型:

```text
Workbook
  -> Sheet
    -> Table Row
      -> Table Cell
        -> Attachment Anchor
          -> Child Document
            -> Child Section
              -> Child Chunk
```

关键规则:

- 子文档可以单独解析，但不能脱离父表格语义独立使用
- 所有子 chunk 继承父上下文 metadata
- 检索时先命中子 chunk，再回溯到 attachment anchor 和父行上下文
- 事实抽取时优先受父行 slot 提示约束，避免附件全文自由抽取

建议所有附件相关 fragment 至少带上以下字段:

- `parent_document_id`
- `parent_sheet_name`
- `parent_row_index`
- `parent_cell`
- `parent_row_header`
- `parent_category`
- `parent_slot_hint`
- `parent_entity_scope`

### 6.4 术语与实体层 `ontology`

例子:
资料里同时出现“西咸数据中心 1 号楼”“1#生产楼”“一期 1 号楼”时，这一层负责判断它们是不是同一个实体；出现“柴发”“柴油发电机”时，这一层负责把它们归到同一术语。

该层是项目亮点之一，必须作为独立模块建设。

#### 6.4.1 实体树层级

例子:
如果某条事实写的是“咸阳市 -> 中国移动咸阳数据中心 -> 2 号楼 -> 3 层 -> A 机房 -> A12 机柜”，那它在系统里的理想挂载方式就应该沿着这条路径逐层落位，而不是只记录一个模糊的“咸阳数据中心”。

```text
Province
  -> City
    -> Campus / DataCenter
      -> Building
        -> Floor
          -> Room
            -> Rack
```

#### 6.4.2 实体类型

- `data_center`
- `building`
- `floor`
- `room`
- `rack_area`
- `rack`
- `power_system`
- `cooling_system`
- `network_system`

#### 6.4.3 树主图辅的关系模型

主知识骨架使用实体树，补充使用轻量关系图。

轻量关系图只表达非严格层级关系，例如:

- `alias_of`
- `same_as`
- `is_a`
- `part_of`
- `depends_on`
- `evidence_of`
- `conflicts_with`
- `referenced_by`

#### 6.4.4 术语归一

需要维护 `TermAlias` 表，将不同表达映射为统一语义。例如:

- `柴发` -> `柴油发电机`
- `U电` -> `UPS供电`
- `双路供电` -> `dual_power_supply`
- `A/B路不同源` -> `ab_dual_source`
- `Tier3` / `T3` -> `tier_3`

同时为高频术语维护 `GlossaryTerm`:

- 术语标准名
- 定义
- 适用字段
- 相关别名
- 示例表达

#### 6.4.5 字段本体 Slot Ontology

例子:
模板里有人写“柴发单机容量”，有人写“备用发电机容量”，还有人写“柴油发电机额定功率”，如果没有统一 slot，本质同一个字段会被系统误当成三个任务。

为所有工勘字段建立统一 Slot 定义，例如:

- `location.address`
- `location.geo_coordinates`
- `environment.floor_height_mm`
- `rack.spec_mm`
- `rack.dual_feed`
- `power.ups_topology`
- `power.generator_unit_kw`
- `network.uplink_bandwidth`
- `network.public_ipv4_segment`
- `fire.extinguishing_system`
- `ops.maintenance_contact`

除 slot_code 外，每个 slot 还应维护最少以下策略字段:

- `default_scope_level`
- `allow_inheritance`
- `allow_auto_fill_when_ambiguous`
- `value_type`
- `formatter`
- `validator_refs`

示例:

```json
{
  "slot_code": "power.generator.capacity_kva",
  "default_scope_level": "building",
  "allow_inheritance": false,
  "allow_auto_fill_when_ambiguous": false,
  "value_type": "number",
  "formatter": "number_with_unit"
}
```

#### 6.4.6 轻量关系图与范例增强

第一阶段不建设重型知识图谱系统，而是采用轻量实体关系图与范例库:

- `Entity Graph`: 园区、楼宇、楼层、机房、机柜等实体关系
- `Concept Relation`: 术语间的 `is_a`、`part_of`、`alias_of` 关系
- `ExemplarCase`: 标准工勘单填写范例，供字段映射和长文本字段 Few-shot 参考

范例库的用途仅限于:

- 输出格式约束
- 术语和措辞对齐
- 字段填写风格参考

范例库不得直接作为事实来源。

#### 6.4.7 层级回溯顺序

当目标字段需要向上继承时，默认回溯顺序为:

`rack -> room -> floor -> building -> data_center -> city`

继承必须满足:

- slot 允许继承
- 上层事实不是 `ambiguous` 或 `unscoped`
- 无更近层级的冲突事实

### 6.5 规范化事实构建 `fact_builder`

例子:
原始材料里一句“设置 5 台科泰，5 台辛普森柴发，单台柴发容量 2250KVA”，到这里会被拆成“有无柴发”“柴发数量”“单台容量”几类可检索、可校验的标准事实。

#### 6.5.1 目标

将原始文档内容转化为结构化、可检索、可验证的 `CanonicalFact`。

#### 6.5.2 事实来源类型

1. 表格型事实

- 来源于维护能力知识库、对外服务知识库
- 规则特征明显，优先用规则抽取

2. 段落型事实

- 来源于 Word 说明书
- 适合用分段抽取 + LLM 结构化

3. 推导型事实

- 由多个事实或规则组合得出
- 例如机柜设计总功率可由 `单柜功率 * 机柜数量` 交叉验证

4. 附件绑定型事实

- 来源于表格中的嵌入 Word、嵌入文件、图片说明
- 需要继承宿主表格行的父上下文
- 默认优先受父行 slot 和实体范围约束

#### 6.5.3 CanonicalFact 结构

```json
{
  "fact_id": "fact_xxx",
  "slot_code": "power.generator.capacity_kva",
  "entity_id": "building_xixian_4",
  "scope_level": "building",
  "scope_status": "exact",
  "scope_confidence": 0.98,
  "candidate_entity_ids": ["building_xixian_4"],
  "scope_reason": "由sheet标题“西咸数据中心4号楼”和行标题共同确定",
  "value_type": "number",
  "value": 2250,
  "unit": "kVA",
  "normalized_value": 2250,
  "raw_value": "单台柴发容量2250KVA",
  "status": "supported",
  "confidence": 0.95,
  "doc_date": "2025-08-18",
  "source_priority": 0.9,
  "evidence_ids": ["evi_001"],
  "extraction_method": "rule_table",
  "parse_chain": ["native_xlsx", "fact_extractor_v1"],
  "created_at": "2026-03-31T00:00:00Z"
}
```

#### 6.5.4 Evidence 结构

```json
{
  "evidence_id": "evi_001",
  "document_id": "doc_123",
  "block_id": "blk_456",
  "sheet_name": "西咸数据中心1号楼",
  "cell_range": "D4",
  "quote": "设置5台科泰，5台辛普森柴发、单台柴发容量2250KVA",
  "parent_context": {
    "row_header": "设置柴发备用电源，及容量",
    "category": "动环-电气",
    "slot_hint": "power.generator.capacity_kva"
  },
  "locator": {
    "file_path": "知识数据/西咸数据中心1号楼维护能力知识库.xlsx",
    "sheet": "西咸数据中心1号楼",
    "row": 4,
    "column": 4
  }
}
```

#### 6.5.5 抽取策略

例子:
面对一行“是否满足（具体数值）= 是，单台柴发容量 2250KVA，证明材料=附件 Word”，系统不能只抽出“是”，还要把数值、单位、附件锚点和父行语义一并保留下来。

1. Excel 能力知识库

- 识别表头
- 识别 `能力描述` 列与 `是否满足（具体数值）` 列
- 将一行映射为一个或多个事实
- 将 `证明材料` 保留为图片/附件引用
- 当原生结构无法完整保留时，允许使用 Markdown 快照辅助抽取

2. Word 说明书

- 基于章节路由
- 在“机房基本情况”“供电”“网络”“消防”等章节内按 slot 模板抽取
- 对复杂句子使用 LLM 输出结构化 JSON

3. 服务知识库

- 作为运维能力、流程说明、服务保障类事实来源
- 多为文本型事实，常用于长文本字段或是否满足字段

4. 嵌入附件与表格套 Word

- 先保留宿主表格行与附件的父子关系
- 为每个附件生成 `attachment_anchor`
- 子文档切分后，所有 chunk 继承父上下文 metadata
- 采用 `small-to-big retrieval`:
  - 先召回子 chunk
  - 再回溯 attachment anchor
  - 再带出父行上下文
- 高风险字段不允许仅凭脱离父上下文的子 chunk 自动填

#### 6.5.6 作用域不确定事实的处理

例子:
一句“本楼已配置双路市电”可以安全挂到楼宇层；但如果模板在问某个具体机房是否双路供电，系统只能在 slot 允许继承且没有更细粒度冲突时才往下用。

每条事实都需要标注 `scope_status`，取值如下:

- `exact`: 作用域明确，可直接挂载到确定实体
- `inherited`: 事实属于上层实体，但允许下层继承
- `ambiguous`: 存在多个可能实体，但无法安全决策
- `unscoped`: 暂时无法确定作用域

使用规则:

- `exact` 可直接参与自动填写
- `inherited` 仅在 slot 允许继承时参与向下回溯
- `ambiguous` 默认不参与高风险字段自动填写
- `unscoped` 只作为人工辅助证据，不参与自动填

### 6.6 检索层 `retrieval`

例子:
当模板里写“PUE 预估值”时，系统可能先按 slot 去事实表查结构化值，再用全文或向量索引补召回“能效指标”“PUE”这些非统一表述，最后汇总成一个证据包。

检索层不是单纯向量检索，而是“事实存储 + 文档树索引 + 语义索引”的组合检索。

#### 6.6.1 存储与索引

建议采用三层存储与索引:

1. `Fact Store`

- PostgreSQL: 关系数据、事实表、模板表、运行记录
- 面向确定性字段，适合精确过滤和冲突消解

2. `Document Tree / Full-Text Index`

- PostgreSQL FTS 或 Tantivy/Elasticsearch
- 面向章节路径、段落、表格上下文、定位信息

3. `Semantic Index`

- pgvector
- 面向字段别名、术语近义、非标准表述、范例召回

原始文件与导出结果存储于文件系统或对象存储。

#### 6.6.2 检索对象

- `CanonicalFact`
- `Evidence`
- `AttachmentAnchor`
- `DocumentIR` block
- `FormField`
- `TermAlias`
- `GlossaryTerm`
- `ExemplarCase`

#### 6.6.3 检索策略组合

例子:
系统要回答“机房是否支持高压直流供电”时，可能先按 slot 查结构化事实，再用全文找说明段落，最后再拿术语表把“高压直流”“HVDC”这种表达合并起来看。

1. 结构化检索

- 按 `slot_code + entity_scope`
- 用于数值、枚举、布尔类字段

2. 全文检索

- 用于流程说明、联系人说明、备注类字段

3. 向量检索

- 用于字段别名映射、非标准表述召回

4. 图式约束

- 用实体关系限制搜索空间
- 例如已知当前表单是“西咸 4 号楼”，则只在该实体及其祖先范围内召回

5. 层级回溯检索

- 先查目标实体的 `exact` 事实
- 再按 `rack -> room -> floor -> building -> data_center -> city` 回溯可继承事实
- `ambiguous` 和 `unscoped` 默认不得用于高风险字段自动填写

6. Attachment Anchor 检索与 Small-to-Big Retrieval

- 对子附件先召回最细 chunk
- 再回溯到 `attachment_anchor`
- 再回溯到父表格行、父 sheet、父实体范围
- 最终交给生成器的不是孤立 chunk，而是“父行语义 + 子文档命中段”的证据包

7. 术语注入与范例召回

- 若字段或查询命中高频专业术语，则自动注入对应 Glossary 条目
- 对长文本字段或非标准表述字段，可召回 1 到 2 个高相似范例作为输出约束
- 范例只作为格式和措辞参考，不参与事实判定

### 6.7 表单理解层 `form_understanding`

例子:
看到模板里左侧写“机房地址”，右侧 `F2` 为空，这一层要先认出来“F2 是待填格”，再进一步判断“它问的是 `location.address`，而且风险级别高”。

#### 6.7.1 目标

将工勘单从“一个 Excel 文件”解析为“一组可填写字段对象”。

#### 6.7.2 核心任务

- 检测 sheet 结构
- 识别多级表头
- 定位待填区域
- 提取字段名、填写说明、示例值、备注
- 将字段映射为统一 slot
- 判断字段类型和实体范围
- 形成可执行的单元格补丁任务

#### 6.7.3 FormField 结构

```json
{
  "field_id": "field_xxx",
  "template_id": "tpl_001",
  "sheet_name": "机房Checklist信息",
  "cell": "F2",
  "display_name": "机房地址",
  "slot_code": "location.address",
  "field_type": "text",
  "scope_type": "room",
  "required": true,
  "format_hint": "精确到省-市-街-号",
  "example_value": "咸阳市秦都区彩虹南二路咸阳移动第二生产楼IDC机房",
  "risk_level": "high",
  "filling_strategy": "structured_first",
  "cell_coordinate": "F2",
  "write_mode": "patch"
}
```

#### 6.7.4 字段识别策略

例子:
一个模板把字段写成“PUE预估值”，另一个写“能效指标”，再一个写“综合能耗表现”，这一节的任务就是把这些不同表头看成同一个问题，而不是三个互不相干的新字段。

1. 规则识别

- 适用于列名固定、待填列明显的模板

2. 少样本语义分类

- 适用于字段名变体多、说明文字复杂的模板

3. 模板指纹

- 对已接入模板做版本指纹识别
- 便于后续快速复用

4. Schema Mapping

- 将表头、填写说明、示例值、相邻行列上下文联合建模
- 对例如“PUE预估值”“机楼编号”“是否高压直流供电”等非统一命名字段，映射到统一 slot
- 输出映射置信度，低置信度字段默认进入人工复核

#### 6.7.5 JSON Patch 协议

例子:
如果系统只决定“把 `机房Checklist信息!F2` 写成某个地址”，那它输出的就应该是一条补丁记录，而不是一个重新排版后的新工作簿文件。

填表引擎不直接操作 Excel 语义决策，而是先生成结构化补丁:

```json
{
  "field_id": "field_001",
  "sheet_name": "机房Checklist信息",
  "cell_coordinate": "F2",
  "slot_code": "location.address",
  "status": "auto_filled",
  "value": "陕西省咸阳市秦都区康定路与秦皇大道十字西南角中国移动数据中心",
  "source_evidence": [
    {
      "document_id": "doc_123",
      "locator": {
        "file_path": "知识数据/中国移动（陕西西咸）数据中心机房情况说明介绍.docx",
        "paragraph_index": 18
      }
    }
  ]
}
```

最终由程序侧使用 `openpyxl` 等库完成回写，确保原始模板格式不被模型破坏。

### 6.8 字段填写引擎 `filling_engine`

例子:
对于“是否双路供电”这种字段，它应该给出是或否并附证据；对于“入场施工流程”这种字段，它应该把多段原文压成模板要求的一段话，但不能擅自加新事实。

#### 6.8.1 核心思路

字段填写按类型路由，不走统一链路；模型只负责结构化理解和受限生成，不直接接管 Excel 写入。

#### 6.8.2 字段路由类型

例子:
“机柜数量”这类字段更像查台账，“消防系统类型”更像查枚举，“运维流程”更像做摘要，所以它们即便都出现在同一张表里，也应该走不同的处理器。

| 路由类型 | 典型字段 | 处理方式 |
|---|---|---|
| `structured_first` | 地址、机柜尺寸、机柜数量、单柜功率 | 优先查规范化事实，必要时回退原文 |
| `boolean_with_evidence` | 是否双路供电、是否具备柴发、是否通过验收 | 检索事实 + 规则校验 + 证据支持 |
| `numeric_with_unit` | 净高、面积、带宽、功率、电流 | 单位规范化 + 数值校验 |
| `long_text_summary` | 入场流程、运维流程、特殊要求 | 多证据检索后受限生成，允许注入术语与范例 |
| `list_or_enum` | PDU 规格、供电模式、消防类型 | 枚举映射 + 别名归一 |
| `human_review_required` | 联系方式、动态流程、存在冲突的字段 | 默认转人工复核 |

#### 6.8.3 填写链路

```text
FormField
  -> slot_code 识别
  -> entity_scope 确定
  -> 术语注入 / 范例召回
  -> 检索候选事实
  -> 候选证据聚合
  -> 规则与模型联合生成候选答案
  -> 规则校验 / 单位校验 / 逻辑校验
  -> LLM Reviewer 补充检查
  -> 格式化
  -> JSON Patch
  -> 自动填 / 待审核 / 拒答
```

#### 6.8.4 自动填判定

例子:
“机房地址”只有在证据明确、实体范围准确、没有冲突且格式通过校验时才自动写入；哪怕只差一步，比如来源不够强，也应该转人工复核。

自动填需要同时满足:

- 存在至少一个高质量证据
- 候选答案通过字段类型校验
- 无更高优先级冲突事实
- 当前字段不在强制人工复核清单
- 通过规则校验和单位校验
- 若证据来自嵌入附件，则其父上下文完整可用

#### 6.8.5 拒答判定

例子:
如果系统只找到一段脱离父上下文的附件内容，看起来像是在说“支持双路供电”，但无法确定说的是哪一栋楼或哪一层，那最正确的行为就是拒答。

以下情况直接拒答:

- 无法确定实体范围
- 无证据或证据太弱
- 多来源冲突且无法消解
- 数值单位不明确
- 高风险字段且仅有单一弱证据
- 仅存在 `ambiguous` / `unscoped` 事实，且字段不允许模糊自动填写

#### 6.8.6 校验器设计

例子:
模型可以帮你看“这两段运维流程有没有语义冲突”，但像 `20G` 不能写成 `20GB`、CIDR 格式是否合法、单柜总功率是否超上限，这些必须交给确定性规则。

校验必须分为两层:

1. 确定性校验器

- 单位换算校验
- 数值范围校验
- 枚举值约束
- 逻辑一致性校验
- 跨字段约束，例如“机柜总功率”不得明显超过“剩余供电容量”

2. LLM Reviewer

- 用于补充复杂语义一致性检查
- 用于生成冲突说明、人工复核提示
- 不替代确定性规则引擎

#### 6.8.7 结果状态模型

字段级结果统一使用三态:

- `auto_filled`: 已自动填写，证据充分且校验通过
- `review_required`: 已生成候选值，但存在冲突、低置信度或高风险提示
- `rejected`: 证据不足或无法安全填写

### 6.9 校验与审计层 `export_audit`

例子:
最终交付不只是一个填好的 Excel，还应该带着 sidecar JSON 和可选批注，让审核人点开某个单元格时，能直接看到“这格为什么这么填、来自哪里、有没有冲突”。

#### 6.9.1 回写内容

- 原始工勘单 Excel 中对应单元格
- 可选新增 `自动填写说明` sheet
- 生成 sidecar JSON 结果包
- 可选在单元格批注中写入来源摘要

回写策略必须是“补丁式回写”:

- 保留原始模板格式
- 不重建工作簿
- 不改写未命中的单元格

#### 6.9.2 输出结果结构

例子:
这份输出可以理解成“字段级施工记录单”。以后有人问“F2 为什么写成这个地址”，你可以直接从结果包里把 patch、证据和状态一起翻出来。

```json
{
  "run_id": "run_001",
  "template_id": "tpl_001",
  "results": [
    {
      "field_id": "field_001",
      "sheet_name": "机房Checklist信息",
      "cell": "F2",
      "slot_code": "location.address",
      "status": "auto_filled",
      "filled_value": "陕西省咸阳市秦都区康定路与秦皇大道十字西南角中国移动数据中心",
      "confidence": 0.96,
      "patch": {
        "sheet_name": "机房Checklist信息",
        "cell_coordinate": "F2",
        "value": "陕西省咸阳市秦都区康定路与秦皇大道十字西南角中国移动数据中心"
      },
      "evidence_ids": ["evi_001", "evi_002"],
      "review_required": false
    }
  ]
}
```

#### 6.9.3 审计要求

每个字段至少可追踪以下信息:

- 来源文件
- 来源位置
- 证据文本
- 抽取方法
- 置信度
- 冲突情况
- 是否建议人工复核
- 是否已写入批注

## 7. 数据模型设计

### 7.1 核心表

例子:
这些表可以理解成三本账: `source_document` 和 `source_fragment` 管原始资料账，`entity` 和 `canonical_fact` 管知识事实账，`fill_result` 和 `fill_patch` 管填表结果账，三本账串起来才能做可追责自动化。

建议至少包含以下表:

- `source_document`
- `source_fragment`
- `entity`
- `entity_relation`
- `entity_alias`
- `term_alias`
- `glossary_term`
- `slot_policy`
- `canonical_fact`
- `fact_evidence`
- `form_template`
- `form_field`
- `exemplar_case`
- `attachment_anchor`
- `fill_run`
- `fill_result`
- `fill_patch`
- `review_event`

### 7.2 表设计建议

例子:
如果未来发现某个单元格填错了，理想追查路径应该是 `fill_patch -> fill_result -> canonical_fact -> fact_evidence -> source_document`，这正是下面这些表结构要支持的事情。

#### 7.2.1 source_document

记录原始文档。

关键字段:

- `id`
- `file_name`
- `file_path`
- `file_hash`
- `doc_type`
- `true_format`
- `doc_date`
- `ingested_at`
- `parse_status`
- `parse_warning`

#### 7.2.2 entity

记录实体与层级关系。

关键字段:

- `id`
- `entity_type`
- `name`
- `normalized_name`
- `parent_id`
- `scope_path`
- `status`

#### 7.2.3 entity_relation

记录实体间的轻量图关系。

关键字段:

- `id`
- `src_entity_id`
- `relation_type`
- `dst_entity_id`
- `confidence`
- `source`

#### 7.2.4 slot_policy

记录 slot 的作用域和继承策略。

关键字段:

- `slot_code`
- `default_scope_level`
- `allow_inheritance`
- `allow_auto_fill_when_ambiguous`
- `value_type`
- `formatter`
- `validator_refs`

#### 7.2.5 source_fragment

记录块级或片段级内容，包括父子文档上下文。

关键字段:

- `id`
- `document_id`
- `block_type`
- `text`
- `locator`
- `parent_fragment_id`
- `parent_context`
- `attachment_anchor_id`

#### 7.2.6 canonical_fact

例子:
`canonical_fact` 就像系统里的标准台账条目，例如“西咸 1 号楼单台柴发容量 = 2250KVA，作用域 = building，来源 = 某个 sheet 的 D4 单元格”。

记录规范化事实。

关键字段:

- `id`
- `slot_code`
- `entity_id`
- `scope_level`
- `scope_status`
- `scope_confidence`
- `candidate_entity_ids`
- `scope_reason`
- `value_type`
- `raw_value`
- `normalized_value`
- `unit`
- `status`
- `confidence`
- `doc_date`
- `source_priority`
- `extraction_method`
- `parse_chain`

#### 7.2.7 form_field

记录表单字段。

关键字段:

- `id`
- `template_id`
- `sheet_name`
- `cell`
- `display_name`
- `slot_code`
- `field_type`
- `scope_type`
- `required`
- `format_hint`
- `risk_level`
- `filling_strategy`
- `cell_coordinate`
- `write_mode`

#### 7.2.8 glossary_term

记录术语定义与注入约束。

关键字段:

- `id`
- `term`
- `normalized_term`
- `definition`
- `aliases`
- `related_slots`
- `example_usage`

#### 7.2.9 exemplar_case

记录标准填写范例。

关键字段:

- `id`
- `template_name`
- `field_signature`
- `slot_code`
- `example_value`
- `evidence_summary`
- `applicable_scope`
- `embedding`

#### 7.2.10 fill_result

记录一次运行中某字段的结果。

关键字段:

- `id`
- `run_id`
- `field_id`
- `status`
- `filled_value`
- `confidence`
- `review_required`
- `rejection_reason`
- `conflict_summary`

#### 7.2.11 fill_patch

记录最终写回前的补丁。

关键字段:

- `id`
- `run_id`
- `field_id`
- `sheet_name`
- `cell_coordinate`
- `value`
- `comment_payload`
- `write_back_status`

#### 7.2.12 attachment_anchor

例子:
如果一个附件 Word 是从 `Sheet1!D8` 这格点开的，那 `attachment_anchor` 就是在数据库里把“这个子文档”重新绑回“它原来挂在哪一行、哪一类问题下面”。

记录嵌入附件与宿主表格上下文的绑定关系。

关键字段:

- `id`
- `parent_document_id`
- `parent_sheet_name`
- `parent_row_index`
- `parent_cell`
- `parent_row_header`
- `parent_category`
- `parent_slot_hint`
- `parent_entity_scope`
- `child_document_id`

## 8. 字段体系设计

### 8.1 一级分类

例子:
先把字段分成供电、网络、消防、运维这些大类，后面做校验和路由时就不会把“机柜尺寸”和“上联带宽”塞进同一套逻辑里处理。

根据当前样本，建议将工勘字段划分为以下一级域:

1. `basic_info`
2. `rack_and_space`
3. `power`
4. `cooling_and_environment`
5. `network`
6. `compliance_and_fire`
7. `ops_and_process`
8. `risk_and_gap`
9. `attachments_and_proofs`

### 8.2 建议的核心 Slot 清单

例子:
模板里可能写“机房地址”“机楼位置”“站址/详细地址”，但在系统内部都应该被收敛成同一个 slot，比如 `location.address`，否则后续抽取和校验都会重复造轮子。

所有 slot 除语义名称外，还必须定义:

- 默认作用域层级
- 是否允许继承
- 作用域不明确时是否允许自动填写
- 推荐格式化器与校验器

#### 8.2.1 基础信息

- `location.data_center_name`
- `location.address`
- `location.geo_coordinates`
- `location.building_code`
- `location.floor_no`
- `location.room_name`
- `ops.delivery_contact`
- `ops.maintenance_contact`

#### 8.2.2 机柜与空间

- `rack.available_ids`
- `rack.count.total`
- `rack.count.available`
- `rack.dimensions.width_mm`
- `rack.dimensions.depth_mm`
- `rack.dimensions.height_mm`
- `rack.u_count`
- `rack.available_u_range`
- `rack.guide_rail`
- `rack.tray_count`

#### 8.2.3 供电

- `rack.dual_feed`
- `rack.single_circuit_max_current_a`
- `rack.single_circuit_max_power_w`
- `rack.pdu.count`
- `rack.pdu_spec`
- `power.utility_input_count`
- `power.utility.voltage_level_kv`
- `power.ups_topology`
- `power.generator.exists`
- `power.generator_count`
- `power.generator_unit_kw`
- `power.generator.total_capacity_kw`

#### 8.2.4 网络

- `network.uplink_bandwidth`
- `network.uplink.count`
- `network.peer_device_model`
- `network.module.type`
- `network.public_ipv4_segment`
- `network.ipv6.service_cidr`
- `network.gateway_ip`
- `network.gateway.ipv6`
- `network.port_restriction`
- `network.routing_process`

#### 8.2.5 资质与消防

- `compliance.idc_license`
- `compliance.fire_acceptance`
- `compliance.project_completion_acceptance`
- `site.tier_level`
- `fire.extinguishing_system`
- `fire.vesda_enabled`

#### 8.2.6 运维与流程

- `ops.delivery_contact`
- `ops.maintenance_contact`
- `ops.oncall_phone`
- `logistics.has_freight_elevator`
- `logistics.has_loading_dock`

#### 8.2.7 风险与不满足项

- `risk.item`
- `risk.level`
- `risk.impact`
- `risk.mitigation`
- `gap.unsatisfied_item`
- `gap.partial_satisfied_item`

### 8.3 MVP 覆盖范围

例子:
第一版如果能稳定填好地址、机柜、单双路供电、带宽、消防这些高频字段，就已经足够展示项目价值；反过来，一上来就追求覆盖 200 个长尾字段，通常会把精度做散。

第一版不要试图覆盖所有字段，建议优先实现以下高价值、高复用字段:

- 机房名称
- 机房地址
- 楼宇 / 楼层 / 房间
- 机柜编号 / 数量 / 尺寸
- 单柜设计功率
- 是否双路供电
- PDU 数量与规格
- 柴发有无、数量、单台容量
- 单上联带宽
- 服务网段 IP / 网关
- 消防系统类型
- 是否具备 7x24 运维能力
- 入场/加电流程

## 9. 精度与安全策略

### 9.1 高风险字段清单

例子:
联系人电话、IP 网段、单柜功率这类字段一旦填错，后果往往不是“答案不优雅”，而是直接影响施工、交付或客户验收，所以系统默认应该更保守。

以下字段建议默认进入高风险:

- 地址
- 机柜编号
- 单柜最大电流 / 功率
- 带宽
- IP 网段与网关
- 联系人和电话
- 资质/认证/验收结论

### 9.2 冲突消解规则

例子:
如果 Word 说明书写“可用机柜 100 个”，而维护知识库写“剩余机柜 80 个”，系统要按作用域、时间、结构化程度和多源一致性排序，而不是简单选字数更多或模型更偏爱的那一条。

候选事实冲突时建议按以下优先级处理:

1. 实体范围更精确者优先
2. `exact` 优先于 `inherited`，优先于 `ambiguous` / `unscoped`
3. 文档日期更新者优先
4. 结构化表格事实优先于自由文本描述
5. 明确数值优先于“满足/不满足”类模糊表述
6. 多源一致优先于单源

若仍无法决策，则转人工复核。

### 9.3 数值与单位校验

例子:
知识库里写 `2.5KW`，模板要求填 `W`，系统就应该在回写前自动变成 `2500`；如果知识库写的是 `2250KVA`，模板问的是 `kW`，系统则要知道两者不能直接生搬硬套。

必须提供统一单位归一器，至少处理:

- `kW` / `KW`
- `kVA` / `KVA`
- `mm` / `毫米`
- `m2` / `㎡`
- `Gbps` / `G`

### 9.4 逻辑一致性校验

例子:
如果系统一边把“是否双路供电”填成“是”，一边又把某个相关字段填成“单路 PDU”且没有额外解释，这种互相打架的结果必须在写回前被拦下来。

必须建设规则引擎，至少覆盖:

- 容量关系校验
- 数值上下界校验
- 枚举与字段类型匹配校验
- 跨字段一致性校验
- 实体范围一致性校验

典型示例:

- `机柜总功率` 不应明显大于 `配电柜剩余容量`
- `IPv4/IPv6` 字段应满足合法 CIDR / IP 格式
- `楼宇`、`楼层`、`房间` 不能跨实体串填

### 9.5 受限生成策略

例子:
长文本生成更像“压缩改写”，不是“自由作文”。例如把三段入场流程说明压成模板要求的两句话，但不能凭空加一句“支持夜间施工”。

长文本字段允许 LLM 做重写，但需满足:

- 输入证据来源固定
- 输出长度受限
- 输出不得引入新事实
- 输出后做证据覆盖率检查

### 9.6 强制溯源与黄色冲突态

例子:
系统对冲突字段的处理方式，应该像给 Excel 某一格贴上黄色便利贴: 值先不强行落死，同时把两条互相矛盾的来源都展示给审核人看。

系统应支持以下审计与提示机制:

- sidecar JSON 中保留完整来源
- `自动填写说明` sheet 中展示来源摘要
- 可选在 Excel 单元格批注中插入来源说明
- 对冲突字段使用 `review_required` 状态，并在 UI 或导出结果中标为黄色待复核

## 10. 评测方案

### 10.1 评测集建设

例子:
你可以把 30 到 50 份人工填过的标准工勘单理解成系统的“驾考题库”，每次改检索、改抽取、改规则，都让它重新考一遍，才能知道是真进步还是只是在某张表上碰巧答对。

应尽快建立标准评测集，来源包括:

- Golden Dataset，建议第一批至少整理 30 到 50 份人工校验过的标准工勘单
- 历史人工填写过的工勘单
- 当前样本中已有填写内容的模板
- 人工标注的字段-证据对

### 10.2 评测样本标注字段

例子:
一条合格标注不应该只写“标准答案是 20G”，还要写清楚“答案来自哪份文档、哪个 sheet、哪一格或哪一段”，否则后面只能评答案，没法评证据。

每条标注建议包含:

- 模板名称
- sheet
- 单元格位置
- 字段显示名
- 标准答案
- 规范化答案
- 证据来源
- 实体范围
- 作用域状态
- 风险等级
- 是否允许拒答

### 10.3 核心指标

例子:
如果 `Auto Fill Precision` 很高，但 `Review Yield` 也高，说明系统虽然准，但太保守；如果 `Review Yield` 很低却经常填错，说明系统太敢写。

- `Field Exact Match`: 原始答案完全一致率
- `Field Normalized Match`: 归一化后匹配率
- `Evidence Precision`: 证据是否正确支撑答案
- `Auto Fill Precision`: 自动填字段的正确率
- `Review Precision`: 被标记人工复核的字段中，真正存在风险的比例
- `Review Yield`: 进入人工复核字段占比
- `Abstain Precision`: 拒答是否合理
- `Conflict Detection Recall`: 冲突是否被捕获
- `Template Generalization`: 新模板迁移能力
- `Patch Success Rate`: JSON Patch 成功回写率
- `P95 Latency`: 单表处理 P95 时延

### 10.4 评测维度

例子:
把结果按“西咸 / 西安 / 咸阳”“2024 文档 / 2025 文档”“问卷式模板 / Checklist 模板”拆开后，才能看出系统到底是真泛化了，还是只对某一类样本熟。

需要按以下维度拆分统计:

- 模板类型
- 字段类型
- 数据中心
- 文档年份
- 自动填 / 人工复核 / 拒答

## 11. 技术选型建议

### 11.1 开发语言

例子:
这个项目本质上是“文档解析 + 规则工程 + 检索编排 + 表格回写”，Python 在这几件事上的工具链最顺手，能更快把 MVP 落出来。

- Python 3.11+

原因:

- 文档解析生态成熟
- 数据处理与 LLM 接入方便
- 便于快速迭代验证

### 11.2 建议组件

例子:
`PostgreSQL + pgvector` 这一组的好处是，一个库里既能放结构化事实，又能做语义召回；对当前阶段来说，这比一开始上重型图数据库或独立向量集群更务实。

- API: FastAPI
- 数据模型: Pydantic / SQLModel
- 数据库: PostgreSQL
- 向量检索: pgvector
- 任务编排: Celery / Dramatiq / Arq
- 配置管理: pydantic-settings
- 文档解析:
  - Word: `python-docx`
  - Excel: `openpyxl`, `xlrd`, `pyxlsb`
  - Layout-Aware Fallback: `Docling` 或 `MinerU`
  - OCR: 第二阶段按需接入
- 回写: `openpyxl`
- 推理服务: 可选 `vLLM`，用于后期并发优化和持续批处理
- 日志与审计: structlog 或标准 logging + JSON formatter

知识图谱平台不是 MVP 必选项。第一阶段优先使用 PostgreSQL 中的树结构和关系表表达“树主图辅”模型。

### 11.3 模型使用建议

例子:
在这个系统里，模型更适合做“结构化助理”和“复核员”，比如帮你把段落抽成 JSON、把字段映射到 slot、生成冲突说明，而不是直接端到端替你填完整张表。

模型只建议用在以下环节:

- 文档块语义分类
- Slot 映射
- 段落结构化抽取
- 长文本字段受限生成
- 冲突说明生成
- 范例选择与术语注入决策辅助

不建议直接让模型端到端读取整份材料后填写整张表。

## 12. 推荐项目目录结构

例子:
这个目录可以理解成三段流水线: `data/raw` 放原料，`src/datacenter_rag` 放加工逻辑，`data/exports` 放成品；排查问题时，你能很快知道数据卡在了哪一层。

```text
DataCenter/
  docs/
    TECHNICAL_DESIGN.md
    FIELD_TAXONOMY.md
    EVALUATION_SPEC.md
  data/
    raw/
      knowledge_base/
      forms/
    normalized/
    exports/
  src/
    datacenter_rag/
      ingestion/
      parsers/
      document_ir/
      ontology/
      glossary/
      exemplars/
      attachment_context/
      fact_builder/
      retrieval/
      form_understanding/
      filling_engine/
      validation/
      export_audit/
      api/
      cli/
      utils/
  tests/
    fixtures/
    unit/
    integration/
    e2e/
  scripts/
    ingest_corpus.py
    build_facts.py
    parse_form.py
    run_fill_demo.py
  configs/
    development.yaml
    production.yaml
```

## 13. 分阶段落地路线

### Phase 0: 项目骨架

例子:
这一阶段像先把工地围挡、配电箱和工具间搭起来，不求“聪明”，先保证项目能跑、能测、能记日志、能稳定扩展。

目标:

- 初始化仓库结构
- 建立配置、日志、数据目录
- 选型并固定最小技术栈

交付物:

- 项目脚手架
- 基础 README
- 配置模板
- 第一批测试夹具

### Phase 1: 解析与中间表示

例子:
做到这个阶段结束时，你应该已经能把一份西咸说明书拆成结构化 block，而不是还停留在“整篇复制出来喂给模型”的粗放模式。

目标:

- 打通 `docx + xlsx` 解析
- 形成 `DocumentIR`
- 输出解析报告
- 明确原生解析与 Layout-Aware fallback 的分工边界
- 支持附件锚点与父子文档上下文继承

交付物:

- 文档解析器
- 统一中间表示
- 解析单测与样本输出
- fallback 解析策略与告警规范
- 附件锚点构建与 small-to-big 检索基线

### Phase 2: 事实层

例子:
这一阶段完成后，问“西咸 1 号楼单台柴发容量是多少”，系统应该优先命中事实表，而不是每次都回到原始文档里做一次临时阅读理解。

目标:

- 定义 `entity / entity_relation / slot_policy / fact / evidence`
- 从维护能力知识库和 Word 说明书中抽取第一批核心事实

交付物:

- 术语归一表
- 核心 slot 清单
- Glossary 初版
- 作用域规则与继承策略
- 事实表构建脚本
- 抽取质量评估结果

### Phase 3: 模板理解与自动填充 MVP

例子:
这里最理想的展示方式，是拿一张真实工勘表，稳定填进“机房地址、单双路供电、PDU 规格、上联带宽”这些字段，而不是只展示几段离线 JSON。

目标:

- 支持 1 到 2 个典型工勘单模板
- 实现字段识别、Schema Mapping、候选检索、JSON Patch 生成与回写

交付物:

- 模板解析器
- 字段映射器
- JSON Patch 协议
- MVP 自动填写链路

### Phase 4: 校验与审计

例子:
这一阶段更像给系统装刹车和行车记录仪，重点不是再多填几个字段，而是让它知道什么时候该停、停下来时要怎么解释。

目标:

- 建立冲突检测、拒答、人工复核流程
- 输出完整证据链
- 建立规则校验器与 LLM Reviewer 双层校验

交付物:

- 校验引擎
- sidecar JSON
- 证据说明 sheet
- 可选单元格批注

### Phase 5: 强化与亮点

例子:
只有前面基础链路足够稳，这一阶段去做 OCR、异常 Office 兼容、并发优化和吞吐压测，才会显得是工程亮点，而不是把问题往后藏。

目标:

- 支持更多模板
- 支持异常 Office 格式与 OCR
- 建立评测集和持续优化闭环
- 视业务规模引入 vLLM 并发优化与持续批处理

交付物:

- 新模板接入能力
- 异构文件解析增强
- 评测报告与迭代机制
- 性能压测与吞吐报告

## 14. 建议的首批实施任务

例子:
这份清单的本质是先打通“从读资料到写回一张表”的最短闭环，而不是一开始就把所有模块都做得很大、很全、但彼此连不起来。

为了最快开始搭建，建议第一轮只做以下任务:

1. 搭建项目目录与基础依赖
2. 实现 `docx` 与标准 `xlsx` 解析器
3. 定义 `DocumentIR`、`Entity`、`CanonicalFact`、`FormField` 四个核心模型
4. 定义 `EntityRelation`、`SlotPolicy`、`AttachmentAnchor`
5. 建立首批 `GlossaryTerm` 与 `ExemplarCase`
6. 明确高频 slot 的 `default_scope_level / allow_inheritance / allow_auto_fill_when_ambiguous`
7. 从以下样本中抽取第一批事实:
   - 西安说明书
   - 西咸说明书
   - 维护能力知识库
   - 对外服务知识库
8. 选择一个模板做 MVP:
   - 优先建议 `工堪表-v2.32（20240612）.xlsx`
9. 先覆盖 15 到 20 个高价值字段
10. 输出 JSON Patch、回写结果与证据说明
11. 建立最小规则校验器，先覆盖单位、CIDR、容量关系和冲突标记

## 15. 前置知识准备与人工梳理

除了代码实现之外，以下知识资产建议优先由人工梳理，或者采用“半自动生成 + 人工确认”的方式建立。

### 15.1 必须先人工梳理的知识资产

例子:
比如“西咸数据中心 1 号楼”和“1#生产楼”是不是同一栋楼，这类判断如果没人先定下来，系统后面就会在抽取、检索、回写三个环节里反复踩坑。

1. 实体树主数据

- 城市
- 数据中心 / 园区
- 楼宇
- 楼层
- 房间 / 机房
- 机柜或机柜范围
- 同名、别名、缩写、历史名称

2. 字段本体与 slot 策略

- slot 清单
- 字段别名
- 默认作用域层级
- 是否允许继承
- 作用域不明确时是否允许自动填写
- 输出格式要求

3. 术语表与缩写表

- 通信 / IDC / 运维 / 电力 / 制冷领域术语
- 内部缩写与同义词
- 标准定义
- 易混概念边界

4. 规则库与校验规则

- 单位换算规则
- 枚举值规范
- 容量和功率逻辑
- 地址 / IP / CIDR 合法性
- 哪些字段属于强人工复核

5. 来源优先级与冲突策略

- 哪类文档优先级更高
- 新旧文档冲突如何处理
- 楼宇级与房间级冲突如何处理
- 何种情况必须转 `review_required`

### 15.2 适合半自动生成后人工确认的内容

例子:
实体别名库就很适合先让程序从现有文档里捞候选，再由你快速审核确认，这样比完全手工录入省力，也比全自动放行稳得多。

1. 首批实体别名库
2. 首批 slot 到字段名映射样本
3. 范例补丁库 `ExemplarCase`
4. 附件锚点与父上下文提示
5. Golden Dataset 的初始草稿

### 15.3 关于预训练与微调的建议

例子:
现在就急着做微调，有点像地基还没打好就先研究吊灯样式；对这个项目来说，先把知识资产和评测集整理干净，收益通常远大于先训模型。

MVP 阶段不建议做通用预训练，也不建议一开始就做大规模微调。

优先级应为:

1. 先把实体树、slot 策略、术语表、规则库、评测集整理好
2. 先验证“无训练或仅 Prompt + Retrieval + Rules”能达到的上限
3. 只有在数据资产稳定后，再决定是否做轻量微调

不建议当前阶段做的事:

- 通用领域继续预训练
- 为了“更懂专业术语”而做大规模继续训练
- 在没有稳定标注数据前盲目微调

可选的后续微调方向:

1. 检索 / 重排微调

- 前提: 已有足够的字段到证据标注对
- 目标: 提高字段检索命中率和排序质量

2. 结构化抽取微调

- 前提: 已积累稳定的 fact / evidence 标注样本
- 目标: 提高段落到 JSON 结构化抽取稳定性

3. 字段映射微调

- 前提: 已有大量模板字段到 slot 的标注数据
- 目标: 提高 Schema Mapping 的召回和精确率

换句话说，本项目早期最缺的不是“更大的模型”，而是“更干净的知识资产”。

## 16. 后续文档建议

例子:
这四份配套文档其实就是项目的“技术地契”。后面无论是抽取规则、slot 路由，还是评测和人工校对，都会不断引用它们。

本设计文档之外，当前建议直接维护以下四份配套文档:

1. `ENTITY_TREE_SEED.md`

- 第一版实体树主数据种子
- 节点层级
- 别名
- 待确认实体

2. `FIELD_TAXONOMY_SEED.md`

- 首批 slot 定义
- 字段别名
- 数据类型
- 作用域
- 自动填写策略

3. `GLOSSARY_SEED.md`

- 术语表与缩写表
- 归一化映射
- 术语状态
- 与 slot 的关系

4. `EVALUATION_SPEC.md`

- 标注规范
- 评测集构造
- 指标定义
- 通过门槛

## 17. MVP 验收标准

例子:
如果到验收时，系统已经能稳定写 15 到 20 个高价值字段，并且每一格都能说清证据来自哪里、冲突怎么处理，那这个 MVP 就已经有很强的展示价值了。

当第一阶段 MVP 满足以下条件时，可视为具备进入小范围试用的基础:

1. 输入侧

- 能稳定解析当前样本中的 `docx` 与绝大多数标准 `xlsx`
- 能输出统一的 `DocumentIR`
- 对异常文件能给出明确告警，不因单文件异常导致整体失败

2. 事实层

- 已建立核心实体层级
- 已建立实体树和最小关系边模型
- 已实现不少于 20 个高频 slot 的抽取
- 每个事实均能回溯到原始证据位置
- 作用域不明确事实能正确标记 `exact / inherited / ambiguous / unscoped`

3. 模板侧

- 至少接入 1 个主模板，优先 `工堪表-v2.32（20240612）.xlsx`
- 能正确识别该模板中的待填字段、字段语义与目标单元格
- 能生成字段级 JSON Patch
- 能处理至少一类“表格嵌入附件”的父子上下文链路

4. 自动填写侧

- 可自动填写 15 到 20 个高价值字段
- 自动填字段具备证据链
- 对高风险且证据不足字段能拒答或标记人工复核
- 结果状态明确区分 `auto_filled / review_required / rejected`

5. 结果输出侧

- 可生成回写后的 Excel
- 可生成 sidecar JSON 结果包
- 可生成字段级审计信息
- 可选生成批注或说明 sheet

6. 质量侧

- 自动填写字段准确率达到可用门槛
- 证据命中率可人工验证
- 至少具备一组端到端集成测试
- 关键规则校验可稳定拦截显著冲突

## 18. 一句话总结

例子:
真正亮眼的展示方式，不是让模型回答得像一个“懂行专家”，而是现场点开某个单元格时，系统能同时给出答案、证据、冲突状态和回写记录。

该项目的核心竞争力不在于“把大模型接进来”，而在于构建一个面向工勘单填写场景的 `证据约束事实层`。只有把文档解析、实体作用域、字段本体、事实抽取、校验拒答和证据链全部工程化，这个项目才会真正扎实，也才具备亮点和可扩展性。
