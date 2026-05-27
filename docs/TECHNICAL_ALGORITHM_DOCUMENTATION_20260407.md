# DataCenter-RAG 技术算法文档

## 1. 文档目的

本文档面向论文写作、技术答辩和后续系统演进，完整描述当前 `DataCenter-RAG` 项目的实际算法实现。文档覆盖以下内容：

- 多源知识文档的统一解析与 `DocumentIR` 中间表示
- `section + index string` 构建算法
- 按站点与楼栋分库的知识库持久化与向量化
- 面向工勘单字段填写的分层检索、精排与 MAS 回答链路
- 回写、审计与可追溯性设计

本文档强调“当前代码已经实现的版本”，而非概念方案或未来设想。

---

## 2. 系统要解决的问题

目标任务是：输入一批数据中心知识资料和一份待填写工勘单模板，系统自动为表单字段生成候选答案、置信度、原文证据和出处，并区分：

- `auto_filled`：可直接回填
- `review_required`：可给候选，但需人工复核
- `rejected`：无法回答或拒绝填写

与通用 RAG 不同，本项目面对的是强结构、强约束、强实体绑定的知识场景，主要难点包括：

1. 知识来源异构。输入同时包含 Word、Excel、图片指针、表头、多级标题和跨 sheet 表格。
2. 问题粒度不均。工勘问题既有“是否具备双路供电”这类短判定题，也有“末端空调是否启用送/回风高温保护停机机制”这类细粒度机制题。
3. 主体范围严格。西咸园区共享说明和西咸 4 号楼专属资料不能混答，必须控制检索范围。
4. 最终输出不是开放式问答，而是必须写回 Excel 单元格，因此答案需要短、准、可审计。

因此，系统采用“粗到细、证据优先、受限回答”的链路，而不是一次性长上下文问答。

---

## 3. 总体架构

当前系统由六层组成：

1. 文档接入层
   - 扫描知识目录和工勘单目录，识别文件类型并生成源文档记录。
2. 统一解析层
   - 将 Word/Excel 解析为统一的 `DocumentIR`。
3. Section 索引构建层
   - 基于明确的 `section + direct_blocks + child_sections` 结构，调用 LLM 生成 `summary / index_terms / index_string`。
4. 分库向量化层
   - 以“全局共享 + 站点共享 + 楼栋专属”构建多个知识库，并分别持久化 section 向量和 block 向量。
5. 字段填写推理层
   - 工勘单字段解析、query planning、多 query 分层检索、重排序、MAS 裁决。
6. 回写审计层
   - 将答案、置信度、原文证据、出处写回 Excel，并生成 sidecar JSON。

可将整个系统抽象为以下流水线：

```text
知识文件
  -> Parser
  -> DocumentIR
  -> Section Hierarchy
  -> LLM Section Index String
  -> SectionIndexArtifact
  -> 分库
  -> Block/Section Embedding
  -> 持久化 Knowledge Base

工勘单 Excel
  -> FormInspector
  -> FormField
  -> QueryPlanner
  -> 分层检索
  -> 多 query 合并
  -> Final Rerank
  -> MAS Answer
  -> Exporter
```

---

## 4. 核心数据模型

### 4.1 DocumentIR

所有知识文档首先被统一转换为 `DocumentIR`。它是系统内的标准中间表示，字段包括：

- `document_id`
- `file_name`
- `doc_type`
- `source_path`
- `sheet_names`
- `markdown_snapshot`
- `blocks`
- `parse_trace`

其中 `blocks` 是后续所有检索与回答的基础单元。每个 `DocumentBlock` 包含：

- `block_id`
- `block_type`
  - `heading`
  - `paragraph`
  - `table_row`
  - `sheet`
- `text`
- `section_id`
- `section_path`
- `location`
  - `sheet_name`
  - `paragraph_index`
  - `row_index`
- `metadata`

这个设计的关键点是：系统不是直接把原文拼成一大段文本，而是保留“块级文本 + 结构路径 + 位置定位 + 表格元信息”。

### 4.2 SectionIndexArtifact

在 `DocumentIR` 之上，系统再生成 `SectionIndexArtifact`，用于存放每个 section 的检索表示。每条 `SectionIndexEntry` 包含：

- `section_id`
- `title`
- `section_path`
- `level`
- `parent_section_id`
- `child_section_ids`
- `direct_block_ids`
- `summary`
- `index_terms`
- `index_string`
- `child_index_strings`

这里的 `index_string` 是 section 级粗召回的核心对象。

### 4.3 FormField

工勘单中的每个待填写单元格会被解析为 `FormField`，包含：

- `field_id`
- `sheet_name`
- `cell_coordinate`
- `display_name`
- `row_index`
- `row_context`
- `metadata`
  - 当前主要包括 `query_scope_hints`
- `slot_code`
- `mapping_confidence`

需要强调的是：当前版本的最终检索主链路是“字段问题驱动”，`slot_code` 属于辅助信息，而不是必须条件。

---

## 5. 文档解析算法

### 5.1 Word 解析

Word 解析器对段落和表格统一遍历，并显式构造 section 结构，而不是把切分责任交给 LLM。

#### 5.1.1 标题检测

标题识别综合使用两类信号：

1. 样式信号
   - `Heading 1/2/...`
   - `标题1/2/...`
2. 文本模式信号
   - `一、...`
   - `（一）...`
   - `1、...`
   - `1. ...`
   - `（1）...`
   - `1）...`

同时用若干启发式规则过滤“看起来像标题但实际是句子”的文本，例如：

- 文本太长
- 包含明显句末标点
- 包含大量句内逗号
- 含有“采用、位于、配置、设置、具备、包括”等句子化动词且长度较长

#### 5.1.2 section 路径维护

一旦识别到某个标题，其层级被转换为 `current_section`：

```text
当前 section = 旧路径前缀 + 新标题
```

之后遇到的普通段落或表格行，都继承当前 `section_path`。

#### 5.1.3 表格行表示

Word 表格被拆成 `table_row` block。每行不仅保留文本，还通过 `metadata` 存储：

- 单元格内容
- 行标题
- 列头
- 表头快照
- 表格索引
- 图片/证明材料引用

这一步保证后续检索不是只看正文，而是能“看到表格语义”。

### 5.2 Excel 解析

Excel 不是按单元格独立建索引，而是按 sheet 和 row 构建结构化 block。

#### 5.2.1 sheet 作为天然 section 根

每个 sheet 先作为一个天然 section 根节点。之后解析器进一步识别：

- 表头行
- 类别列
- 合并单元格形成的纵向大类 section
- 单行标题
- 形如 `一、...`、`1. ...` 的行级标题

因此 Excel 的 section 结构不是纯平铺的，而是“sheet -> 大类 -> 子标题 -> 行”的层次。

#### 5.2.2 行级 block 表示

每个非空行会构造成 `table_row` block，保留：

- 原始单元格值
- 行标题 `row_header`
- 列头 `column_headers`
- header snapshot
- 分类 `category`
- sheet banner
- 证明材料指针

行文本不是只拼正文，而是保留 `C1=... | C2=...` 这类可追踪表示。

### 5.3 解析层的设计原则

当前版本坚持三个原则：

1. section 必须由解析器显式切出，不能交给 LLM 自己拆。
2. 表格语义必须进入 metadata，不能只保留表面文本。
3. 图片、证明材料当前只保留“指针”，不进入主要文本检索内容。

---

## 6. Section + Index String 构建算法

### 6.1 为什么需要 section 级索引

如果直接把原始 block 做向量检索，会出现两个问题：

1. 文档规模大时，细粒度 block 很难直接命中正确上下文。
2. 表格行和短段落文本过短，语义不稳定，容易因表达差异漏召回。

因此系统先为每个 section 构造一个更适合粗召回的索引表示，再从该 section 下钻到 block。

### 6.2 Section Hierarchy 构建

系统根据 `DocumentIR.blocks` 的 `section_path` 构造 section 树：

1. 遍历所有 block，按 `section_path` 聚类。
2. 自动补齐所有前缀路径，使中间父节点即使没有 direct block 也能成为 section。
3. 对每个路径生成 `SectionNode`。
4. 记录父子关系并按原文顺序排序。
5. 输出按深度逆序排列的后序遍历序列，用于“先子后父”的构建。

这样做的直接好处是：父 section 可以复用所有子 section 的索引结果。

### 6.3 先子后父的增量构建

构建顺序采用后序遍历：

```text
leaf section -> parent section -> grandparent section -> root
```

对于每个 section 节点，系统会收集：

- `direct_blocks`
  - 只属于当前 section 本层的 block
- `child_entries`
  - 已经完成构建的所有子 section 索引条目

然后把这两部分一起送入提示词。

### 6.4 提示词约束

Section 索引构建使用受限 LLM 提示，其任务不是摘要，而是构建“检索友好表示”。提示词明确要求：

- 只使用输入中明确出现的信息
- 优先保留原始术语和短语
- 不仅提取实体，也提取能力、接口、数值、约束、否定状态
- 父 section 必须完整保留下级 section 的已有索引
- 当前 section 只需要补充 direct blocks 中新增信息

输出 JSON 固定为：

```json
{
  "summary": "短摘要",
  "index_terms": ["术语1", "术语2"],
  "index_string": "term1 | term2 | term3"
}
```

### 6.5 子 section 复用策略

这是当前实现的关键点之一。

对于父 section：

1. 先继承全部 `child_entries.index_terms`
2. 先继承全部 `child_entries.index_string`
3. 再把当前 direct blocks 的新增信息接到后面
4. 最终做去重与长度裁剪

即：

```text
parent.index_string
= dedupe(child_1.index_string + child_2.index_string + ... + direct_increment)
```

这意味着：

- 父 section 不会重新压缩掉子 section 的细节
- 子 section 文本不会被父 section 冗余地全量重复抽取
- 如果父 section 只有标题和子 section，没有新增 direct 内容，则可以直接跳过 LLM 抽取

### 6.6 非冗余构建优化

当前实现包含一个明确优化：

- 如果当前 section 存在 `child_entries`
- 且它没有新增的非标题 direct content

则不调用 LLM，直接认为：

```json
{"summary":"","index_terms":[],"index_string":""}
```

随后在归一化阶段只继承子节点结果。

这保证了：

1. 父节点不会对子节点文本重复做一次抽取
2. token 成本显著下降
3. parent index 更稳定，不会因为重复抽取造成内容偏移

### 6.7 归一化规则

LLM 输出经过如下规范化：

1. `summary` 限制长度，去掉换行
2. `index_terms` 去除低价值泛词
3. `index_string` 按 `|` 分割后去重
4. 将子 section 的 terms 和 index string 合并到父 section
5. 最终 `index_string` 长度截断到 1200 字符以内

### 6.8 该算法的核心价值

可以把当前 section 索引构建理解为：

```text
显式 section 切分
  + 自底向上复用
  + LLM 只补本层增量信息
  + 父节点完整保留子节点索引
```

这比“整章全文摘要”更适合后续粗召回，因为它保留了多级结构中的局部细节。

---

## 7. 分库与知识库持久化算法

### 7.1 分库目标

当前知识并不是一个全局大库，而是按业务范围切成多个知识库。原因是：

- 不同站点不能互答
- 同站点下共享 Word 可以被多栋楼复用
- 每栋楼自己的 Excel 或专属文件只应进入对应楼栋库

### 7.2 三类知识角色

系统将知识文档划分为三类：

1. `global_shared`
   - 知识根目录下直接放置的全局共享文件
2. `site_shared`
   - 某站点目录下但不带楼栋号的共享文件
3. `scoped`
   - 文件名中带 `N号楼` 的楼栋专属文件

### 7.3 分桶规则

以站点目录为单位遍历文件：

1. 提取站点名
2. 检测文件名中是否有 `(\d+)号楼`
3. 若有，则进入该楼栋 bucket
4. 若无，则作为站点共享文件
5. 每个楼栋 bucket 最终包含：
   - 全局共享文件
   - 该站点共享文件
   - 该楼栋专属文件

这正对应用户要求的“西咸共享 Word 由 1-6 号楼共用，但不能与西安、城东共用”。

### 7.4 持久化产物

每个知识库目录下会生成：

- `manifest.json`
- `vectors.sqlite3`

同时在统一 artifacts 目录下保存：

- `documents/original/*.original.document_ir.json`
- `documents/section_index/*.section_index.document_ir.json`
- `section_ner_string/*.section_ner_string.json`

其中：

- `original.document_ir.json` 保存原文块结构
- `section_index.document_ir.json` 保存 section 级检索文档
- `section_ner_string.json` 保存 section 索引构建结果

---

## 8. 向量化与索引存储

### 8.1 双索引设计

系统为每个知识库同时建立两类向量索引：

1. `section` 向量索引
2. `block` 向量索引

这对应粗到细两阶段检索。

### 8.2 Block 检索文本构造

block 的 `search_text` 不是只用正文，而是拼接多个字段：

- 文件名
- 文档标题 `sheet_banner`
- sheet 名
- section path
- category
- row header
- column headers
- header snapshot
- block 正文

即：

```text
block_search_text
= file_name
  + sheet_banner
  + sheet_name
  + section_path
  + category
  + row_header
  + column_headers
  + header_snapshot
  + block.text
```

这样做是为了让表格行能带着“语义表头”被检索，而不是变成一串脱离上下文的单元格值。

### 8.3 Section 检索文本构造

如果存在 `SectionIndexArtifact`，section 的 `search_text` 不再是简单拼接全文，而是使用：

- `file_name`
- `section_path`
- `title`
- `summary`
- `index_terms`
- `index_string`

并且该 section 的 `block_ids` 会扩展为它自己的所有后代 section 所包含的 block。

因此 section 的语义索引和其覆盖的 block 范围是分离的：

- `search_text` 用于粗召回
- `descendant block_ids` 用于向下挖掘正文

### 8.4 当前向量数据库实现

当前持久化知识库使用 `SQLiteVectorStore`，每个知识库一个 `vectors.sqlite3` 文件，内部按 `collection_name` 区分：

- `<kb_id>__sections`
- `<kb_id>__blocks`

注意：

- 在线即时运行时可以使用内存向量库
- 但知识库构建阶段的持久化版本明确使用 SQLite

这意味着“向量数据库”在当前实现里不是外部 Milvus/PGVector，而是本地 SQLite + embedding JSON 存储 + 运行时余弦相似度搜索。

---

## 9. 工勘单字段理解

### 9.1 目标列识别

表单解析器首先在每个 sheet 前 20 行中检测目标填写列。它通过表头关键词打分，优先识别：

- `机房信息`
- `实际信息`
- `实际情况`
- `待填写`
- `填写内容`
- `应答`
- `答案`
- `是否满足`

同时会显式排斥：

- `说明`
- `标准`
- `示例`
- `样例`
- `参考`
- `证明材料`

### 9.2 待填字段识别

若某行的目标列为空，则从目标列左侧提取标签文本，组合为 `display_name`。

### 9.3 行上下文污染控制

当前实现只把 `D` 列及之前的文本写入 `row_context`，即：

```text
QUERY_CONTEXT_MAX_COLUMN = 4
```

这样可以避免“示例列、备注列、说明列”的污染被带入 query。

### 9.4 范围提示

系统从表单文件名自动抽取范围提示，例如 `西咸4号楼.xlsx` 会生成：

- `西咸4号楼`
- `西咸 4号楼`
- `4号楼`
- `4#`

这些提示后续会用于 query planning 和 MAS 约束，防止共享 Word 的园区级描述覆盖楼栋级事实。

---

## 10. Query Planning 算法

### 10.1 目标

当前版本不再只发单一 query，而是把字段问题转换为 4 到 5 条短语型 `query_variants`，用于多路径召回。

目标不是问答，而是：

- 保留主体
- 保留关键机制
- 保留状态词
- 控制 query 短小、密集、可检索

### 10.2 LLM Planner 输出格式

Query planner 的输出固定为：

```json
{
  "query_variants": [
    "...",
    "...",
    "...",
    "..."
  ]
}
```

约束包括：

- 必须 4 到 5 条
- 必须是短语，不是问句
- 尽量由 2 到 4 个语义短语块组成
- 禁止引入原问题和上下文中不存在的新实体
- 若有范围提示，不能丢掉楼栋主体

### 10.3 Query 归一化

query 会进行规范化：

- 去掉“是否、有无、能否”等问句词
- 去掉标点
- 统一空格
- 控制最大长度

### 10.4 规则回退

如果 LLM planner 失败，系统会回退到规则生成 query_variants。规则会结合：

- 字段问题
- 行上下文
- query hints
- 少量领域关键词补充

例如地址、北向接口、巡检频率等字段都有专门的规则短语模板。

### 10.5 范围前缀注入

生成完成后，系统会自动把 `query_scope_hints` 注入到 query variant 前面，形成如：

```text
西咸4号楼 机房面积
4# 机房面积
...
```

这一步是当前“共享 Word + 楼栋专属 Excel”共库场景下的关键约束机制。

---

## 11. 分层检索算法

### 11.1 总体思想

当前检索链路不是“直接在全量 block 上 top-k”，而是：

```text
query_variants
  -> section 粗召回
  -> 在 section 覆盖的 block 集合内细检索
  -> 多 query 合并去重
  -> final rerank
  -> top3 block
  -> section 正文扩展供 MAS 阅读
```

### 11.2 Section 层检索

对每条 query，系统先算 embedding，再在 `section_store` 中做层次化搜索。

#### 11.2.1 层次 beam search

section 检索不是平铺 top-k，而是：

1. 先从 `parent_section_id = None` 的根 section 中取候选
2. 以 beam 形式向子 section 扩展
3. 父子分数做路径融合

路径分数为：

```text
path_score = parent_score * 0.35 + child_score * 0.65
```

这样能体现“先确定大范围，再逐层下钻”的逻辑。

#### 11.2.2 退化策略

如果根层级检索失败，则退化为普通 section 全库检索。

### 11.3 Block 层检索

一旦得到若干 section 命中，系统收集这些 section 及其后代 section 的全部 `descendant_section_ids`，然后只在这些范围内搜索 block。

因此 block 检索不是全库搜索，而是“section 约束下的局部搜索”。

### 11.4 Block 初始打分

对每个候选 block，系统融合：

- block 向量相似度
- section 分数
- lexical similarity
- 质量调整项

无 rerank 时的综合分数为：

```text
score = 0.58 * block_score
      + 0.22 * section_score
      + 0.20 * lexical_score
      + quality_adjustment
```

其中 `quality_adjustment` 包含：

- 表头行惩罚
- 纯 sheet/heading 惩罚
- 证明材料类文本惩罚
- 若干领域对齐增益或惩罚

例如：

- “地址”问题会增益包含“位于、路、号、区”的文本
- “北向接口”问题会增益包含“接入动环系统、实时采集、实时传输”的文本
- 与问题明显错域的 block 会被额外降权

### 11.5 多 query 合并

每条 query variant 独立检索后，结果按 `block_id` 合并。

对于多次被命中的 block，系统增加两类奖励：

1. 重复命中奖励

```text
repetition_bonus = min(0.12, 0.03 * (occurrences - 1))
```

2. 共识奖励

```text
consensus_bonus = min(0.06, score_total * 0.02)
```

这相当于让“多个 query 都觉得相关”的 block 获得更高优先级。

### 11.6 邻域扩展

在初次合并后的 top block 周围，系统会做有限的邻域补充：

- 仅对正文 block 生效
- 在同一 section 内按原文顺序取前后相邻 block
- 相邻 block 会带轻微惩罚

扩展分数为：

```text
neighbor_score = seed_score - 0.06 - 0.02 * (distance - 1)
```

这样做的目的是：如果答案跨相邻段落或相邻表格行表达，系统能把邻近证据补进来。

### 11.7 Final rerank

多 query 合并与邻域扩展后，系统不会继续用 query_variants 精排，而是用“原始问题”对剩余 block 做最终 rerank。

如果 reranker 可用，则综合分数为：

```text
final_score = 0.45 * merged_score + 0.55 * rerank_score
```

如果没有外部 reranker 服务，则退化为启发式 reranker。

这一步正对应用户所要求的：

```text
原问题拆为 query_variants
-> query_variants 分层检索
-> 检索回多个 block 去重
-> 原问题在剩余 block 中做 final rerank
```

### 11.8 当前 reranker 位置

当前 reranker 并没有替代前面的 query_variants 或 section 检索，而是只做最后一步精排。

因此它是“末端重排序器”，不是“主检索器”。

---

## 12. Section 正文扩展与最终证据上下文

### 12.1 为什么不能只把 top3 block 丢给 MAS

如果最终 MAS 只看到零散 top block，会有两个问题：

1. section 级事实会被截断，尤其在长段落说明中
2. block 命中一级标题时，MAS 看不到标题下面的关键正文

例如“机房面积”问题，命中的一级 section 下面可能才包含“4#楼建筑面积 20488.86m2”这类关键句子。

### 12.2 当前实现

因此系统在 final rerank 之后，不是直接把 sparse block 送给 MAS，而是：

1. 取最终 block 命中所属的 top section
2. 读取这些 section 覆盖的全部 descendant blocks
3. 按原文顺序拼接为 `section_context`
4. 截断到单 section 的最大长度
5. 作为 pseudo-block 送给 MAS

也就是说：

```text
retrieved_blocks 用于：
- 直接抽取候选
- 证据打分

section_context_hits 用于：
- 最终 MAS 阅读正文上下文
```

这一步已经把“最终回答只看稀疏 block”的问题修正为“最终回答读扩展 section 正文”。

---

## 13. 答案生成算法

### 13.1 三层回答结构

当前回答层分为三种机制：

1. `DirectAnswerBuilder`
   - 启发式直接抽取候选
2. `LLMAnswerBuilder`
   - 单模型受限 JSON 抽取
3. `MASAnswerBuilder`
   - proposer / skeptic / judge 三段式裁决

在当前主链路里，最终输出主要依赖 MAS。

### 13.2 启发式直接抽取的角色

直接抽取并不是最终回答器，而是：

- 给简单字段提供一个高置信候选
- 在 MAS abstain 时作为 fallback 候选

它包含大量问题类型规则，例如：

- 是非题标签压缩
- 地址字段约束
- 端口、北向接口、巡检、DDoS、运营商等领域兼容性判断
- 结构化字段与细则字段的区分

### 13.3 MAS 三角色结构

MAS 采用三段式：

1. `Combiner / Proposer`
   - 负责拆分子问题并提出候选答案
2. `Skeptic`
   - 负责指出主体错配、子问题缺失、答案类型错误
3. `Judge`
   - 输出最终裁决 JSON

输出字段包括：

- `answer`
- `abstain`
- `confidence`
- `used_block_indices`
- `answer_status`
  - `complete`
  - `partial`
  - `none`
- `missing_subquestions`
- `reasoning_summary`
- `review_reason`

### 13.4 MAS 的关键约束

MAS 被明确限制：

- 不能引入外部常识
- 只能基于给定 top-k 证据
- 简单事实题在已有直接证据时不应过度保守 abstain
- 如果问题范围提示中包含具体楼栋，必须优先匹配该主体
- 园区总量不得替代具体楼栋事实

### 13.5 启发式 fallback

如果 Judge abstain，但直接抽取候选满足以下条件：

- 与证据兼容
- 不是明显不合规的短答案
- 能覆盖主要结论

则系统可以回退为：

- `mas_debate_judge_heuristic_fallback`
- 或 `mas_debate_judge_partial_fallback`

这避免了 MAS 在简单题上的过度保守。

### 13.6 置信度融合

MAS 或 LLM 给出的原始置信度不会直接作为最终值，而是与证据分数融合。基本形式为：

```text
blended_confidence = 0.65 * llm_confidence + 0.35 * evidence_score
```

如果启发式候选与最终答案一致，还会做上调。

---

## 14. 回写与审计输出

### 14.1 写回目标

系统不仅把答案写回目标单元格，还会写入四类审计字段：

- `答案`
- `置信度`
- `原文本`
- `出处`

### 14.2 review_required 的显式标记

对于 `review_required`，系统会：

- 将单元格标红或着色
- 添加 Excel comment
- comment 中写明“待人工复核”和具体 `review_reason`

### 14.3 sidecar JSON

同时会输出整次运行的 JSON，包括：

- `run_id`
- `template_id`
- `form_path`
- `patches`
- `summary`

这使得整个回表过程具备离线复审与再分析能力。

---

## 15. 当前实现的关键工程特征

### 15.1 并非纯向量问答

当前系统不是简单的“embedding + top-k + LLM”。它是：

```text
显式解析
-> section 结构化索引
-> 分层检索
-> 多 query 合并
-> final rerank
-> section 正文扩展
-> 受限 MAS 回答
```

### 15.2 并非纯规则系统

系统中虽然有大量启发式规则，但它们主要承担：

- query hint 补充
- block 质量校正
- 简单候选抽取
- 回答合法性校验

真正的 section 索引生成和最终裁决仍然使用 LLM。

### 15.3 当前“slot”不是主检索中心

项目保留了 ontology、slot policy、slot mapper、fact builder 等基础设施，但在当前 v2/v3 主链路中：

- 主检索更依赖字段问题、row context、scope hints 和 query planning
- `slot_code` 更多是辅助补词和结构化约束

换言之，当前系统的主干更接近“问题驱动的分层检索回表”，而不是“先 slot 化再全流程推理”。

---

## 16. 可写入论文的方法概括

如果要把当前系统抽象成论文中的方法，可概括为：

### 16.1 方法名称建议

可以使用如下表述之一：

- Hierarchical Section-Aware Retrieval for Data Center Survey Form Filling
- Section-Indexed Retrieval-Augmented Multi-Agent Form Filling
- Structure-Preserved Knowledge Grounding for Survey Workbook Auto-Filling

### 16.2 方法核心贡献点

基于当前实现，可以归纳出四个真实贡献点：

1. 显式 section 解析与自底向上的 `index_string` 复用机制
   - 避免父 section 对子 section 冗余抽取
   - 保留细粒度索引信息
2. 面向表格知识的 enriched block search text 设计
   - 将文件名、sheet、分类、行头、列头和 header snapshot 一起进入检索文本
3. 面向工勘字段的多 query 分层检索与最终原问题精排
   - 先 recall，再用原问题 rerank
4. section 正文扩展 + 受限 MAS 裁决
   - 最终回答不是只看 sparse hit，而是看完整 section 正文上下文

### 16.3 论文中的算法主线

论文方法部分可写成以下四阶段：

1. Structure-aware document normalization
2. Bottom-up section index string construction
3. Hierarchical multi-query retrieval and final reranking
4. Evidence-constrained multi-agent answer generation

---

## 17. 局限性与后续工作

当前实现仍有若干局限：

1. 向量库存储采用 SQLite，适合中小规模知识库，但不适合超大规模在线服务。
2. section `index_string` 当前仍有长度上限，极端大 section 下仍可能发生压缩截断。
3. MAS 对某些字段仍偏保守，尤其是“名称相近但业务定义更细”的字段。
4. query planner 仍可能生成不够理想的短语拆分，影响早期召回。
5. 图片和证明材料当前只保留指针，没有进入视觉理解链路。

这些内容都可以作为论文的 future work。

---

## 18. 与当前代码的对应关系

核心实现文件如下：

- 文档中间表示：`src/datacenter_rag/document_ir/models.py`
- Word 解析：`src/datacenter_rag/parsers/docx.py`
- Excel 解析：`src/datacenter_rag/parsers/excel.py`
- section 树构建：`src/datacenter_rag/section_ner_string/hierarchy.py`
- section 提示与归一化：`src/datacenter_rag/section_ner_string/prompts.py`
- section 索引流水线：`src/datacenter_rag/section_ner_string/builder.py`
- section index document 构建：`src/datacenter_rag/section_ner_string/document_ir.py`
- 分库构建：`src/datacenter_rag/knowledge_base_build/scope.py`
- 知识库持久化构建：`src/datacenter_rag/knowledge_base_build/builder.py`
- 向量检索：`src/datacenter_rag/retrieval/vector_retriever.py`
- 知识库运行时封装：`src/datacenter_rag/retrieval/store.py`
- 表单解析：`src/datacenter_rag/form_understanding/parser.py`
- query planner：`src/datacenter_rag/filling_engine/query_planner.py`
- 直接抽取：`src/datacenter_rag/filling_engine/direct_answer.py`
- LLM 抽取：`src/datacenter_rag/filling_engine/llm_answer.py`
- MAS 回答：`src/datacenter_rag/filling_engine/mas_answer.py`
- 填写引擎：`src/datacenter_rag/filling_engine/engine.py`
- 回写与审计：`src/datacenter_rag/export_audit/exporter.py`
- 系统装配：`src/datacenter_rag/bootstrap.py`

---

## 19. 一句话总结

当前 `DataCenter-RAG` 的本质不是通用问答系统，而是一个“面向工勘回表任务的结构保持型分层检索与受限多智能体回答系统”：它先把 Word/Excel 显式拆成 section 和 block，再自底向上构建 section 索引，按站点和楼栋分库持久化，随后对工勘字段执行多 query 分层检索、原问题精排、section 正文扩展和 MAS 裁决，最终将答案与证据一并回写到表单中。
