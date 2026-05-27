from __future__ import annotations

from pathlib import Path

import pytest

from datacenter_rag.bootstrap import build_container


@pytest.fixture()
def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture()
def config_path(project_root: Path) -> Path:
    return project_root / "configs" / "development.yaml"


@pytest.fixture()
def container(config_path: Path):
    return build_container(config_path)


@pytest.fixture()
def sample_docx(project_root: Path) -> Path:
    return project_root / "知识数据" / "咸阳" / "中国移动（陕西咸阳）数据中心机房情况说明介绍.docx"


@pytest.fixture()
def sample_xlsx(project_root: Path) -> Path:
    return project_root / "知识数据" / "城东" / "城东数据中心维护能力知识库.xlsx"


@pytest.fixture()
def sample_form(project_root: Path) -> Path:
    return project_root / "工勘单" / "CDN机房工勘调研.xlsx"
