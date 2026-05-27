from pathlib import Path

from datacenter_rag.bootstrap import _resolve_runtime_knowledge_paths


def test_resolve_runtime_knowledge_paths_includes_shared_root_files_for_scoped_datacenter(tmp_path):
    knowledge_root = tmp_path / "知识数据"
    scoped_dir = knowledge_root / "西咸"
    scoped_dir.mkdir(parents=True)

    shared_file = knowledge_root / "陕西移动IDC对外服务知识库.xlsx"
    shared_file.write_text("shared", encoding="utf-8")
    scoped_file = scoped_dir / "西咸数据中心1号楼维护能力知识库.xlsx"
    scoped_file.write_text("scoped", encoding="utf-8")

    resolved = _resolve_runtime_knowledge_paths(knowledge_root, [scoped_dir])

    assert resolved == [scoped_dir, shared_file]


def test_resolve_runtime_knowledge_paths_keeps_external_inputs_unchanged(tmp_path):
    knowledge_root = tmp_path / "知识数据"
    knowledge_root.mkdir()
    shared_file = knowledge_root / "陕西移动IDC对外服务知识库.xlsx"
    shared_file.write_text("shared", encoding="utf-8")

    external_file = tmp_path / "external.docx"
    external_file.write_text("external", encoding="utf-8")

    resolved = _resolve_runtime_knowledge_paths(knowledge_root, [external_file])

    assert resolved == [external_file]


def test_resolve_runtime_knowledge_paths_prefers_root_when_whole_kb_is_requested(tmp_path):
    knowledge_root = tmp_path / "知识数据"
    knowledge_root.mkdir()
    shared_file = knowledge_root / "陕西移动IDC对外服务知识库.xlsx"
    shared_file.write_text("shared", encoding="utf-8")

    resolved = _resolve_runtime_knowledge_paths(Path(knowledge_root), [knowledge_root])

    assert resolved == [knowledge_root]
