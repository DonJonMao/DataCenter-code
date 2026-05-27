# 一阶段设计说明（步骤二）：统一文档中间表示（DocumentIR）

## 1. 这一步的目标

把 Word 和 Excel 解析成统一的数据结构，供后面的事实抽取、检索、填表共用。

这一步的核心不是“理解业务含义”，而是“把不同格式翻译成同一种内部结构”。

---

## 2. 一句话理解

- 技术说法：将不同文档格式标准化为 `DocumentIR + DocumentBlock`。
- 大白话：把文档内容整理成统一积木块，后面的模块只对这些积木块工作。

---

## 3. 输入与输出

### 3.1 输入

- 单个文件路径
- 解析器配置 `ParserSettings`

### 3.2 输出

- 一个 `DocumentIR`

当前解析器分发规则是：

- `.docx` -> `DocxParser`
- `.xlsx / .xls / .xlsm / .xlsb` -> `ExcelParser`

---

## 4. `DocumentIR` 里到底有什么

当前模型字段如下：

- `document_id`
- `file_name`
- `doc_type`
- `source_path`
- `doc_date`
- `sheet_names`
- `parent_context`
- `child_document_ids`
- `markdown_snapshot`
- `blocks`
- `parse_trace`

其中有几点要特别说明：

- `document_id` 仍然沿用文件 SHA-256 前 12 位
- `doc_date` 当前只有 Word 解析器会尝试抽取
- `parent_context` 和 `child_document_ids` 目前只是预留字段，主链路没有真正填充
- `markdown_snapshot` 是调试视图，不是另一套业务数据
- `DocumentIR` 当前不会落数据库表，只在运行时对象和内存知识库中使用
- 图片证明当前不会做 OCR，但会尽量保留到 block metadata 的 `proof_refs`

---

## 5. `DocumentBlock` 里到底有什么

每个统一块包含：

- `block_id`
- `block_type`
- `text`
- `section_path`
- `location`
- `metadata`

`location` 当前只有三类位置字段：

- `sheet_name`
- `paragraph_index`
- `row_index`

`DocumentIR.full_text()` 的行为也很重要：

- 会按当前 `blocks` 顺序，把所有非空 `block.text` 用换行拼起来

这意味着：

- 后续抽取器看到的是“解析器产出的块顺序”
- 如果块顺序有偏差，`full_text()` 也会继承这个偏差

对表格块来说，`metadata` 当前已经不仅是原始值，还会尽量补充：

- `cells`
- `row_header`
- `column_headers`
- `header_rows`
- `proof_refs`

---

## 6. Word 当前是怎么被解析的

### 6.1 块类型

Word 当前会产出三类块：

- `heading`
- `paragraph`
- `table_row`

### 6.2 标题识别规则

当前标题识别不是按内容语义判断，而是看段落样式名：

- 样式名包含 `heading`
- 或样式名以 `标题` 开头

如果命中标题：

- 当前段会被记为 `heading`
- 解析器会尝试从样式名里取层级数字
- 用这个层级更新 `section_path`

如果没有命中标题：

- 就记为普通 `paragraph`

### 6.3 空段落处理

默认配置下：

- 空段落会被跳过

对应配置项是：

- `include_empty_paragraphs = false`

### 6.4 段落和标题块的结构

Word 标题和正文段落块通常包含：

- `block_id=<hash>-p-<paragraph_index>`
- `location.paragraph_index`
- `section_path`

其中：

- 标题块的 `section_path` 会包含标题自身
- 普通段落块会继承当时最新的标题路径

### 6.5 表格行块的结构

Word 表格当前按“行”输出：

- 每个非空表格行一个 `table_row`
- `text` 为该行所有非空单元格文本用 ` | ` 拼接
- `location.row_index` 记录行号
- `metadata.table_index` 记录表序号
- `metadata.cells` 保留该行单元格值
- `metadata.row_header / column_headers / header_rows` 提供表头上下文
- 如果单元格里有图片证明，`metadata.proof_refs` 会保留引用

### 6.6 一个很重要的实现细节

当前 `DocxParser` 已经按 Word 原始文档流顺序遍历顶层 paragraph 和 table：

- 表格行块会按原始出现顺序插入 `blocks`
- 表格块和上文段落的邻接关系会保留下来
- 表格行的 `section_path` 取表格出现时的章节上下文，而不是文档末尾最后一次看到的标题

### 6.7 `markdown_snapshot` 和 `doc_date`

Word 的调试视图当前这样生成：

- 标题写成 Markdown 标题
- 正文段落写成普通文本
- 表格行写成 `| 行文本 |`

`doc_date` 当前只做了一次非常轻量的正则识别：

- 只在前 50 个 block 的文本里找 `20xx年x月x日`

没找到就保持 `None`。

---

## 7. Excel 当前是怎么被解析的

### 7.1 后端分流

Excel 解析器会按扩展名选择具体后端：

- `.xlsx / .xlsm` -> `openpyxl`
- `.xls` -> `xlrd`
- `.xlsb` -> `pyxlsb`

### 7.2 块类型

Excel 当前会产出两类块：

- `sheet`
- `table_row`

### 7.3 `sheet` 块

每个工作表先生成一个 `sheet` 块，包含：

- `block_type=sheet`
- `text=sheet名称`
- `section_path=[sheet名称]`
- `location.sheet_name=sheet名称`

它的作用更像“分区锚点”，不是业务事实本身。

### 7.4 `table_row` 块

每个非空行会生成一个 `table_row` 块，包含：

- `text`
- `section_path=[sheet名称]`
- `location.sheet_name`
- `location.row_index`
- `metadata.cells`
- `metadata.row_header`
- `metadata.column_headers`
- `metadata.header_rows`

如果该行锚定了图片证明，还会额外带：

- `metadata.proof_refs`

`text` 的构造方式是：

- 把本行保留下来的非空单元格写成 `坐标=值`
- 再用 ` | ` 拼起来

### 7.5 不同 Excel 后端的坐标格式

这里要补一个容易被忽略的细节：

- `.xlsx / .xlsm` 使用 A1 坐标，例如 `D4=xxx`
- `.xls / .xlsb` 当前使用 R1C1 风格，例如 `R4C4=xxx`

所以 `metadata.cells` 和 `text` 的坐标风格，不是所有 Excel 格式都完全一样。

### 7.6 行数和单元格数限制

Excel 解析器仍然保留两个可选配置项：

- `max_rows_per_sheet`
- `max_non_empty_cells_per_row`

但当前项目默认配置已经改成“不截断”：

- `max_rows_per_sheet = null`
- `max_non_empty_cells_per_row = null`

也就是说，默认情况下整张表和整行非空单元格都会进入 `DocumentIR`。

只有显式在配置里设了限制值时，才会触发截断。

### 7.7 `markdown_snapshot`

Excel 的调试视图当前会统一记录：

- sheet 标题
- 行文本

但它仍然只是调试视图，不应替代结构化元数据。

---

## 8. 这一步产物给后面怎么用

### 8.1 给事实抽取用

- `fact_builder` 直接消费 `DocumentIR.full_text()` 和 `blocks`
- 它不再区分原始文件是 Word 还是 Excel

### 8.2 给证据回溯用

- `block_id + location` 提供了最基础的位置锚点
- `section_path` 提供了轻量上下文

要注意：

- `DocumentIR` 已经携带了 Excel 的 `sheet_name` 和 `row_index`
- 当前步骤三的 `EvidenceLocator` 已经会回填这些位置字段
- 如果 block 自己带了 `proof_refs`，这些证明引用也可以继续往 evidence 传递

### 8.3 给调试和排错用

- `markdown_snapshot` 便于快速人工浏览
- `parse_trace.parser_name` 能说明走的是哪个解析器后端
- `parse_trace.warnings` 可记录轻量异常

---

## 9. 当前边界与已知限制

当前 `DocumentIR` 是“能用版”，不是“复杂版”。

已知边界包括：

- 没有按 token 或语义长度做更细粒度切块
- 没有把每个单元格提升为独立 block
- 没有版面坐标、页码、bbox 等布局信息
- 没有 OCR
- 没有 OLE/嵌入附件解包
- 图片当前只保留证明引用，不做正文识别
- Excel 只有在显式配置了限制值时才会截断

一句话：

- 当前步骤二解决的是“统一表示”，不是“完整还原文档全部结构”。

---

## 10. 与步骤一、步骤三的衔接

- 步骤一（扫描）解决“处理哪些文件”
- 步骤二（DocumentIR）解决“统一怎么表示内容”
- 步骤三（事实抽取）解决“从这些统一块里抽什么字段和值”

最重要的交接物有三个：

- `blocks`
- `full_text()`
- `location / section_path`

---

## 11. 代码对应位置

- 统一模型定义：`src/datacenter_rag/document_ir/models.py`
- Word 解析器：`src/datacenter_rag/parsers/docx.py`
- Excel 解析器：`src/datacenter_rag/parsers/excel.py`
- 解析器分发入口：`src/datacenter_rag/parsers/factory.py`
- 解析相关配置：`src/datacenter_rag/config.py`

---

## 12. 基于当前项目现实的进一步设计判断

这一节不是“当前代码已经做到的事情”，而是结合当前项目资料规模和使用方式，对步骤二下一轮调整方向的判断。

### 12.1 Word 中表格与正文顺序

这一点已经按当前设计修正：

- Word 解析现在按原始文档流顺序输出 block
- 表格行块与段落块保持交错关系
- 表格行的 `section_path` 以表格出现时的上下文为准

### 12.2 `doc_date` 可以保留，但不应成为一期主依赖

这个判断我部分认同你的看法。

当前项目里，一份知识文档通常不会高频迭代，所以：

- `doc_date` 不是事实抽取能否成立的关键字段
- 它也不应该成为一期冲突消解的强依赖

但保留它仍然有一点价值：

- 当两份材料有冲突时，可作为弱参考
- 做人工排查时，能帮助判断资料新旧
- 后面如果引入版本管理或多来源比对，不需要再回头补字段

所以更合适的定位是：

- `doc_date` 保留为可选元数据
- 一期不把它设计成核心逻辑前提

### 12.3 Excel 的行数和单元格数截断

这一点也已经按当前判断调整：

- 默认配置不再截断
- 限制参数仍然保留，但变成显式兜底开关
- 正常知识库资料会优先完整进入 `DocumentIR`

### 12.4 表格行的表头上下文

这一点已经落实成当前实现的一部分：

- `table_row` 不再只保留 `cells`
- 解析器会尽量补上 `row_header / column_headers / header_rows`
- 这套能力当前对 Word 表格和 Excel 表格都生效

要注意：

- 当前表头推断还是轻量启发式，不是完整表格理解模型
- 但已经比“只留这一行的裸值”更适合后续事实抽取

### 12.5 OCR 与图片证明

这一点当前也已经按“先保留证明引用、不做 OCR”的方向落地：

- 解析器会尽量把图片挂到相关 block 的 `metadata.proof_refs`
- Word 段落、Word 表格行、Excel 行都可以保留这类证明引用
- 当前不做图片正文识别

这更符合本项目“图片主要是证明材料”的实际使用方式。

### 12.6 `section_path` 的下一轮加强方向

如果步骤二之后要走“section 检索画像 + 多通道检索”这条路线，那么 `section_path` 的质量会变得更重要。

当前代码里的标题识别仍然偏保守，主要看样式名：

- 包含 `heading`
- 或以 `标题` 开头

这对标准 Office 文档还行，但对当前知识库里的 WPS/人工整理文档并不够。

下一轮更合理的方向是：

- 样式名只当弱信号，不再当唯一依据
- 标题编号样式作为强信号之一，例如 `一、`、`1、`、`（1）`
- 同时结合段落长度、标点形态、是否像完整叙述句来过滤误判
- 标题层级顺序只作为校验信号，不强行假设 `一` 后面一定接 `1`

这里尤其要注意：

- 不能只靠前缀匹配，因为像“`三、四层机房采用空调下送风方式`”这种正文句子会误伤
- 也不能只靠样式名，因为很多真实标题并不挂在 `Heading/标题` 样式上

所以更合适的判断是：

- 先用轻量规则做候选标题识别
- 再用多特征打分或小模型判别做二次确认

也就是说，步骤二里的“章节切分”可以保留工程化启发式，但不应该继续停留在单一规则。
