GOODS = ("raw", "fuel", "metal", "food")

SHORTAGE_PENALTY = 15
UNMET_PENALTY_SCALE = 300.0
UNMET_PENALTY_CAP = 10
SURPLUS_BONUS = 2
HEALTHY_THRESHOLD = 70
STRAINED_THRESHOLD = 40
STREAK_SCORE_BONUS = 1


def node_health(world, snap, node_id) -> int:
    node = world.nodes[node_id]
    health = 100.0
    for good in GOODS:
        key = (node_id, good)
        if key in snap["shortages"]:
            health -= SHORTAGE_PENALTY
            unmet_frac = snap["unmet"].get(key, 0.0) / node.storage_cap
            health -= min(UNMET_PENALTY_CAP, unmet_frac * UNMET_PENALTY_SCALE)
        elif key in snap["surpluses"]:
            health += SURPLUS_BONUS
    return round(max(0.0, min(100.0, health)))


def crisis_level(health: int) -> str:
    if health >= HEALTHY_THRESHOLD:
        return "healthy"
    if health >= STRAINED_THRESHOLD:
        return "strained"
    return "crisis"


def update_score(state, world, snap, node_id) -> int:
    health = node_health(world, snap, node_id)
    shortage_here = any(n == node_id for (n, g) in snap["shortages"])
    if shortage_here:
        state.streak = 0
    else:
        state.streak += 1
        state.best_streak = max(state.best_streak, state.streak)
    state.score += round(health / 10) + (STREAK_SCORE_BONUS if not shortage_here else 0)
    return health
