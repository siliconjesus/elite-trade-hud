# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 siliconjesus
"""Read the Elite Dangerous journal folder: the live journal plus Cargo.json and Market.json."""
import glob
import json
import os
import pathlib
import re

DEFAULT_DIR = pathlib.Path(
    "/mnt/games/SteamLibrary/steamapps/compatdata/359320/pfx/drive_c/users/steamuser/"
    "Saved Games/Frontier Developments/Elite Dangerous"
)


def journal_dir():
    d = os.environ.get("ED_JOURNAL_DIR")
    return pathlib.Path(d) if d else DEFAULT_DIR


def norm(name):
    """Commodity names differ between Spansh ("Military Grade Fabrics") and the journal
    ("militarygradefabrics"); compare them lowercased with only letters and digits."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


class Journal:
    """Follows the newest Journal.*.log and keeps the state the HUD needs."""

    def __init__(self, folder=None):
        self.dir = pathlib.Path(folder) if folder else journal_dir()
        self.path = None
        self.pos = 0
        self.system = None
        self.station = None
        self.market_id = None  # set while docked
        self.ship = None
        self.cargo_capacity = None
        self.max_jump = None
        self.unladen_mass = None
        self.credits = None
        self.sales = []  # (timestamp, commodity, count, profit) this session
        self.buys = []  # (timestamp, commodity, count, total cost) this session
        self.session_start = None

    def _newest(self):
        files = sorted(glob.glob(str(self.dir / "Journal.*.log")))
        return files[-1] if files else None

    def poll(self, replay=False):
        """Read new journal lines. Returns the events read."""
        newest = self._newest()
        if newest and newest != self.path:
            self.path, self.pos = newest, 0
        if not self.path:
            return []
        events = []
        try:
            with open(self.path, encoding="utf-8", errors="replace") as f:
                f.seek(self.pos)
                for line in f:
                    if not line.endswith("\n"):
                        break  # half-written line: read it next time
                    self.pos += len(line.encode("utf-8"))
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    self._apply(e, replay)
                    events.append(e)
        except OSError:
            pass
        return events

    def _apply(self, e, replay):
        ev = e.get("event")
        if ev in ("Location", "FSDJump", "CarrierJump"):
            self.system = e.get("StarSystem")
            if e.get("Docked"):
                self.station, self.market_id = e.get("StationName"), e.get("MarketID")
            else:
                self.station = self.market_id = None
        elif ev == "Docked":
            self.system = e.get("StarSystem", self.system)
            self.station, self.market_id = e.get("StationName"), e.get("MarketID")
        elif ev == "Undocked":
            self.station = self.market_id = None
        elif ev == "LoadGame":
            self.ship = e.get("Ship_Localised") or e.get("Ship")
            self.credits = e.get("Credits")
        elif ev == "Loadout":
            self.ship = e.get("ShipName") or e.get("Ship")
            self.cargo_capacity = e.get("CargoCapacity")
            self.max_jump = e.get("MaxJumpRange")
            self.unladen_mass = e.get("UnladenMass")
        elif ev == "MarketBuy" and not replay:
            self.buys.append((e.get("timestamp"), e.get("Type_Localised") or e.get("Type"),
                              e.get("Count", 0), e.get("TotalCost", 0)))
        elif ev == "MarketSell" and not replay:
            profit = (e.get("SellPrice", 0) - e.get("AvgPricePaid", 0)) * e.get("Count", 0)
            self.sales.append((e.get("timestamp"), e.get("Type_Localised") or e.get("Type"),
                               e.get("Count", 0), profit))

    def catch_up(self):
        """Read the current journal from the start to learn where the ship is,
        without counting old sales as this session's."""
        self.poll(replay=True)

    def cargo(self):
        """{normalized commodity name: count} from Cargo.json."""
        c = read_json(self.dir / "Cargo.json") or {}
        out = {}
        for item in c.get("Inventory", []):
            # Index each item under both of its names, but count it once per name:
            # "Consumer Technology" and "consumertechnology" normalize to the same key.
            for k in {norm(n) for n in (item.get("Name_Localised"), item.get("Name")) if n}:
                out[k] = out.get(k, 0) + item.get("Count", 0)
        return out

    def market(self):
        """Market.json, if it belongs to the station we are docked at."""
        m = read_json(self.dir / "Market.json")
        if m and self.market_id and m.get("MarketID") == self.market_id:
            return m
        return None

    def laden_jump(self, cargo):
        """Rough laden jump range: unladen range scaled by mass."""
        if not (self.max_jump and self.unladen_mass):
            return None
        return self.max_jump * self.unladen_mass / (self.unladen_mass + cargo)
