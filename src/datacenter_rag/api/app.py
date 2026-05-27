from __future__ import annotations

from pathlib import Path

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, Field

from datacenter_rag.bootstrap import build_container, build_runtime_knowledge_base
from datacenter_rag.export_audit.exporter import Exporter
from datacenter_rag.filling_engine.engine import FillContext, FillingEngine
from datacenter_rag.form_understanding.parser import FormInspector
from datacenter_rag.ingestion.scanner import scan_paths
from datacenter_rag.utils.logging import configure_logging


class ScanRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)


class ParseRequest(BaseModel):
    path: str


class FillRequest(BaseModel):
    form_path: str
    knowledge_paths: list[str]
    output_path: str | None = None
    sidecar_path: str | None = None
    entity_id: str | None = None


def create_app() -> FastAPI:
    container = build_container()
    configure_logging(container.settings.app.log_level)
    inspector = FormInspector()
    exporter = Exporter()
    api = FastAPI(
        title="DataCenter RAG API",
        version="0.1.0",
        description="Engineering-first RAG scaffold for data center survey form autofill.",
    )

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "env": container.settings.app.env}

    @api.get("/db/status")
    def db_status() -> dict:
        return {
            "backend": container.settings.database.backend,
            "url": container.settings.database.url,
            "stats": container.repository.stats(),
            "vector_backend": container.settings.vector_store.backend,
        }

    @api.post("/scan")
    def scan(request: ScanRequest) -> list[dict]:
        paths = request.paths or [
            str(container.settings.paths.knowledge_base_dir),
            str(container.settings.paths.forms_dir),
        ]
        return [item.model_dump() for item in scan_paths(paths)]

    @api.post("/parse")
    def parse_document(request: ParseRequest) -> dict:
        return container.parser_factory.parse(request.path).model_dump(mode="json")

    @api.post("/inspect-form")
    def inspect_form(request: ParseRequest) -> dict:
        template = inspector.inspect(request.path)
        mapped = container.slot_mapper.map_template(template)
        return mapped.model_dump(mode="json")

    @api.post("/fill")
    def fill_form(request: FillRequest) -> dict:
        runtime_kb = build_runtime_knowledge_base(container, request.knowledge_paths)
        template = container.slot_mapper.map_template(inspector.inspect(request.form_path))
        engine = FillingEngine(
            runtime_kb,
            container.validator,
            container.settings,
            llm_client=container.model_gateway.llm if container.settings.providers.llm.enabled else None,
        )
        fill_run = engine.fill_template(template, FillContext(entity_id=request.entity_id))
        container.repository.upsert_fill_run(fill_run)
        output_path = request.output_path
        if output_path:
            exporter.apply_patches(request.form_path, fill_run, output_path)
        if request.sidecar_path:
            exporter.write_sidecar_json(fill_run, request.sidecar_path)
        return fill_run.model_dump(mode="json")

    return api


app = create_app()


def run() -> None:
    container = build_container()
    uvicorn.run(
        app,
        host=container.settings.app.host,
        port=container.settings.app.port,
    )
