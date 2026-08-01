from dataclasses import dataclass, field


@dataclass
class PlayerPolicy:
    node_id: int
    hoard: set[str] = field(default_factory=set)
    rush: set[str] = field(default_factory=set)
    enterprise_priority: list[int] | None = None


def ordered_enterprise_ids(node_enterprise_ids: list[int], priority: list[int] | None) -> list[int]:
    if not priority:
        return node_enterprise_ids
    valid = set(node_enterprise_ids)
    ordered: list[int] = []
    seen: set[int] = set()
    for eid in priority:
        if eid in valid and eid not in seen:
            ordered.append(eid)
            seen.add(eid)
    ordered.extend(eid for eid in node_enterprise_ids if eid not in seen)
    return ordered
