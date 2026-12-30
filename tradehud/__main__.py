# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 siliconjesus
"""elite-trade-hud: plan a two-station trade loop, then show the next step beside the game.

python3 -m tradehud plan [--radius 25] [--system NAME] [--cargo N] [--top 10] [--pick N]
python3 -m tradehud status          print the next step once (no window)
python3 -m tradehud hud             the always-on-top window
"""
import argparse
import json
import os
import pathlib
import sys

from . import plan as planner
from .journal import Journal
from .route import next_step

CONFIG = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "elite-trade-hud"
ROUTE = CONFIG / "route.json"


def load_route():
    try:
        return json.loads(ROUTE.read_text())
    except (OSError, ValueError):
        sys.exit(f"No route yet: run `python3 -m tradehud plan` first ({ROUTE})")


def cmd_plan(a):
    j = Journal()
    j.catch_up()
    system = a.system or j.system
    if not system:
        sys.exit("Current system unknown: pass --system")
    cargo = a.cargo or j.cargo_capacity
    if not cargo:
        sys.exit("Cargo capacity unknown: pass --cargo")
    jump = a.jump or j.laden_jump(cargo) or 15
    print(f"Searching stations within {a.radius} ly of {system} (cargo {cargo} t, laden jump ~{jump:.1f} ly)")
    stations = planner.fetch_stations(system, a.radius, large_pad=not a.medium)
    loops = planner.find_loops(stations, cargo, max_age_h=a.max_age, max_ly=a.max_leg)
    ranked = planner.rank(loops, cargo, jump)
    if not ranked:
        sys.exit("No loops found: try a larger --radius or --max-age")
    for n, r in enumerate(ranked[:a.top], 1):
        x, y = r["legs"]
        print(f"{n:2}. ~{r['per_hour'] / 1e6:4.0f}M/h  {r['per_loop'] / 1e6:4.1f}M per {r['minutes']} min"
              f"  {x['buy']['system']} / {x['buy']['station']} ({x['buy']['ls']} ls)"
              f" <-> {x['sell']['system']} / {x['sell']['station']} ({x['sell']['ls']} ls), {r['ly']} ly"
              f"  | {x['commodity']} +{x['profit']:,}/t, back {y['commodity']} +{y['profit']:,}/t")
    pick = ranked[a.pick - 1]
    pick.update({"cargo": cargo, "planned_from": system})
    CONFIG.mkdir(parents=True, exist_ok=True)
    ROUTE.write_text(json.dumps(pick, indent=1))
    print(f"\nSaved loop {a.pick} to {ROUTE}")


def describe(route, j):
    step = next_step(route, j.market_id, j.cargo(), j.cargo_capacity or route.get("cargo"))
    lines = []
    if step["action"] == "MIXED":
        return step, ["CLEAR HOLD", step["note"], ""]
    leg = route["legs"][step["leg"]]
    t = step["target"]
    where = f"{t['system']} / {t['station']} ({t['ls']} ls{', surface' if t['planetary'] else ''})"
    if step["action"] == "BUY":
        lines = [f"BUY {leg['commodity']}", f"here: {where}", f"plan: {leg['buy_price']:,} -> sell {leg['sell_price']:,} at {leg['sell']['station']}"]
    elif step["action"] == "SELL":
        lines = [f"SELL {leg['commodity']}", f"here: {where}", f"plan: {leg['sell_price']:,}/t (+{leg['profit']:,}/t)"]
    else:
        station = t["station"] + f" ({t['ls']} ls{', surface' if t['planetary'] else ''})"
        if step["count"]:  # carrying the leg's commodity: it sells at the target
            then = f"then SELL {step['count']} t {leg['commodity']} at {leg['sell_price']:,}/t"
        else:  # empty: the target is where the leg buys
            then = f"then BUY {leg['commodity']} at {leg['buy_price']:,}/t"
        lines = [f"FLY -> {t['system']}", station, then]
    m = j.market()
    if m and step["action"] in ("BUY", "SELL"):
        item = next((x for x in m.get("Items", []) if leg["key"] in
                     (planner.norm(x.get("Name_Localised")), planner.norm(x.get("Name", "").strip("$;").removesuffix("_name")))), None)
        if item:
            if step["action"] == "BUY":
                margin = leg["sell_price"] - item["BuyPrice"]
                warn = margin < 0.75 * leg["profit"] or item["Stock"] < (j.cargo_capacity or 0)
                lines.append(f"{'!! ' if warn else ''}now {item['BuyPrice']:,}, stock {item['Stock']:,}, margin {margin:,}/t")
            else:
                gain = item["SellPrice"] - leg["buy_price"]
                warn = gain < 0.75 * leg["profit"]
                lines.append(f"{'!! ' if warn else ''}now {item['SellPrice']:,}, demand {item['Demand']:,}, +{gain:,}/t")
    return step, lines


def session_line(j):
    if not j.sales:
        return "session: no sales yet"
    total = sum(s[3] for s in j.sales)
    import datetime
    t0 = datetime.datetime.fromisoformat(j.sales[0][0].replace("Z", "+00:00"))
    hours = max((datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds() / 3600, 0.05)
    return f"session: +{total / 1e6:.1f}M in {len(j.sales)} sales, ~{total / hours / 1e6:.0f}M/h"


def summary(j, started):
    """End-of-session report for the terminal."""
    import datetime
    import time as _time
    secs = max(_time.time() - started, 1)
    total = sum(s[3] for s in j.sales)
    tonnes = sum(s[2] for s in j.sales)
    spent = sum(b[3] for b in j.buys)
    h, m = divmod(int(secs // 60), 60)
    lines = [
        "",
        "Trade HUD session",
        f"  time          {h}h {m:02d}m  ({datetime.datetime.fromtimestamp(started):%H:%M} to {datetime.datetime.now():%H:%M})",
        f"  trades        {len(j.sales)} sales, {len(j.buys)} purchases, {tonnes:,} t sold",
        f"  profit        {total:,} cr  ({total / 1e6:.1f}M)",
        f"  per hour      {total / secs * 3600:,.0f} cr/h  ({total / secs * 3600 / 1e6:.0f}M/h)",
    ]
    if spent:
        lines.append(f"  spent buying  {spent:,} cr")
    if j.sales:
        per = {}
        for _, c, n, p in j.sales:
            n0, p0 = per.get(c, (0, 0))
            per[c] = (n0 + n, p0 + p)
        lines.append("  by commodity")
        for c, (n, p) in sorted(per.items(), key=lambda x: -x[1][1]):
            lines.append(f"    {c:24} {n:>7,} t  {p:>15,} cr")
    return "\n".join(lines)


def cmd_status(a):
    route = load_route()
    j = Journal()
    j.catch_up()
    step, lines = describe(route, j)
    print("\n".join(l for l in lines if l))
    print(f"(at {j.system} / {j.station or 'in space'}; hold {j.cargo()})")


def cmd_hud(a):
    from .hud import run
    run(load_route, describe, session_line, normal=a.normal, summary=summary)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tradehud")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="find loops near you and save one")
    p.add_argument("--system")
    p.add_argument("--radius", type=float, default=25)
    p.add_argument("--cargo", type=int)
    p.add_argument("--jump", type=float, help="laden jump range in ly")
    p.add_argument("--max-age", type=float, default=72, help="ignore prices older than this (hours)")
    p.add_argument("--max-leg", type=float, default=30, help="longest distance between the two stations (ly)")
    p.add_argument("--medium", action="store_true", help="medium pads are enough")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--pick", type=int, default=1)
    p.set_defaults(fn=cmd_plan)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    h = sub.add_parser("hud", help="the window")
    h.add_argument("--normal", action="store_true",
                   help="an ordinary keep-above window instead of the overlay popup")
    h.set_defaults(fn=cmd_hud)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
