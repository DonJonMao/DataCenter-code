from __future__ import annotations

import json
from pathlib import Path

import typer

from datacenter_rag.api.app import run as run_api
from datacenter_rag.bootstrap import build_container, build_runtime_knowledge_base
from datacenter_rag.evaluation.workbook_compare import compare_workbooks
from datacenter_rag.export_audit.exporter import Exporter
from datacenter_rag.filling_engine.engine import FillContext, FillingEngine
from datacenter_rag.form_understanding.parser import FormInspector
from datacenter_rag.ingestion.scanner import scan_paths
from datacenter_rag.knowledge_base_build.builder import KnowledgeBaseBuildPipeline
from datacenter_rag.retrieval.embeddings import EmbeddingService
from datacenter_rag.section_ner_string.builder import SectionNERStringPipeline
from datacenter_rag.utils.logging import configure_logging

app = typer.Typer(add_completion=False, no_args_is_help=True)


def _echo_json(payload: object) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def _resolve_config(ctx: typer.Context, local_config: str | None) -> str | None:
    if local_config:
        return local_config
    if ctx.obj and isinstance(ctx.obj, dict):
        return ctx.obj.get("config")
    return None


def _write_fill_outputs(container, exporter: Exporter, form_path: str, fill_run, *, suffix: str = "") -> None:
    form_name = Path(form_path).stem
    output_excel = container.settings.paths.exports_dir / f"{form_name}.autofill{suffix}.xlsx"
    output_json = container.settings.paths.exports_dir / f"{form_name}.autofill{suffix}.json"
    exporter.apply_patches(form_path, fill_run, output_excel)
    exporter.write_sidecar_json(fill_run, output_json)


@app.callback()
def callback(ctx: typer.Context, config: str | None = typer.Option(None, "--config")) -> None:
    ctx.obj = {"config": config}
    container = build_container(config)
    configure_logging(container.settings.app.log_level)


@app.command("scan")
def scan(ctx: typer.Context, config: str | None = typer.Option(None, "--config")) -> None:
    container = build_container(_resolve_config(ctx, config))
    documents = scan_paths(
        [container.settings.paths.knowledge_base_dir, container.settings.paths.forms_dir]
    )
    _echo_json([item.model_dump() for item in documents])


@app.command("parse")
def parse(
    ctx: typer.Context,
    path: str = typer.Argument(..., help="Path to a Word or Excel document."),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    container = build_container(_resolve_config(ctx, config))
    document = container.parser_factory.parse(path)
    _echo_json(document.model_dump(mode="json"))


@app.command("build-facts")
def build_facts(
    ctx: typer.Context,
    path: str = typer.Argument(..., help="Path to a knowledge document."),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    container = build_container(_resolve_config(ctx, config))
    document = container.parser_factory.parse(path)
    bundle = container.fact_builder.build(document)
    _echo_json(bundle.model_dump(mode="json"))


@app.command("ingest-corpus")
def ingest_corpus(
    ctx: typer.Context,
    path: list[str] = typer.Option(None, "--path"),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    container = build_container(_resolve_config(ctx, config))
    build_runtime_knowledge_base(
        container,
        path if path else [container.settings.paths.knowledge_base_dir],
    )
    _echo_json(
        {
            "database_backend": container.settings.database.backend,
            "database_url": container.settings.database.url,
            "stats": container.repository.stats(),
        }
    )


@app.command("inspect-form")
def inspect_form(
    ctx: typer.Context,
    path: str = typer.Argument(..., help="Path to an Excel form."),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    container = build_container(_resolve_config(ctx, config))
    inspector = FormInspector()
    template = inspector.inspect(path)
    mapped = container.slot_mapper.map_template(template)
    _echo_json(mapped.model_dump(mode="json"))


@app.command("fill-demo")
def fill_demo(
    ctx: typer.Context,
    form_path: str = typer.Option(..., "--form-path"),
    knowledge_path: list[str] = typer.Option(..., "--knowledge-path"),
    entity_id: str | None = typer.Option(None, "--entity-id"),
    write_output: bool = typer.Option(True, "--write-output/--no-write-output"),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    container = build_container(_resolve_config(ctx, config))
    inspector = FormInspector()
    exporter = Exporter()
    runtime_kb = build_runtime_knowledge_base(container, knowledge_path)
    template = container.slot_mapper.map_template(inspector.inspect(form_path))
    engine = FillingEngine(
        runtime_kb,
        container.validator,
        container.settings,
        llm_client=container.model_gateway.llm if container.settings.providers.llm.enabled else None,
    )
    fill_run = engine.fill_template(template, FillContext(entity_id=entity_id))
    container.repository.upsert_fill_run(fill_run)
    if write_output:
        _write_fill_outputs(container, exporter, form_path, fill_run)
    _echo_json(fill_run.model_dump(mode="json"))


@app.command("fill-demo-v2")
def fill_demo_v2(
    ctx: typer.Context,
    form_path: str = typer.Option(..., "--form-path"),
    knowledge_path: list[str] = typer.Option(..., "--knowledge-path"),
    entity_id: str | None = typer.Option(None, "--entity-id"),
    write_output: bool = typer.Option(True, "--write-output/--no-write-output"),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    container = build_container(_resolve_config(ctx, config))
    inspector = FormInspector()
    exporter = Exporter()
    runtime_kb = build_runtime_knowledge_base(container, knowledge_path)
    template = inspector.inspect(form_path)
    engine = FillingEngine(
        runtime_kb,
        container.validator,
        container.settings,
        llm_client=container.model_gateway.llm if container.settings.providers.llm.enabled else None,
    )
    fill_run = engine.fill_template_v2(template, FillContext(entity_id=entity_id))
    container.repository.upsert_fill_run(fill_run)
    if write_output:
        _write_fill_outputs(container, exporter, form_path, fill_run, suffix='.v2')
    _echo_json(fill_run.model_dump(mode="json"))


@app.command("compare-fill-results")
def compare_fill_results(
    template_form_path: str = typer.Option(..., "--template-form-path"),
    predicted_form_path: str = typer.Option(..., "--predicted-form-path"),
    answer_form_path: str = typer.Option(..., "--answer-form-path"),
) -> None:
    report = compare_workbooks(
        template_form_path=template_form_path,
        predicted_form_path=predicted_form_path,
        answer_form_path=answer_form_path,
    )
    _echo_json(report.model_dump(mode="json"))


@app.command("build-section-ner-string")
def build_section_ner_string(
    ctx: typer.Context,
    path: list[str] = typer.Option(None, "--path", help="Document file or directory path."),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Output directory for JSON artifacts."),
    force: bool = typer.Option(False, "--force", help="Rebuild and ignore cached artifacts."),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    container = build_container(_resolve_config(ctx, config))
    if not container.settings.providers.llm.enabled:
        raise typer.BadParameter("LLM provider must be enabled to build section ner strings.")

    target_paths = path or [str(container.settings.paths.knowledge_base_dir)]
    pipeline = SectionNERStringPipeline(
        parser_factory=container.parser_factory,
        llm_client=container.model_gateway.llm,
        llm_model=container.settings.providers.llm.model,
        output_dir=output_dir or (container.settings.paths.artifacts_dir / "section_ner_string"),
    )
    _echo_json(pipeline.build_paths(target_paths, force=force))


@app.command("build-knowledge-bases")
def build_knowledge_bases(
    ctx: typer.Context,
    path: list[str] = typer.Option(None, "--path", help="Knowledge document file or directory path."),
    output_dir: str | None = typer.Option(None, "--output-dir", help="Output directory for manifests and vectors."),
    force: bool = typer.Option(False, "--force", help="Rebuild section artifacts from scratch."),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    container = build_container(_resolve_config(ctx, config))
    if not container.settings.providers.llm.enabled:
        raise typer.BadParameter("LLM provider must be enabled to build knowledge bases.")
    if not container.settings.providers.embedding.enabled:
        raise typer.BadParameter("Embedding provider must be enabled to build knowledge bases.")

    target_paths = path or [str(container.settings.paths.knowledge_base_dir)]
    pipeline = KnowledgeBaseBuildPipeline(
        parser_factory=container.parser_factory,
        llm_client=container.model_gateway.llm,
        llm_model=container.settings.providers.llm.model,
        embed_texts=EmbeddingService(
            container.model_gateway.embedding,
            fallback_dim=container.settings.vector_store.dim,
        ).embed,
        knowledge_root=container.settings.paths.knowledge_base_dir,
        output_dir=output_dir or (container.settings.paths.artifacts_dir / "knowledge_bases"),
    )
    _echo_json(pipeline.build_paths(target_paths, force=force).model_dump(mode="json"))


@app.command("init-db")
def init_db(ctx: typer.Context, config: str | None = typer.Option(None, "--config")) -> None:
    container = build_container(_resolve_config(ctx, config))
    container.db.init_db()
    _echo_json(
        {
            "database_backend": container.settings.database.backend,
            "database_url": container.settings.database.url,
            "stats": container.repository.stats(),
        }
    )


@app.command("db-status")
def db_status(ctx: typer.Context, config: str | None = typer.Option(None, "--config")) -> None:
    container = build_container(_resolve_config(ctx, config))
    _echo_json(
        {
            "database_backend": container.settings.database.backend,
            "database_url": container.settings.database.url,
            "stats": container.repository.stats(),
        }
    )


@app.command("serve-api")
def serve_api() -> None:
    run_api()


def main() -> None:
    app()

if __name__ == "__main__":
    main()
