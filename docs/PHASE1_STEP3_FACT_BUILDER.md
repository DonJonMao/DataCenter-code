# 一阶段设计说明（步骤三）：规范化事实抽取（Fact Builder）

## 1. 这一步的目标

把步骤二产出的 `DocumentIR` 转成后续可检索、可填表的结构化事实。

当前实现会产出一份运行时 `FactBundle`，里面有两类对象：

- `CanonicalFact`：标准化后的事实
- `Evidence`：事实对应的证据定位信息

这里要先说清一个边界：

- 当前主链路会把 `CanonicalFact` 持久化到数据库
- `Evidence` 当前主要保存在运行时内存知识库里，没有单独的数据库表

所以这一步已经具备“可解释填表”的基础，但还不是完整的“证据持久化审计系统”。

---

## 2. 一句话理解

- 当前代码：基于规则，从 `DocumentIR` 构建 `FactBundle(facts + evidences)`。
- 当前建议：从“全文硬编码规则抽取”演进到“上下文优先 + 候选事实 + 规范辅助校验”的结构化抽取。
- 大白话：不是让系统看整篇文档乱猜字段，而是先看这段话处在什么章节、什么表头下面，再抽值、定归属、做校验。

---

## 3. 输入与输出

### 3.1 输入

- 单个 `DocumentIR`
- `SlotPolicy` 列表
- `Entity` 列表

### 3.2 输出

- `FactBundle`
  - `facts: list[CanonicalFact]`
  - `evidences: list[Evidence]`

如果走当前 `build_runtime_knowledge_base` 主链路，还会额外发生两件事：

- `FactBundle` 被加入运行时内存知识库
- `facts` 被写入 `CanonicalFactRecord`

---

## 4. 当前实现里，`SlotPolicy` 和实体树到底起什么作用

### 4.1 `SlotPolicy` 的实际作用

从设计上说，`SlotPolicy` 是字段规则总表，应该描述：

- `slot_code`
- `aliases`
- `value_type`
- `default_scope_level`
- `allow_inheritance`
- `auto_fill_strategy`
- `risk_level`

但这里要分成“当前代码”和“当前建议”两层来看。

当前 `RuleBasedFactBuilder` 里，`SlotPolicy` 的实际作用比设计稿更窄：

- 主要用于按 `slot_code` 查 `value_type`

当前没有在 fact builder 内真正使用这些策略：

- `aliases`
- `default_scope_level`
- `allow_inheritance`
- `auto_fill_strategy`
- `risk_level`

这些策略更多是在后面的字段映射和自动填表阶段起作用。

如果按目前我更认可的方向，`SlotPolicy` 不应该被理解成“全文自由匹配器”，而应该被理解成：

- 统一字段字典
- 作用域与继承策略表
- 校验与风险控制入口

也就是说，它的核心职责不是“看到一句话就从零猜它属于哪个字段”，而是：

- 在上下文已经把候选范围缩小后，负责收敛到标准 `slot_code`
- 给后面的校验、继承、自动填写提供统一规则

### 4.2 实体树的实际作用

实体树当前用于做一个轻量的作用域归属判断：

- 从 `document.file_name + document.full_text()[:1500]` 里抽搜索文本
- 按 `scope_level` 限定允许的实体类型集合
- 对 `canonical_name` 和 `aliases` 计算文本相似度
- 选择最高分实体

这一步不是知识图谱推理，也不是严格实体链接，只是一个当前可用的近似匹配。

### 4.3 用人话说，这两个东西到底在干嘛

如果只用一句大白话来概括：

- `SlotPolicy` 解决“这句话说的是哪个字段”
- 实体树解决“这个字段的值到底属于谁”

举个最直接的例子：

- 假设某段供电描述里写了“外市电两路引入”

系统至少要回答两个问题：

1. 这句话在说什么

- 是在说地址？
- 还是楼栋编号？
- 还是市电路数？

这部分本质上就是 `SlotPolicy` 在帮忙定义目标字段。

2. 这句话属于谁

- 是整个园区 2 路？
- 某栋楼 2 路？
- 某个机房 2 路？

这部分本质上就是实体树在帮忙定义归属对象。

所以它们的分工可以粗暴理解成：

- `SlotPolicy` 管“字段名”
- 实体树管“归属对象”

只是要注意：

- 这是设计上的完整分工
- 当前代码里，`RuleBasedFactBuilder` 对 `SlotPolicy` 的利用还很有限，主要只用到了 `value_type`
- 实体树也只是做了一个轻量匹配，不是完整作用域推理

### 4.4 它们能不能看成一个统一知识图谱

概念上可以。

如果从知识图谱视角看，这一步至少有四类核心对象：

- `Entity`：数据中心、楼、楼层、机房、机柜
- `Slot`：地址、楼栋编号、市电引入路数、温湿度范围、制冷方式
- `Fact`：某个实体在某个 slot 上的一个值
- `Evidence`：这个值来自哪个段落、哪一行表格、哪张证明图

所以它们完全可以被理解为“同一个知识图谱里的不同节点类型”。

但工程实现上，我不建议把 `SlotPolicy` 和实体树揉成同一个模型，因为它们语义不同：

- 实体树描述“对象及其层级”
- `SlotPolicy` 描述“字段及其使用规则”

更合理的做法是：

- 逻辑上把它们看成一个统一知识图谱
- 实现上仍然保留分层建模

---

## 5. 当前代码实现的内部流程

这一节描述的是“仓库里已经实现的行为”，不是最终推荐形态。

### 5.1 汇总全文

- 使用 `document.full_text()` 把所有非空 block 文本拼成一个全文视图
- 后续规则抽取基本都在这个全文上做正则匹配

这里有一个隐含前提：

- `full_text()` 的顺序完全继承步骤二的 block 顺序
- 现在步骤二已经按 Word 原始文档流顺序输出 block，所以正文和表格的交错关系会被保留下来

### 5.2 顺序执行规则抽取器

当前 builder 里是写死的一组顺序规则函数：

- `_extract_data_center_name`
- `_extract_address`
- `_extract_building_code`
- `_extract_utility_count`
- `_extract_generator_count`
- `_extract_generator_unit`
- `_extract_temperature_range`
- `_extract_humidity_range`
- `_extract_rack_spec`
- `_extract_tier_level`
- `_extract_fire_system`
- `_extract_cooling_mode`

这意味着：

- 当前抽什么字段，是代码里硬编码决定的
- 不是由 slot policy 动态驱动的

### 5.3 作用域解析 `_resolve_entity`

每条事实在 `_make_fact(...)` 里都会走一次 `_resolve_entity(document, scope_level)`。

当前逻辑是：

- 根据 `scope_level` 选择允许实体类型
- 遍历全部实体，计算文本相似度
- 命中与 `scope_level` 同类型的实体时额外加一点分
- 选最高分实体作为结果

### 5.4 `scope_status` 的当前真实行为

当前实现里，`scope_status` 实际只有两种结果会被产出：

- 找到实体 -> `exact`
- 没找到实体 -> `unscoped`

虽然 `ScopeStatus` 枚举里还定义了：

- `inherited`
- `ambiguous`

但当前 fact builder 并没有真正产出这两类状态，也没有：

- 相似度阈值
- 多候选冲突判断
- 继承回溯判断

所以要特别避免把当前实现理解成“已经完成了精细作用域推理”。

### 5.5 生成 `CanonicalFact`

每条事实当前统一生成这些核心字段：

- `fact_id`
- `slot_code`
- `entity_id`
- `scope_level`
- `scope_status`
- `scope_confidence`
- `candidate_entity_ids`
- `scope_reason`
- `value_type`
- `value`
- `unit`
- `normalized_value`
- `raw_value`
- `confidence`
- `evidence_ids`
- `extraction_method`

其中有两个实现细节需要特别说明：

- `fact_id` 由 `document_id + slot_code + raw_value` 的 MD5 截断生成
- `value_type` 当前是对 `policy.value_type` 直接做 `str(...)`

这意味着从设计视角看它应该是 `number/text/range` 这类短值，但当前代码层实际字符串形式取决于枚举转字符串的结果。

### 5.6 生成 `Evidence`

每条事实当前都会创建一条 `Evidence`：

- 在 `document.blocks` 里找到“第一个包含 `raw_value` 的 block”
- 回填 `block_id`
- 记录 `locator.file_path`
- 如果命中块带了 `sheet_name / row_index / paragraph_index`，会一并回填到 locator
- 会把命中 block 的 metadata 复制到 `Evidence.metadata`

当前实现仍然没有做这些事：

- 不会处理多个 block 都命中同一句时的冲突消解
- 不会保证 quote 一定来自原文精确片段

如果没找到命中块：

- `Evidence` 仍然会生成
- 只是 `block_id` 和定位字段可能为空

---

## 6. 当前有哪些事实是硬编码支持的

一期规则当前主要覆盖这些字段：

- 数据中心名称
- 地址
- 楼栋编码
- 市电引入路数
- 柴发数量
- 单台柴发功率
- 温度范围
- 湿度范围
- 机柜规格
- 机房等级
- 灭火系统
- 制冷方式

这里还要补一个细节：

- `location.data_center_name` 当前不是从原文正则抽出来的
- 它是先解析出数据中心实体，再把该实体的 `canonical_name` 回写成 fact

所以这一条事实更像“实体归属结果的显式化”，不完全等价于“原文命中了这一句”。

---

## 7. `CanonicalFact` 和 `Evidence` 里各自有什么

### 7.1 `CanonicalFact`

你可以把它理解成“结构化结论卡片”，核心回答六个问题：

- 是哪个字段：`slot_code`
- 属于哪个实体：`entity_id`
- 声称的作用域是什么：`scope_level`
- 当前系统认为作用域是否明确：`scope_status`
- 值是什么：`value / normalized_value / unit`
- 证据引用了谁：`evidence_ids`

### 7.2 `Evidence`

你可以把它理解成“轻量取证卡片”，当前核心字段是：

- `evidence_id`
- `document_id`
- `block_id`
- `quote`
- `locator.file_path`
- `locator.sheet`
- `locator.row`
- `locator.paragraph_index`
- `metadata`

如果命中块本身带了 `proof_refs` 等 metadata，这些信息也会进入 `Evidence.metadata`，供后续回写或解释链路使用。

---

## 8. Word 与 Excel 在这一步的实际差异

### 8.1 共同点

- 都是先拼 `full_text()` 再跑规则
- 都产出同一种 `CanonicalFact + Evidence`

### 8.2 Word

- 规则更容易命中段落型句子
- 证据定位当前更容易留下 `paragraph_index`

### 8.3 Excel

- 行文本已经在步骤二被标准化成 `table_row` 文本，规则可以直接命中
- 当前 `EvidenceLocator` 已经会回填 `sheet/row`
- 如果行块挂了 `proof_refs`，这些证明引用也会跟进 evidence metadata

---

## 9. 两个例子

### 9.1 地址抽取

如果全文命中：

- `项目位于西咸新区沣西新城...`

当前会产出近似：

- `slot_code = location.address`
- `value = 西咸新区沣西新城...`
- `raw_value = 项目位于西咸新区沣西新城...`
- `scope_level = data_center`

并尝试找到第一个包含这句的 block 作为 evidence。

### 9.2 市电路数抽取

如果全文命中：

- `2路10kV市电引入`

当前会产出近似：

- `slot_code = power.utility_input_count`
- `value = 2`
- `normalized_value = 2`
- `scope_level = building`

然后再基于文档名和正文前 1500 字去猜它属于哪个楼或园区实体。

---

## 10. 与数据库和运行时知识库的关系

### 10.1 什么会被持久化

当前如果走主链路：

- `DocumentIR` 不落库
- `CanonicalFact` 会写入 `CanonicalFactRecord`

### 10.2 什么不会被单独持久化

当前没有：

- `EvidenceRecord` 表
- `upsert_evidences(...)` 这样的持久化入口

也就是说：

- evidence 会跟着 `FactBundle` 进入运行时内存知识库
- 填表输出时可以从内存里取出来附到结果上
- 但它还不是数据库里的独立审计资产

### 10.3 为什么当前会这样

因为现在的一期主链路更偏向：

- 先把事实表跑通
- 先让检索与自动填表能工作

证据独立落库、版本化、审计查询这些能力，还属于下一阶段增强方向。

---

## 11. 当前边界与已知问题

当前第三步仍然是“规则驱动的一期实现”，主要边界如下：

- 抽取覆盖率受规则完备度影响很大
- 规则主要在全文匹配，复杂跨块语义推理能力有限
- 没有 LLM 结构化抽取
- 图片文字、OLE 子文档、附件锚点没有进入主抽取链路
- 作用域解析没有 `ambiguous` / `inherited` 的真正产出逻辑
- `scope_status=exact` 在当前实现里偏乐观，只要挑出一个最佳实体就会打上去
- `SlotPolicy` 在 builder 中还没有真正驱动默认作用域、继承、风险策略
- 继续沿“全文堆正则”的方向扩张，人工维护成本会越来越高

一句话：

- 当前步骤三是“规则事实抽取可用版”，不是“完整事实治理系统”。

---

## 12. 第三步给第四步带来的价值

即使在当前这个简化实现下，步骤三仍然给后面的检索和填表提供了三类核心资产：

- 标准化字段值
- 基础作用域信息
- 轻量证据引用

后面的 `retrieval` 和 `filling_engine` 就是基于这些资产工作：

- 检索先在 fact 上找候选
- 填表再把命中的 evidence 附到输出 patch 里

---

## 13. 当前更推荐的 Step3 思路

我现在更推荐的方向，不是继续往 `RuleBasedFactBuilder` 里堆大量人工规则，而是改成：

- 上下文优先
- 候选事实优先
- 规范辅助
- 规则兜底

也就是先利用步骤二已经产出的结构化上下文，把候选范围缩小，再做抽取和校验。

### 13.1 总原则：先看上下文，再抽值

知识文档里的描述通常不是孤立句子，而是带着章节、表头、sheet、行头一起出现的。

所以 Step3 更合理的入口应该优先使用这些上下文：

- `section_path`
- `row_header`
- `column_headers`
- `header_rows`
- `sheet_name`
- `proof_refs`

而不是一上来把全文拼起来跑一组正则。

换句话说，Step3 不应该默认把自己当作“全文搜索器”，而应该先把自己当作“上下文感知抽取器”。

### 13.2 `SlotPolicy` 在这个思路里的定位

在这个版本的思路里，`SlotPolicy` 仍然保留，但角色要收缩。

它主要负责：

- 提供标准 `slot_code`
- 提供 `value_type`
- 提供默认 `scope_level`
- 提供是否允许继承
- 提供自动填写和风险策略

它不再承担的主要职责是：

- 对全文每一句描述从零做自由字段匹配

更合适的顺序是：

1. 先用上下文把候选字段域缩小
2. 再用 `SlotPolicy + glossary` 把候选内容收敛到标准 slot

这会比“把 `SlotPolicy` 当全文分类器”稳定得多。

### 13.3 GB50174-2017 在这一步里应该怎么用

`GB50174-2017 数据中心设计规范` 很值得用，但它更适合做“规范知识源”，而不是“站点事实源”。

我认为它在 Step3 里最适合承担三类角色：

1. 领域分类器来源

- 按章节把内容分成 `环境 / 空调制冷 / 供配电 / 网络布线 / 智能化 / 消防` 等域
- 用来缩小候选 slot 范围

2. 术语表与字段骨架来源

- 提供稳定术语
- 帮助生成 glossary
- 帮助生成 slot 初始草稿

3. 校验与打分来源

- 判断某条抽取结果是否符合规范口径
- 给候选 fact 做合理性校验和冲突提示

但它不适合直接做这些事：

- 不能证明某个具体数据中心真实具有什么配置
- 不能替代实体树
- 不能作为站点事实 evidence 直接入库

一句话：

- 规范告诉你“什么是合理的、怎么分类、怎么校验”
- 站点资料告诉你“这个地方实际是什么”

### 13.4 推荐的抽取链路

如果按我现在最认可的工程路线，Step3 更像下面这条链：

1. 候选片段筛选

- 从 `DocumentIR.blocks` 出发，不是从全文出发
- 先挑出和当前章节、表头、行头相关的 block

2. 领域路由

- 利用 `section_path + 表头上下文 + GB50174 章节域` 判断这段更像供电、制冷、消防还是环境

3. slot 收敛

- 在该领域内，再用 `SlotPolicy + glossary + alias` 收敛到标准 `slot_code`

4. 值抽取

- 对简单字段走规则或解析器
- 对复杂字段走受约束的 LLM 结构化抽取

5. 作用域归属

- 结合片段附近出现的实体名、sheet 名、表头、章节标题和实体树
- 判断值属于哪个实体

6. 规范校验

- 用 `GB50174 + 本地校验规则` 对候选值做合理性检查

7. 冲突消解

- 多来源候选 fact 合并、去重、打分、留证据

### 13.5 为什么这个思路比“继续堆规则”更合适

因为它把人工工作从“给每个字段写一堆正则”转成了“维护一套更稳定的知识资产”：

- 章节域
- 术语表
- slot 字典
- 实体别名
- 校验规则

这类资产变化更慢、可复用性更高，也更接近你现在手里这批文档的真实结构。

### 13.6 需要保留规则吗

需要，但规则的角色应该降级成“局部解析器”而不是“系统骨架”。

比较适合保留规则的字段包括：

- 数量
- 单位
- 范围
- 编号
- 明确枚举值

比较不适合继续靠重规则扩张的字段包括：

- 长文本说明
- 多条件句
- 带例外和否定的描述
- 运维流程、服务保障、商务类描述

### 13.7 最推荐的现实落地顺序

如果按投入产出比排序，我建议下面这个顺序：

1. 先把抽取入口从全文级改成 block / window 级
2. 让 `SlotPolicy` 回到“字段字典 + 策略表”的角色
3. 引入 `GB50174` 生成领域分类、术语表和校验规则
4. 做 candidate fact 层和冲突消解层
5. 只对复杂字段引入 LLM 结构化抽取
6. 最后再升级作用域解析

这个路线比“继续手写更多规则”更稳，也更符合当前文档规模和工程阶段。

---

## 14. 需要人工补充的最小知识

这里特意强调“最小”。

不是要你把所有字段、所有术语、所有实体一次性梳理完，而是只补那些机器最难稳定猜出来、但对结果影响最大的知识。

### 14.1 实体别名与归属确认

这一类最重要。

你至少需要人工确认这些内容：

- 同一个数据中心的正式名称、简称、历史写法
- 同一栋楼的不同写法是不是同一个对象
- 某些房间名、楼层名是不是稳定实体
- 当前哪些实体只是文件名出现，哪些在正文里真实出现

如果这一层不稳，后面再强的抽取也会把值挂错对象。

### 14.2 高价值 slot 的首批清单

不需要一次性定义全部 slot，但需要人工确认首批最值得做的那批。

建议你只先确认这些：

- 位置类
- 供电类
- 制冷类
- 环境类
- 消防类
- 少量物流 / 运维类高价值字段

核心不是“全”，而是“先确定 MVP 里哪些值得自动抽”。

### 14.3 模板字段与 slot 的少量对照样本

这不是让你人工给所有模板字段打标签。

你只需要给出一小批高频样本，例如：

- 模板里的某个字段名实际对应哪个 `slot_code`
- 哪些字段虽然名字像，但业务上不能视为同一个 slot

这批样本会直接决定字段映射器的稳定性。

### 14.4 站点内习惯表述和业务黑话

规范能给标准说法，但你项目里的资料很可能有本地化表达。

这一层最好人工补充：

- 某些楼宇、机房、设备的习惯简称
- 某些字段在内部资料里的常见写法
- 哪些词看起来像一个字段，实际在你们内部不是一个意思

这部分最适合进入 glossary 或 alias。

### 14.5 明确哪些字段必须人工复核

这一步很关键，但经常被忽略。

你需要明确告诉系统，哪些字段不值得自动化冒险：

- 联系人、电话
- IP、网段、网关
- 服务开通口径
- 商务或运维承诺类描述
- 时效性强、版本变化快的字段

这一类字段应优先标成 `manual_only` 或 `review_required`，而不是继续提高抽取规则复杂度。

### 14.6 你不需要额外人工做的事情

为了避免把范围搞大，这里也明确一下当前不建议你花时间去做的事：

- 不需要先手工整理整本 `GB50174`
- 不需要把所有知识文档逐句人工标 slot
- 不需要先把所有图片 OCR 成文本
- 不需要先建立完整企业级知识图谱

一期只要把“实体别名 + 首批高价值 slot + 少量模板映射样本 + 业务黑话”补起来，已经够推动 Step3 升级。

---

## 15. 代码对应位置

- 事实与证据模型：`src/datacenter_rag/fact_builder/models.py`
- 规则抽取主流程：`src/datacenter_rag/fact_builder/builder.py`
- 运行时知识库：`src/datacenter_rag/retrieval/store.py`
- 事实持久化入口：`src/datacenter_rag/storage/repository.py`
- 主链路串联入口：`src/datacenter_rag/bootstrap.py`
