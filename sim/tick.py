from sim.front import apply_front_effects, update_front_line
from sim.goods import (
    ENTERPRISE_FUEL_UPKEEP,
    FOOD,
    FOOD_PER_CAPITA,
    FUEL,
    METAL,
    RAW,
    RECIPES,
    STATE_METAL_UPKEEP,
    SURPLUS_THRESHOLD_FRACTION,
)
from sim.logistics import dispatch_logistics
from sim.policy import PlayerPolicy, ordered_enterprise_ids
from sim.world import World

GOODS = (RAW, FUEL, METAL, FOOD)
EPS = 1e-9
NEAR_FULL_FRACTION = 0.95


def advance_tick(world: World, policy: PlayerPolicy | None = None) -> dict:
    world.tick += 1
    advance_cargo(world)

    front_unmet = apply_front_effects(world)

    unmet, fuel_spent_production = run_production(world, policy)
    for key, amount in front_unmet.items():
        unmet[key] = unmet.get(key, 0.0) + amount
    for key, amount in run_consumption(world).items():
        unmet[key] = unmet.get(key, 0.0) + amount

    shortages, surpluses = assess(world, unmet)
    dispatches = dispatch_logistics(world, shortages, surpluses, unmet, policy)
    fuel_spent_transport = sum(d["transport_cost"] for d in dispatches)

    # M6: geometry used by *this* tick's apply_front_effects/dispatch is the
    # pre-shift geometry - a shift discovered from this tick's shortages only
    # takes effect starting next tick. Keeps ordering unambiguous.
    front_shift = update_front_line(world, shortages)

    return record_metrics(
        world,
        shortages,
        surpluses,
        unmet,
        dispatches,
        fuel_spent_production,
        fuel_spent_transport,
        front_shift,
    )


def advance_cargo(world: World) -> None:
    arrived_ids = []
    for cargo in world.cargo.values():
        cargo.ticks_remaining -= 1
        if cargo.ticks_remaining <= 0:
            arrived_ids.append(cargo.id)

    for cargo_id in arrived_ids:
        cargo = world.cargo.pop(cargo_id)
        dest = world.nodes[cargo.destination]
        capacity_left = max(0.0, dest.storage_cap - dest.storage[cargo.good])
        delivered = min(cargo.qty, capacity_left)
        dest.storage[cargo.good] += delivered
        # qty - delivered (if any) is discarded: overflow beyond cap.
        # Should be rare if logistics checked headroom before dispatch.


def run_production(
    world: World, policy: PlayerPolicy | None = None
) -> tuple[dict[tuple[int, str], float], float]:
    unmet: dict[tuple[int, str], float] = {}
    fuel_spent = 0.0

    for node in world.nodes.values():
        ent_ids = node.enterprise_ids
        if policy is not None and policy.node_id == node.id and policy.enterprise_priority:
            ent_ids = ordered_enterprise_ids(node.enterprise_ids, policy.enterprise_priority)

        for ent_id in ent_ids:
            ent = world.enterprises[ent_id]
            recipe = RECIPES[ent.kind]

            if node.storage[FUEL] < ENTERPRISE_FUEL_UPKEEP:
                shortfall = ENTERPRISE_FUEL_UPKEEP - node.storage[FUEL]
                key = (node.id, FUEL)
                unmet[key] = unmet.get(key, 0.0) + shortfall
                continue  # can't even afford upkeep - idle this tick

            node.storage[FUEL] -= ENTERPRISE_FUEL_UPKEEP
            fuel_spent += ENTERPRISE_FUEL_UPKEEP

            scale = 1.0
            for good, ratio in recipe["inputs"].items():
                required = ratio * ent.capacity
                if required > 0:
                    scale = min(scale, node.storage[good] / required)
            scale = max(0.0, min(1.0, scale))

            for good, ratio in recipe["inputs"].items():
                required_at_full = ratio * ent.capacity
                required_at_scale = required_at_full * scale
                node.storage[good] -= required_at_scale
                if good == FUEL:
                    fuel_spent += required_at_scale
                shortfall = required_at_full - required_at_scale
                if shortfall > EPS:
                    key = (node.id, good)
                    unmet[key] = unmet.get(key, 0.0) + shortfall

            output_good = recipe["output"]
            produced = ent.capacity * scale
            node.storage[output_good] = min(
                node.storage_cap, node.storage[output_good] + produced
            )

    return unmet, fuel_spent


def run_consumption(world: World) -> dict[tuple[int, str], float]:
    unmet: dict[tuple[int, str], float] = {}

    for node in world.nodes.values():
        need = node.population * FOOD_PER_CAPITA
        consumed = min(need, node.storage[FOOD])
        node.storage[FOOD] -= consumed
        if need - consumed > EPS:
            unmet[(node.id, FOOD)] = need - consumed

    for state in world.states.values():
        capital = world.nodes[state.capital_node]
        consumed = min(STATE_METAL_UPKEEP, capital.storage[METAL])
        capital.storage[METAL] -= consumed
        shortfall = STATE_METAL_UPKEEP - consumed
        if shortfall > EPS:
            key = (capital.id, METAL)
            unmet[key] = unmet.get(key, 0.0) + shortfall

    return unmet


def assess(
    world: World, unmet: dict[tuple[int, str], float]
) -> tuple[set[tuple[int, str]], set[tuple[int, str]]]:
    shortages = set(unmet.keys())
    surpluses = set()
    for node in world.nodes.values():
        for good in GOODS:
            key = (node.id, good)
            if key in shortages:
                continue
            if node.storage[good] > SURPLUS_THRESHOLD_FRACTION * node.storage_cap:
                surpluses.add(key)
    return shortages, surpluses


def record_metrics(
    world: World,
    shortages: set[tuple[int, str]],
    surpluses: set[tuple[int, str]],
    unmet: dict[tuple[int, str], float],
    dispatches: list[dict],
    fuel_spent_production: float,
    fuel_spent_transport: float,
    front_shift: dict | None = None,
) -> dict:
    storage_totals = {good: 0.0 for good in GOODS}
    storage_by_state = {state_id: {good: 0.0 for good in GOODS} for state_id in world.states}
    near_full_count = 0

    for node in world.nodes.values():
        for good in GOODS:
            qty = node.storage[good]
            storage_totals[good] += qty
            if node.state_id is not None:
                storage_by_state[node.state_id][good] += qty
            if qty >= NEAR_FULL_FRACTION * node.storage_cap:
                near_full_count += 1

    return {
        "tick": world.tick,
        "storage_totals": storage_totals,
        "storage_by_state": storage_by_state,
        "shortages": shortages,
        "surpluses": surpluses,
        "unmet": unmet,
        "cargo_in_transit": len(world.cargo),
        "near_full_count": near_full_count,
        "dispatches": dispatches,
        "fuel_spent_production": fuel_spent_production,
        "fuel_spent_transport": fuel_spent_transport,
        "front_shift": front_shift,
    }
