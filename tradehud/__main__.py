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


PLANS = CONFIG / "plans.json"  # the last plan's whole list, for `pick`
KEEP = 50  # loops kept for `pick`, however many `plan --top` lists


def print_loops(loops, current=None, top=None):
    for n, r in enumerate(loops[:top] if top else loops, 1):
        x, y = r["legs"]
        mark = "*" if current and _same(r, current) else " "
        print(f"{mark}{n:2}. ~{r['per_hour'] / 1e6:4.0f}M/h  {r['per_loop'] / 1e6:4.1f}M per {r['minutes']} min"
              f"  {x['buy']['system']} / {x['buy']['station']} ({x['buy']['ls']} ls)"
              f" <-> {x['sell']['system']} / {x['sell']['station']} ({x['sell']['ls']} ls), {r['ly']} ly"
              f"  | {x['commodity']} +{x['profit']:,}/t, back {y['commodity']} +{y['profit']:,}/t")


def _same(a, b):
    ids = lambda r: [(leg["buy"]["market_id"], leg["sell"]["market_id"], leg["key"]) for leg in r["legs"]]
    return ids(a) == ids(b)


def save_route(loop, n):
    CONFIG.mkdir(parents=True, exist_ok=True)
    ROUTE.write_text(json.dumps(loop, indent=1))
    x = loop["legs"][0]
    print(f"\nSaved loop {n}: {x['buy']['station']} <-> {x['sell']['station']} ({ROUTE})")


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
    import datetime
    kept = ranked[:max(KEEP, a.top)]
    for r in kept:
        r.update({"cargo": cargo, "planned_from": system})
    CONFIG.mkdir(parents=True, exist_ok=True)
    PLANS.write_text(json.dumps({"planned_at": datetime.datetime.now().isoformat(timespec="minutes"),
                                 "system": system, "cargo": cargo, "loops": kept}, indent=1))
    print_loops(kept, top=a.top)
    if not 1 <= a.pick <= len(kept):
        sys.exit(f"--pick must be 1 to {len(kept)}")
    save_route(kept[a.pick - 1], a.pick)
    print(f"Run `trade-hud pick N` to switch to another of these {len(kept)} loops without searching again.")


def cmd_pick(a):
    try:
        plans = json.loads(PLANS.read_text())
    except (OSError, ValueError):
        sys.exit("No saved plan yet: run `trade-hud plan` first")
    loops = plans["loops"]
    try:
        current = json.loads(ROUTE.read_text())
    except (OSError, ValueError):
        current = None
    if a.n is None:
        print(f"Loops from the plan at {plans['planned_at']} around {plans['system']} "
              f"({plans['cargo']} t); * is the one the HUD follows:")
        print_loops(loops, current, top=a.top)
        if a.top and len(loops) > a.top:
            print(f"   ... {len(loops) - a.top} more: `trade-hud pick --all`")
        print("\nRun `trade-hud pick N` to switch.")
        return
    if not 1 <= a.n <= len(loops):
        sys.exit(f"Pick a loop from 1 to {len(loops)}")
    save_route(loops[a.n - 1], a.n)
    print("A running overlay switches to it within a second.")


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


class _Fmt(argparse.HelpFormatter):
    """Wrap descriptions by paragraph, keep the examples' layout, and show an
    option's default only when it has a real one."""

    def _fill_text(self, text, width, indent):
        import textwrap
        paras = []
        for para in text.split("\n\n"):
            if para.startswith(("examples:", "commands and")) or "\n  " in para:
                paras.append(para)  # hand-laid-out block
            else:
                paras.append(textwrap.fill(" ".join(para.split()), width, initial_indent=indent,
                                           subsequent_indent=indent, break_on_hyphens=False))
        return "\n\n".join(paras)

    def _get_help_string(self, action):
        h = action.help or ""
        if action.default not in (None, False, argparse.SUPPRESS) and "default" not in h:
            h += " (default: %(default)s)"
        return h


def _options(parser):
    """'--radius LY  (default 25) ...' lines for the top-level help."""
    out = []
    for act in parser._actions:
        if not act.option_strings or act.dest == "help":
            continue
        flag = act.option_strings[-1] + (f" {act.metavar}" if act.metavar else "")
        default = "" if act.default in (None, False) else f" (default {act.default:g})" \
            if isinstance(act.default, float) else f" (default {act.default})"
        out.append(f"    {flag:20} {act.help}{default}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="trade-hud", formatter_class=_Fmt,
        description="Plan a two-station trade loop near you, then show the next step "
                    "(BUY / FLY / SELL) in an overlay beside Elite Dangerous.")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    p = sub.add_parser(
        "plan", formatter_class=_Fmt, help="find loops near you (Spansh data) and save one",
        description="Search Spansh's station data for two-station loops near your current system, "
                    "list the best by estimated credits per hour, and save one as the HUD's route "
                    f"({ROUTE}).\n\nCargo and jump range come from your current ship's Loadout "
                    "in the journal unless given.",
        epilog="examples:\n"
               "  trade-hud plan                       best loop within 25 ly\n"
               "  trade-hud plan --pick 3              save the 3rd loop instead\n"
               "  trade-hud plan --radius 40 --top 20  look further, list more\n"
               "  trade-hud plan --cargo 324 --medium  plan for a smaller, medium-pad ship\n")
    p.add_argument("--system", metavar="NAME", help="search around this system instead of your current one")
    p.add_argument("--radius", metavar="LY", type=float, default=25, help="how far to search for stations, in ly")
    p.add_argument("--cargo", metavar="TONNES", type=int, help="cargo capacity (default: your current ship's)")
    p.add_argument("--jump", metavar="LY", type=float,
                   help="laden jump range, for the time estimate (default: worked out from your ship)")
    p.add_argument("--max-age", metavar="HOURS", type=float, default=72, help="ignore prices older than this")
    p.add_argument("--max-leg", metavar="LY", type=float, default=30,
                   help="longest distance between the two stations")
    p.add_argument("--medium", action="store_true", help="include medium-pad stations (default: large pads only)")
    p.add_argument("--top", metavar="N", type=int, default=10, help="how many loops to list")
    p.add_argument("--pick", metavar="N", type=int, default=1, help="which listed loop to save")
    p.set_defaults(fn=cmd_plan)

    st = sub.add_parser(
        "status", formatter_class=_Fmt, help="print the next step once and exit",
        description="Read the journal, Cargo.json and Market.json and print the next step of the "
                    "saved loop, the same as the overlay shows. Takes no options.")
    st.set_defaults(fn=cmd_status)

    pk = sub.add_parser(
        "pick", formatter_class=_Fmt, help="list the last plan's loops, or switch to another",
        description="Without N, list the loops from the last `trade-hud plan` (no new search), "
                    "with * on the one the HUD follows. With N, make loop N the HUD's route. "
                    f"The list is kept in {PLANS}; prices in it are as old as that plan.",
        epilog="examples:\n"
               "  trade-hud pick         list the loops (top 10)\n"
               "  trade-hud pick --all   list every saved loop\n"
               "  trade-hud pick 3       follow loop 3\n")
    pk.add_argument("n", metavar="N", type=int, nargs="?", help="the loop to follow, as numbered in the list")
    pk.add_argument("--top", metavar="N", type=int, default=10, help="how many loops to list")
    pk.add_argument("--all", dest="top", action="store_const", const=0, help="list every saved loop")
    pk.set_defaults(fn=cmd_pick)

    h = sub.add_parser(
        "hud", formatter_class=_Fmt, help="the overlay window",
        description="Show the next step in a small overlay that stays above the game. Drag it "
                    "with the left mouse button; it remembers where you leave it. Close it with x "
                    "or Ctrl+C to print a session summary (trades, profit, credits per hour).",
        epilog="The overlay rereads the saved route every second, so running `trade-hud plan` "
               "again switches loops without restarting it.")
    h.add_argument("--normal", action="store_true",
                   help="an ordinary keep-above window instead of the overlay "
                        "(stays on top of windowed games only)")
    h.set_defaults(fn=cmd_hud)

    ap.epilog = "\n".join(
        ["commands and their options:"]
        + ["  plan"] + _options(p)
        + ["  pick [N]", "    N                    the loop to follow; leave it out to list them"] + _options(pk)
        + ["  status", "    (no options)"]
        + ["  hud"] + _options(h)
        + ["", "Run `trade-hud COMMAND --help` for details and examples.", "",
           "Environment: ED_JOURNAL_DIR overrides the journal folder."])

    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
