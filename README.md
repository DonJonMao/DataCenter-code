# DataCenter RAG

面向中国移动数据中心工勘单自动填写场景的工程化 RAG 项目脚手架。

当前这版先把项目的可开发骨架搭起来，重点覆盖：

- 多来源资料接入与扫描
- `docx / xlsx` 原生解析
- 统一 `DocumentIR`
- 实体树 / slot 策略 / 术语表种子加载
- 规则优先的事实抽取骨架
- 表单字段识别与 slot 映射
- 检索、字段填写、JSON Patch 生成
- Excel 回写与 sidecar 审计输出
- `FastAPI` 接口
- `Typer` CLI
- 可对接 `vLLM` 的 `LLM / Embedding / Reranker` 接口抽象

## 目录说明

```text
DataCenter/
  docs/                         设计与知识资产文档
  知识数据/                     原始知识库样例
  工勘单/                       原始工勘模板样例
  configs/                      开发 / 生产配置
  data/
    seeds/                      实体树 / slot / glossary 种子 YAML
    normalized/                 规范化中间产物
    exports/                    回写结果和 sidecar JSON
    artifacts/                  调试与运行工件
  src/datacenter_rag/           主代码
  scripts/                      便捷脚本
  tests/                        单测 / 集成测试
```

## 快速开始

### 1. 创建 conda 环境

```bash
cd /mnt/nvme/projects/DataCenter
conda env create -f environment.yml
conda activate datacenter-rag
```

### 2. 查看工程是否正常

```bash
pytest
```

### 3. CLI 示例

```bash
datacenter-rag scan
datacenter-rag parse /mnt/nvme/projects/DataCenter/知识数据/中国移动（陕西西安）数据中心机房情况说明介绍.docx
datacenter-rag ingest-corpus
datacenter-rag inspect-form /mnt/nvme/projects/DataCenter/工勘单/CDN机房工勘调研.xlsx
datacenter-rag build-facts /mnt/nvme/projects/DataCenter/知识数据/中国移动（陕西咸阳）数据中心机房情况说明介绍.docx
datacenter-rag fill-demo \
  --knowledge-path /mnt/nvme/projects/DataCenter/知识数据/中国移动（陕西咸阳）数据中心机房情况说明介绍.docx \
  --form-path /mnt/nvme/projects/DataCenter/工勘单/CDN机房工勘调研.xlsx
```

### 4. 启动 API

```bash
datacenter-rag-api
```

默认地址：`http://127.0.0.1:8010`

## 与 vLLM 对接

当前项目没有把模型绑定死，接口层已经预留三类 provider：

- `llm`
- `embedding`
- `reranker`

默认配置在：

- [development.yaml](/mnt/nvme/projects/DataCenter/configs/development.yaml)
- [production.yaml](/mnt/nvme/projects/DataCenter/configs/production.yaml)

你后续只需要把 `base_url / model / api_key / endpoint_path` 改成 vLLM 实际启动参数即可。

目前支持的调用方式：

- `LLM`: OpenAI-compatible `/chat/completions`
- `Embedding`: OpenAI-compatible `/embeddings`
- `Reranker`: 通用 HTTP JSON 接口，便于后续接本地服务

## 数据库与向量库

当前这版已经补了“开发可跑 + 生产可扩展”的双层设计：

- 开发默认：`SQLite`
- 正式建议：`PostgreSQL`
- 向量层第一优先建议：`pgvector`
- 后续如规模再上去：可以切到 `Milvus`

### 为什么现在不强依赖 Milvus

因为你这个项目当前阶段更像“高精度、强约束、字段级检索”系统，而不是“海量通用语义搜索平台”。

在当前阶段：

- 结构化事实优先于纯向量召回
- 文档规模还没有大到必须上 Milvus
- `PostgreSQL + pgvector` 足够覆盖第一阶段需求
- 工程复杂度也会比单独拉一套 Milvus 低很多

所以现在的推荐路线是：

1. 先用 `SQLite` 把代码跑通
2. 再切 `PostgreSQL`
3. 向量检索优先接 `pgvector`
4. 只有在语料规模、并发量、召回复杂度都明显上来后，再评估 `Milvus`

### 当前配置位置

- 数据库配置：[development.yaml](/mnt/nvme/projects/DataCenter/configs/development.yaml)
- 向量库配置：[development.yaml](/mnt/nvme/projects/DataCenter/configs/development.yaml)

### 当前命令

```bash
datacenter-rag init-db
datacenter-rag db-status
```

### 非 Docker 启动本地 PostgreSQL

如果服务器不能用 Docker，可以直接走本地二进制：

```bash
conda install -n datacenter-rag -c conda-forge -y postgresql
bash /mnt/nvme/projects/DataCenter/scripts/start_local_postgres.sh
```

停止命令：

```bash
bash /mnt/nvme/projects/DataCenter/scripts/stop_local_postgres.sh
```

## 当前实现边界

这版是“可直接开始开发”的骨架，不是假目录，但也不是完整业务版。

当前已经做了：

- 真正可跑的 `docx / xlsx` 解析器
- 可加载的种子知识资产
- 若干高价值字段的规则抽取
- 可跑的表单识别、slot 映射和最小填表链路

当前还故意留成接口的部分：

- PostgreSQL / pgvector 正式存储层
- 真正的向量召回与 rerank
- LLM 驱动的复杂结构化抽取
- 全量规则库与冲突消解策略
- UI / 标注平台 / 持续评测流水线

## 推荐开发顺序

1. 先用当前脚手架打通 `scan -> parse -> build-facts -> inspect-form -> fill-demo`
2. 再补 `slot` 规则、实体映射、冲突校验
3. 然后接你自己的 vLLM 推理服务
4. 最后再接数据库、向量库和评测流水线

## 需要你补充的业务知识

统一清单见：

- [KNOWLEDGE_SUPPLEMENT_GUIDE.md](/mnt/nvme/projects/DataCenter/docs/KNOWLEDGE_SUPPLEMENT_GUIDE.md)
