from __future__ import annotations

from hashlib import md5

from datacenter_rag.document_ir.models import DocumentBlock, DocumentIR
from datacenter_rag.section_ner_string.models import SectionHierarchy, SectionNode


def _make_section_id(document_id: str, section_path: list[str]) -> str:
    section_key = " > ".join(section_path) if section_path else "__document_root__"
    return md5(f"{document_id}:{section_key}".encode("utf-8")).hexdigest()[:16]


def _determine_source_kind(blocks: list[DocumentBlock], section_path: list[str]) -> str:
    if not section_path:
        return "document_root"
    if not blocks:
        return "synthetic_section"
    first_block = blocks[0]
    if first_block.block_type.value == "sheet":
        return "sheet"
    if first_block.block_type.value == "heading":
        return "heading_section"
    return "content_section"


def build_section_hierarchy(document: DocumentIR) -> SectionHierarchy:
    direct_blocks_by_path: dict[tuple[str, ...], list[DocumentBlock]] = {}
    order_by_path: dict[tuple[str, ...], int] = {tuple(): -1}
    all_paths: set[tuple[str, ...]] = {tuple()}

    for order_index, block in enumerate(document.blocks):
        path_tuple = tuple(block.section_path)
        direct_blocks_by_path.setdefault(path_tuple, []).append(block)
        order_by_path.setdefault(path_tuple, order_index)
        all_paths.add(path_tuple)
        for depth in range(1, len(path_tuple)):
            prefix = path_tuple[:depth]
            all_paths.add(prefix)
            order_by_path.setdefault(prefix, order_index)

    nodes_by_path: dict[tuple[str, ...], SectionNode] = {}
    for path_tuple in sorted(all_paths, key=lambda item: (len(item), order_by_path.get(item, 10**9), item)):
        section_path = list(path_tuple)
        parent_path = path_tuple[:-1] if path_tuple else None
        direct_blocks = direct_blocks_by_path.get(path_tuple, [])
        section_id = _resolve_section_id(
            document=document,
            section_path=section_path,
            direct_blocks=direct_blocks,
        )
        parent_section_id = (
            nodes_by_path[parent_path].section_id if parent_path is not None and parent_path in nodes_by_path else None
        )
        title = section_path[-1] if section_path else document.file_name
        nodes_by_path[path_tuple] = SectionNode(
            section_id=section_id,
            title=title,
            section_path=section_path,
            level=len(section_path),
            parent_section_id=parent_section_id,
            source_kind=_determine_source_kind(direct_blocks, section_path),
            order_index=order_by_path.get(path_tuple, 10**9),
            direct_blocks=direct_blocks,
        )

    nodes_by_id = {node.section_id: node for node in nodes_by_path.values()}
    for path_tuple, node in nodes_by_path.items():
        if not path_tuple:
            continue
        parent_node = nodes_by_path[path_tuple[:-1]]
        parent_node.child_section_ids.append(node.section_id)

    for node in nodes_by_id.values():
        node.child_section_ids.sort(key=lambda child_id: nodes_by_id[child_id].order_index)

    ordered_nodes = sorted(
        nodes_by_id.values(),
        key=lambda node: (-node.level, node.order_index, node.section_path),
    )
    return SectionHierarchy(
        document_id=document.document_id,
        root_section_id=nodes_by_path[tuple()].section_id,
        nodes_by_id=nodes_by_id,
        ordered_section_ids=[node.section_id for node in ordered_nodes],
    )


def _resolve_section_id(
    *,
    document: DocumentIR,
    section_path: list[str],
    direct_blocks: list[DocumentBlock],
) -> str:
    for block in direct_blocks:
        if block.section_id:
            return block.section_id
    return _make_section_id(document.document_id, section_path)
