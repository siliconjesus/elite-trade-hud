# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 siliconjesus
"""Work out the next step of a trade loop from where the ship is and what it carries.

Nothing is stored between steps: the answer comes from the current station and the
hold, so the HUD can be restarted at any time without losing its place.
"""

LOW_CARGO = 0.1  # under 10% of capacity counts as empty


def next_step(route, docked_market_id, cargo, capacity):
    """Return dict(action, leg, target, note).

    action: BUY (docked where the next leg buys), SELL (docked where the carried
    commodity sells), FLY (go to target), MIXED (hold has something off-route).
    """
    legs = route["legs"]
    capacity = capacity or route.get("cargo") or 1
    carried = {leg["key"]: cargo.get(leg["key"], 0) for leg in legs}
    loaded = [(i, n) for i, (k, n) in enumerate(carried.items()) if n > 0]
    other = sum(cargo.values()) - sum(carried.values())

    if loaded:
        i, n = max(loaded, key=lambda x: x[1])
        leg = legs[i]
        if docked_market_id == leg["sell"]["market_id"]:
            return {"action": "SELL", "leg": i, "target": leg["sell"], "count": n, "note": ""}
        return {"action": "FLY", "leg": i, "target": leg["sell"], "count": n,
                "note": f"carrying {n} t {leg['commodity']}"}

    if other > LOW_CARGO * capacity:
        return {"action": "MIXED", "leg": None, "target": None, "count": other,
                "note": f"{other} t of other cargo in the hold: sell or jettison it first"}

    # Empty hold: buy at whichever leg starts here; else go to the nearest start.
    for i, leg in enumerate(legs):
        if docked_market_id == leg["buy"]["market_id"]:
            return {"action": "BUY", "leg": i, "target": leg["buy"], "count": capacity, "note": ""}
    return {"action": "FLY", "leg": 0, "target": legs[0]["buy"], "count": 0,
            "note": f"empty: start the loop at {legs[0]['buy']['station']}"}
