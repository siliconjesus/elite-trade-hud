# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 siliconjesus
"""Find two-station trade loops near a system using Spansh's station data."""
import datetime
import json
import math
import time
import urllib.request

from .journal import norm

UA = "elite-trade-hud/0.1"
SEARCH = "https://spansh.co.uk/api/stations/search"
# Real stations only: fleet carriers' markets come and go.
TYPES = ["Coriolis Starport", "Orbis Starport", "Ocellus Starport", "Dodec Starport", "Asteroid base",
         "Planetary Port", "Planetary Outpost", "Settlement", "Mega ship"]


def _ts(v):
    if not v:
        return 0
    if isinstance(v, (int, float)):
        return v
    d = datetime.datetime.fromisoformat(str(v).replace(" ", "T"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.timestamp()


def fetch_stations(system, radius, large_pad=True, log=print):
    """Stations with a market within radius ly of system, nearest first."""
    out, page = [], 0
    filters = {"has_market": {"value": True}, "type": {"value": TYPES},
               "distance": {"min": "0", "max": str(radius)}}
    if large_pad:
        filters["has_large_pad"] = {"value": True}
    while True:
        body = json.dumps({"filters": filters, "sort": [{"distance": {"direction": "asc"}}],
                           "size": 100, "page": page, "reference_system": system}).encode()
        req = urllib.request.Request(SEARCH, data=body, headers={"User-Agent": UA,
                                                                 "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.load(r).get("results", [])
        out += res
        log(f"  page {page + 1}: {len(out)} stations, out to {res[-1]['distance']:.1f} ly" if res
            else f"  page {page + 1}: none")
        if len(res) < 100 or res[-1]["distance"] > radius:
            break
        page += 1
        time.sleep(1)
    return [s for s in out if s["distance"] <= radius]


def find_loops(stations, cargo, max_age_h=72, max_ls=6000, max_ly=30):
    now = time.time()
    st = []
    for r in stations:
        if not r.get("market") or now - _ts(r.get("market_updated_at")) > max_age_h * 3600:
            continue
        if (r.get("distance_to_arrival") or 0) > max_ls:
            continue
        proh = {p["name"] if isinstance(p, dict) else p for p in (r.get("prohibited_commodities") or [])}
        buy = {m["commodity"]: (m["buy_price"], m["supply"]) for m in r["market"]
               if m["supply"] >= cargo and m["buy_price"] > 0}
        sell = {m["commodity"]: (m["sell_price"], m["demand"]) for m in r["market"]
                if m["demand"] >= cargo and m["sell_price"] > 0 and m["commodity"] not in proh}
        st.append((r, buy, sell, (r["system_x"], r["system_y"], r["system_z"])))

    def best(a, b):
        bb = None
        for c, (p, sup) in a[1].items():
            s = b[2].get(c)
            if s and s[0] - p > 0 and (bb is None or s[0] - p > bb["profit"]):
                bb = {"commodity": c, "buy_price": p, "supply": sup, "sell_price": s[0],
                      "demand": s[1], "profit": s[0] - p}
        return bb

    loops = []
    for i in range(len(st)):
        for j in range(i + 1, len(st)):
            a, b = st[i], st[j]
            d = math.dist(a[3], b[3])
            if d > max_ly:
                continue
            ab = best(a, b)
            if not ab:
                continue
            ba = best(b, a)
            if not ba:
                continue
            loops.append((a[0], b[0], d, ab, ba))
    return loops


def _station(r):
    return {"system": r["system_name"], "station": r["name"], "market_id": r["market_id"],
            "type": r["type"], "ls": round(r.get("distance_to_arrival") or 0),
            "planetary": bool(r.get("is_planetary")), "prices_at": str(r.get("market_updated_at"))[:16]}


def rank(loops, cargo, jump_ly):
    """Sort loops by estimated credits per hour (jumps, supercruise and docking time)."""
    def leg_s(ly, st):
        return (math.ceil(ly / jump_ly) * 50 + 25 + 8 * math.sqrt(st.get("distance_to_arrival") or 0)
                + (150 if st.get("is_planetary") else 100))
    out = []
    for a, b, d, ab, ba in loops:
        secs = leg_s(d, b) + leg_s(d, a)
        profit = (ab["profit"] + ba["profit"]) * cargo
        out.append({
            "per_hour": round(profit / secs * 3600), "per_loop": profit, "minutes": round(secs / 60, 1),
            "ly": round(d, 1),
            "legs": [
                {"buy": _station(a), "sell": _station(b), "commodity": ab["commodity"],
                 "key": norm(ab["commodity"]), "buy_price": ab["buy_price"],
                 "sell_price": ab["sell_price"], "profit": ab["profit"]},
                {"buy": _station(b), "sell": _station(a), "commodity": ba["commodity"],
                 "key": norm(ba["commodity"]), "buy_price": ba["buy_price"],
                 "sell_price": ba["sell_price"], "profit": ba["profit"]},
            ],
        })
    out.sort(key=lambda x: -x["per_hour"])
    return out
