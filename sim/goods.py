RAW, FUEL, METAL, FOOD = "raw", "fuel", "metal", "food"

RECIPES = {
    "mine": {"inputs": {}, "output": RAW, "base_output": 100},
    "refinery": {"inputs": {RAW: 1.2}, "output": FUEL, "base_output": 50},
    "metallurgy": {"inputs": {RAW: 1.2, FUEL: 0.4}, "output": METAL, "base_output": 10},
    "farm": {"inputs": {FUEL: 0.25}, "output": FOOD, "base_output": 120},
}

ENTERPRISE_FUEL_UPKEEP = 1.0  # fuel/tick, any kind, deducted before recipe inputs
FOOD_PER_CAPITA = 0.02  # food/tick per resident
STATE_METAL_UPKEEP = 40.0  # metal/tick per capital
TRANSPORT_FUEL_PER_UNIT_TICK = 0.15  # fuel per (unit shipped x transit_time) - M3: raised from
# 0.05 so distance is felt (M0 baseline: ~18.6% of fuel already went to transport at 0.05)
SURPLUS_THRESHOLD_FRACTION = 0.35  # exportable surplus = storage > 35% of cap
