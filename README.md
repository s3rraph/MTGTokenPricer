# MTG Token Pricer

A small desktop GUI for browsing Magic: The Gathering token cards by set
and seeing their TCGplayer prices.

Powered by the free [Open TCG API](https://tcgtracking.com/tcgapi/) — no
account or API key required.

## Requirements

- Python 3.10 or newer (tested on 3.13)
- Tkinter (bundled with standard Windows / macOS Python installers; on
  Linux, install your distro's `python3-tk` package)
- An internet connection on first run, and any time the cache expires

No third-party packages — the app only uses the Python standard library.

## Running

```
python token_pricer.py
```

On Windows, from the project folder:

```
python "token_pricer.py"
```

## How to use

The app opens with a **Sets** window:

1. Wait a moment for the MTG set list to load (cached after the first
   run — see below).
2. Type in the **Filter** box to narrow the list by set name or
   abbreviation.
3. Click any column heading to sort the list. Click again to reverse the
   direction.
4. Select a set and either click **Load tokens**, double-click the row,
   or press **Enter**.

A **Tokens** window opens for that set:

- The table lists every token product in the set (cards with rarity
  `T`) with TCGplayer Normal and Foil prices — *Market* and *Low*.
- Click any column heading to sort. The default is *Market* high to low.
  Rows with no price are pinned to the bottom in either direction.
- The **Show** dropdown filters by face count: *Both*, *Single-sided*,
  or *Double-sided*. Double-faced tokens are detected by the standard
  ` // ` separator in the card name.
- The **Refresh** button re-fetches that set's product and pricing data
  from the API, ignoring the cache.

You can open multiple set windows side-by-side. Reopening a set that's
already open just brings its window to the front.

## Caching

To avoid hitting the API on every action, responses are saved as JSON
files in a `cache/` folder next to the script. Cached entries are reused
until they exceed their time-to-live:

| Data        | TTL       | Why                                       |
| ----------- | --------- | ----------------------------------------- |
| Set list    | 1 day     | New sets are released a few times a year. |
| Set products | 30 days   | Card lists for a set rarely change.       |
| Set pricing | 12 hours  | Refreshed twice a day by default.         |

The status bar shows the age of the cached data, e.g. `pricing 3h ago`.
Click **Refresh** in a tokens window to bypass the cache for that set.
To wipe everything, just delete the `cache/` folder.

## Files

- `token_pricer.py` — the entire application (single file, stdlib only)
- `cache/` — JSON cache of API responses (created on first run)

## Limitations

- MTG only. The app hard-codes the API's MTG category.
- "Tokens" means cards the API marks with rarity `T` — this includes
  emblems, double-sided tokens, and theme cards along with traditional
  creature tokens.
- Prices come from the `tcg` block of the API (Normal and Foil, market
  and low). The API also returns a Manapool price; the app does not
  display it.

## Credits

Card data and pricing courtesy of the [Open TCG API](https://tcgtracking.com/tcgapi/)
by tcgtracking.com.
