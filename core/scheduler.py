"""Dependency-aware subtask scheduling (topological waves).

Subtasks declare ``depends_on``. Ready nodes form a wave; waves run in order.
Independent siblings in the same wave may execute concurrently.
"""

from __future__ import annotations

from collections import defaultdict, deque

from core.schemas import Subtask


def schedule_waves(subtasks: list[Subtask]) -> list[list[Subtask]]:
    """Return topological waves; unknown deps are ignored (treated as satisfied)."""
    by_id = {st.id: st for st in subtasks}
    known = set(by_id)
    indeg: dict[str, int] = {st.id: 0 for st in subtasks}
    children: dict[str, list[str]] = defaultdict(list)

    for st in subtasks:
        deps = [d for d in st.depends_on if d in known]
        indeg[st.id] = len(deps)
        for d in deps:
            children[d].append(st.id)

    ready = deque(sid for sid, deg in indeg.items() if deg == 0)
    waves: list[list[Subtask]] = []
    seen: set[str] = set()

    while ready:
        wave_ids = list(ready)
        ready.clear()
        wave = [by_id[sid] for sid in wave_ids]
        waves.append(wave)
        seen.update(wave_ids)
        for sid in wave_ids:
            for child in children[sid]:
                indeg[child] -= 1
                if indeg[child] == 0:
                    ready.append(child)

    remaining = [st for st in subtasks if st.id not in seen]
    if remaining:
        waves.append(remaining)
    return waves


def flatten_schedule(subtasks: list[Subtask]) -> list[Subtask]:
    """Stable dependency-respecting order (wave-by-wave)."""
    return [st for wave in schedule_waves(subtasks) for st in wave]
