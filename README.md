# MTG Token Pricer

A small desktop GUI for browsing Magic: The Gathering token cards and
Art Series cards by set, and seeing their TCGplayer prices.

Powered by the free [Open TCG API](https://tcgtracking.com/tcgapi/) — no
account or API key required.

## Requirements

- Python 3.10 or newer (tested on 3.13)
- Tkinter (bundled with standard Windows / macOS Python installers; on
  Linux, install your distro's `python3-tk` package)
- An internet connection on first run, and any time the cache expires

### Optional

- [Pillow](https://pillow.readthedocs.io/) (`pip install Pillow`) — to
  display card images in the right-hand panel. The app runs fine
  without it; the image area will just show a hint to install it.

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

A **Cards** window opens for that set:

- The table on the left lists every supplementary product in the set —
  tokens (rarity `T`) for regular sets, or art cards (rarity `S`) for
  "Art Series:" sets — with TCGplayer Normal and Foil prices —
  *Market* and *Low*.
- The right-hand panel shows the card image for the currently selected
  token. Drag the divider to resize either side. Requires Pillow (see
  Optional requirements above).
- For double-sided tokens, a **Flip** button appears below the image
  once the back face has been located. Click it to swap between Front
  and Back. The back image is sourced from Scryfall and cached locally
  on first lookup.
- Click any column heading to sort. The default is *Market* high to low.
  Rows with no price are pinned to the bottom in either direction.
- The **Show** dropdown adapts to the set type:
  - For token sets: *Both*, *Single-sided*, *Double-sided*. Double-faced
    tokens are detected by the standard ` // ` separator in the card
    name.
  - For Art Series sets: *Both*, *Gold-stamped*, *Regular*. Gold-stamped
    art cards are detected by the "Gold-Stamped Signature" suffix.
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
| Card images | forever   | Image content for a product never changes. |

The status bar shows the age of the cached data, e.g. `pricing 3h ago`.
Click **Refresh** in a tokens window to bypass the cache for that set.
To wipe everything, just delete the `cache/` folder.

## Files

- `token_pricer.py` — the entire application (single file, stdlib only)
- `cache/` — JSON cache of API responses (created on first run)

## Limitations

- MTG only. The app hard-codes the API's MTG category.
- "Cards" here means supplementary products: rarity `T` (tokens,
  emblems, double-sided tokens, theme cards) for regular sets, and
  rarity `S` (Art Series cards) for the dedicated Art Series sets.
  Regular playable cards are intentionally excluded.
- Prices come from the `tcg` block of the API (Normal and Foil, market
  and low). The API also returns a Manapool price; the app does not
  display it.

## Credits

Card data and pricing courtesy of the [Open TCG API](https://tcgtracking.com/tcgapi/)
by tcgtracking.com.
