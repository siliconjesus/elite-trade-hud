# elite-trade-hud

A small always-on-top window for Elite Dangerous trade loops on Linux (Steam/Proton).
It reads the game's journal, `Cargo.json` and `Market.json` and always shows the next
step: **BUY** here, **FLY** to the next station, or **SELL** here. No AI, no game
memory reading, and no network while flying.

## Use

```bash
./trade-hud plan              # find two-station loops near you (Spansh data) and save the best
./trade-hud plan --pick 3     # save the 3rd loop of the list instead
./trade-hud pick              # list the last plan's loops again (no new search); * = current
./trade-hud pick 4            # follow loop 4 from that list instead
./trade-hud status            # print the next step once
./trade-hud hud               # the overlay: drag it anywhere (it remembers), × closes it
./trade-hud hud --normal      # an ordinary keep-above window instead
```

`plan` options: `--radius` (ly to search, default 25), `--max-age` (ignore prices older
than this many hours, default 72), `--max-leg` (most ly between the two stations,
default 30), `--cargo` and `--jump` (taken from your current ship if left out),
`--medium` (medium pads are enough), `--system` (search somewhere else).

When the window closes (×, Ctrl+C in its terminal, or the session ending), it prints a
summary to the terminal: time played, number of sales and purchases, tonnes sold, total
profit, credits per hour and profit by commodity. Only trades made while it was open count.

The loop is saved in `~/.config/elite-trade-hud/route.json`, and the last plan's top 50
loops in `plans.json` beside it for `pick`. The window rereads the route every second,
so `plan` or `pick` switches the loop live. `pick` uses the prices from when you last ran
`plan`; run `plan` again for fresh ones.

## How it decides

Nothing is remembered between steps. The next step comes from where you are docked and
what is in the hold:

- carrying a loop commodity: fly to where it sells, or **SELL** if docked there
- empty hold, docked where a leg buys: **BUY**
- empty hold anywhere else: fly to the loop's first station
- other cargo in the hold: clear it first

When docked, the window compares the live market (`Market.json`) with the plan and
shows the price, stock or demand, marked in red when the margin has dropped by more
than a quarter or the stock cannot fill the hold.

The window shows the session's trade profit and credits per hour from the journal's
`MarketSell` events. **Copy system** puts the next system's name on the clipboard for
the galaxy map.

## Notes

- **Planning:** loops come from [Spansh](https://spansh.co.uk)'s station search:
  real stations only (no fleet carriers), large pad, no prohibited goods, enough
  supply and demand for a full hold. Credits per hour are estimates (jumps,
  supercruise distance and docking time).
- **Window:** a GTK 3 popup through XWayland (`GDK_BACKEND=x11`). GNOME puts a
  borderless-fullscreen game above ordinary "always on top" windows, but never above a
  popup, so the overlay stays visible over the game. Its position is saved in
  `~/.config/elite-trade-hud/window.json`. `--normal` gives an ordinary window that
  only stays on top of windowed games.
- **Journal folder:** set `ED_JOURNAL_DIR` if the journals are not in the Steam library
  on `/mnt/games`.

## License

GPL-3.0-or-later. See `LICENSE`.
