from __future__ import annotations

from hashlib import md5
from pathlib import Path
import re

from datacenter_rag.knowledge_base_build.models import KnowledgeBucket


_BUILDING_RE = re.compile(r"(?P<building>\d+)号楼")


def resolve_knowledge_buckets(
    file_paths: list[str | Path],
    *,
    knowledge_root: str | Path,
) -> list[KnowledgeBucket]:
    root = Path(knowledge_root).expanduser().resolve(strict=False)
    normalized_paths = [Path(path).expanduser().resolve(strict=False) for path in file_paths]
    normalized_paths = sorted(dict.fromkeys(normalized_paths))

    global_paths: list[Path] = []
    by_site: dict[str, list[Path]] = {}
    for path in normalized_paths:
        try:
            relative_path = path.relative_to(root)
        except ValueError:
            continue
        if len(relative_path.parts) == 1:
            global_paths.append(path)
            continue
        site_name = relative_path.parts[0]
        by_site.setdefault(site_name, []).append(path)

    buckets: list[KnowledgeBucket] = []
    for site_name, site_paths in sorted(by_site.items()):
        building_docs: dict[str, list[Path]] = {}
        shared_site_docs: list[Path] = []
        for path in sorted(site_paths):
            building_name = detect_building_name(path)
            if building_name is None:
                shared_site_docs.append(path)
                continue
            building_docs.setdefault(building_name, []).append(path)

        if building_docs:
            for building_name, scoped_docs in sorted(building_docs.items(), key=lambda item: _building_sort_key(item[0])):
                kb_name = f"{site_name}-{building_name}"
                buckets.append(
                    KnowledgeBucket(
                        knowledge_base_id=_knowledge_base_id(kb_name),
                        knowledge_base_name=kb_name,
                        site_name=site_name,
                        building_name=building_name,
                        source_paths=[str(path) for path in sorted(scoped_docs)],
                        shared_paths=[str(path) for path in sorted(shared_site_docs)],
                        global_paths=[str(path) for path in sorted(global_paths)],
                    )
                )
            continue

        buckets.append(
            KnowledgeBucket(
                knowledge_base_id=_knowledge_base_id(site_name),
                knowledge_base_name=site_name,
                site_name=site_name,
                source_paths=[str(path) for path in sorted(site_paths)],
                global_paths=[str(path) for path in sorted(global_paths)],
            )
        )

    if not buckets and global_paths:
        buckets.append(
            KnowledgeBucket(
                knowledge_base_id=_knowledge_base_id("global"),
                knowledge_base_name="global",
                site_name="global",
                source_paths=[str(path) for path in sorted(global_paths)],
            )
        )
    return buckets


def detect_building_name(path: str | Path) -> str | None:
    match = _BUILDING_RE.search(Path(path).name)
    if match is None:
        return None
    return f"{match.group('building')}号楼"


def _building_sort_key(building_name: str) -> tuple[int, str]:
    match = _BUILDING_RE.search(building_name)
    if match is None:
        return (10**9, building_name)
    return (int(match.group("building")), building_name)


def _knowledge_base_id(name: str) -> str:
    return md5(name.encode("utf-8")).hexdigest()[:12]
