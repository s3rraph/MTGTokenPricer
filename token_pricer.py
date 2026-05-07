"""MTG token pricer — browse tokens by set with TCGplayer prices.

Uses the Open TCG API at https://tcgtracking.com/tcgapi/ (no auth required).
"""

import hashlib
import io
import json
import os
import re
import threading
import time
import tkinter as tk
import urllib.parse
import urllib.request
from pathlib import Path
from tkinter import messagebox, ttk

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:  # Pillow is optional — image panel degrades to a hint
    Image = None
    ImageDraw = None
    ImageTk = None

API_BASE = "https://tcgtracking.com/tcgapi/v1"
MTG_CAT = 1
# Tokens are rarity "T", Art Series cards are rarity "S". Both are
# supplementary products with similar pricing/image data.
CARD_RARITIES = ("T", "S")

CACHE_DIR = Path(__file__).resolve().parent / "cache"
IMAGE_CACHE_DIR = CACHE_DIR / "images"
TTL_SETS = 24 * 3600           # set list: 1 day
TTL_PRODUCTS = 30 * 24 * 3600  # product catalog per set: 30 days (rarely changes)
TTL_PRICING = 12 * 3600        # pricing per set: 12 hours
IMAGE_THUMB = (200, 280)        # max display size — preserves aspect ratio
CARD_CORNER_RATIO = 0.048       # ~3mm radius on a 63mm-wide MTG card


def _cache_path(url: str) -> Path:
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"{key}.json"


def cache_age_seconds(url: str) -> float | None:
    p = _cache_path(url)
    if not p.exists():
        return None
    return time.time() - p.stat().st_mtime


def http_get_json(url: str, ttl: int = 0, force_refresh: bool = False) -> dict:
    """Fetch JSON, using a file cache when fresh enough.

    ttl=0 disables caching entirely. force_refresh ignores any cached copy
    but still writes the new response to the cache.
    """
    path = _cache_path(url)
    if ttl > 0 and not force_refresh and path.exists():
        if time.time() - path.stat().st_mtime < ttl:
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass  # fall through to refetch

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "TokenPricer/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
    data = json.loads(raw)

    if ttl > 0:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(raw, encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass  # cache write failures shouldn't break the fetch
    return data


def fetch_sets(force_refresh: bool = False) -> list[dict]:
    data = http_get_json(f"{API_BASE}/{MTG_CAT}/sets", ttl=TTL_SETS, force_refresh=force_refresh)
    sets = data.get("sets", [])
    sets.sort(key=lambda s: s.get("name", "").lower())
    return sets


def fetch_set_products(set_id: int, force_refresh: bool = False) -> list[dict]:
    data = http_get_json(
        f"{API_BASE}/{MTG_CAT}/sets/{set_id}", ttl=TTL_PRODUCTS, force_refresh=force_refresh
    )
    return data.get("products", []) or data.get("results", []) or []


def fetch_set_pricing(set_id: int, force_refresh: bool = False) -> dict:
    data = http_get_json(
        f"{API_BASE}/{MTG_CAT}/sets/{set_id}/pricing", ttl=TTL_PRICING, force_refresh=force_refresh
    )
    return data.get("prices", {})


def pricing_cache_age(set_id: int) -> float | None:
    return cache_age_seconds(f"{API_BASE}/{MTG_CAT}/sets/{set_id}/pricing")


SCRYFALL_BASE = "https://api.scryfall.com"
TTL_SCRYFALL = 30 * 24 * 3600  # card metadata is effectively immutable


def scryfall_card_by_id(scryfall_id: str) -> dict:
    return http_get_json(f"{SCRYFALL_BASE}/cards/{scryfall_id}", ttl=TTL_SCRYFALL)


def scryfall_card_by_set_cn(set_code: str, collector_number: str) -> dict:
    return http_get_json(
        f"{SCRYFALL_BASE}/cards/{set_code}/{collector_number}", ttl=TTL_SCRYFALL
    )


def scryfall_find_token_face(name: str, set_hint: str | None = None) -> dict | None:
    """Search Scryfall for a token by exact name, optionally constrained to
    a given set code (or its ``t<code>`` token-only sibling). Returns the
    first matching card or ``None`` on miss / error.
    """
    if not name:
        return None
    q = f'!"{name}" t:token'
    if set_hint:
        q += f" (set:{set_hint} or set:t{set_hint})"
    try:
        result = http_get_json(
            f"{SCRYFALL_BASE}/cards/search?q=" + urllib.parse.quote(q),
            ttl=TTL_SCRYFALL,
        )
    except Exception:
        return None
    cards = result.get("data") or []
    return cards[0] if cards else None


_FACE_PARENS_RE = re.compile(r"^(.*?)\s*\(([^)]+)\)\s*$")
_DSIDED_SUFFIX_RE = re.compile(
    r"\s+(?:Doubled?-[Ss]ided|Two[- ][Ss]ided)\s+Tokens?\s*$"
)


def parse_combined_token_name(full_name: str) -> list[tuple[str, str | None]]:
    """Split a TCG combined-token name into ``(face_name, set_hint)`` parts.

    Examples:
      ``"Angel (SLD) // Soldier (CMR) Double-sided Token"`` →
        ``[("Angel", "sld"), ("Soldier", "cmr")]``
      ``"Cat (0001) // Cat (0002) Doubled-Sided Token"`` →
        ``[("Cat", None), ("Cat", None)]``  (parens hold collector numbers)
      ``"Scion of the Deep // Koma's Coil Doubled-Sided Token"`` →
        ``[("Scion of the Deep", None), ("Koma's Coil", None)]``
    """
    s = _DSIDED_SUFFIX_RE.sub("", full_name or "")
    parts = [p.strip() for p in s.split("//") if p.strip()]
    out: list[tuple[str, str | None]] = []
    for p in parts:
        m = _FACE_PARENS_RE.match(p)
        if not m:
            out.append((p, None))
            continue
        name, paren = m.group(1).strip(), m.group(2).strip()
        if re.fullmatch(r"[A-Za-z]{2,5}", paren):
            out.append((name, paren.lower()))
        else:
            out.append((name, None))  # parens hold a CN or other annotation
    return out


def _norm_cn(cn: str) -> str:
    return (cn or "").strip().lstrip("0").lower()


def upgrade_tcg_image_url(url: str | None) -> str | None:
    """Swap TCGplayer ``_200w.jpg`` thumbnails for ``_400w.jpg`` so the
    fallback image's resolution is closer to Scryfall's. Returns the URL
    unchanged if it doesn't match the pattern.
    """
    if not url or "_200w.jpg" not in url:
        return url
    return url.replace("_200w.jpg", "_400w.jpg")


_TCG_SIZE_SUFFIX_RE = re.compile(r"_(?:\d+w|in_\d+x\d+)\.jpg$")


def tcg_back_face_url(url: str | None) -> str | None:
    """Build the back-face URL for a TCG product image by inserting ``_1``
    before the size suffix. TCGplayer hosts the second face of double-sided
    products at e.g. ``<id>_1_400w.jpg`` — same source as the front, so the
    pairing is authoritative (no name guessing needed).
    """
    if not url:
        return None
    m = _TCG_SIZE_SUFFIX_RE.search(url)
    if not m:
        return None
    return url[: m.start()] + "_1" + url[m.start() :]


def resolve_token_face_urls(row: dict) -> tuple[str | None, str | None]:
    """Return ``(front_image_url, back_image_url)`` for a token row.

    For double-sided tokens, the TCG CDN exposes both faces directly
    (``<id>_400w.jpg`` and ``<id>_1_400w.jpg``) — both come from the same
    printed product, so the pairing is guaranteed correct. We use that as
    the primary source and skip the Scryfall back-face guessing entirely.

    For single-sided tokens, we prefer Scryfall (better resolution for
    cards Scryfall has indexed) and fall back to TCG.

    Returns ``(None, None)`` only if no source has anything.
    """
    # Double-sided fast path: TCG knows the exact paired back image, but
    # only when image_count actually reports 2+. A few products carry the
    # "//" name without TCG having published a second image (the URL 403s),
    # in which case we fall through to Scryfall.
    if row.get("double_sided") and (row.get("image_count") or 1) >= 2:
        front_tcg = upgrade_tcg_image_url(row.get("image_url"))
        back_tcg = tcg_back_face_url(front_tcg)
        if front_tcg and back_tcg:
            return front_tcg, back_tcg

    front_url: str | None = None
    back_url: str | None = None
    set_hint = (row.get("set_abbr") or "").lower() or None

    # Strategy 1 (front): direct Scryfall lookup by id.
    front_card: dict | None = None
    sid = row.get("scryfall_id")
    if sid:
        try:
            front_card = scryfall_card_by_id(sid)
        except Exception:
            front_card = None
    if front_card:
        front_url = (front_card.get("image_uris") or {}).get("normal")

    if row.get("double_sided"):
        # Strategy 1 (back): real DFC / transform with both faces in one card.
        if front_card:
            faces = front_card.get("card_faces") or []
            if len(faces) >= 2 and faces[0].get("image_uris") and faces[1].get("image_uris"):
                return (
                    faces[0]["image_uris"].get("normal") or front_url,
                    faces[1]["image_uris"].get("normal"),
                )

        # Strategy 2: parse the name. Use any set codes present in parens;
        # otherwise fall back to the row's set_abbr for both faces.
        parsed = parse_combined_token_name(row.get("name", ""))
        if len(parsed) >= 2:
            if not any(s for _, s in parsed) and set_hint:
                parsed = [(n, set_hint) for n, _ in parsed]
            if any(s for _, s in parsed):
                front_idx = 0
                if front_card:
                    front_name = (front_card.get("name") or "").lower()
                    front_idx = next(
                        (i for i, (n, _) in enumerate(parsed) if n.lower() == front_name),
                        0,
                    )
                back_idx = 1 - front_idx

                if not front_card:
                    new_front = scryfall_find_token_face(*parsed[front_idx])
                    if new_front:
                        front_url = (new_front.get("image_uris") or {}).get("normal") or front_url

                back = scryfall_find_token_face(*parsed[back_idx])
                if back:
                    back_url = (back.get("image_uris") or {}).get("normal")
                if back_url:
                    return front_url or upgrade_tcg_image_url(row.get("image_url")), back_url

        # Strategy 3: same-set CN siblings via the TCG ``number`` field.
        if front_card:
            parts = [p.strip() for p in (row.get("number") or "").split("//")]
            if len(parts) >= 2:
                set_code = front_card.get("set")
                front_cn = _norm_cn(front_card.get("collector_number"))
                other = next((p for p in parts if _norm_cn(p) != front_cn), None)
                if set_code and other:
                    try:
                        back = scryfall_card_by_set_cn(set_code, other)
                        back_url = (back.get("image_uris") or {}).get("normal")
                    except Exception:
                        back_url = None
                    if back_url:
                        return front_url, back_url

    # Strategy 4: name + set search. Useful for tokens (single or double)
    # whose TCG product had no ``scryfall_id``.
    if not front_url and set_hint:
        cleaned = clean_token_name(row.get("name", ""))
        c = scryfall_find_token_face(cleaned, set_hint)
        if c:
            front_url = (c.get("image_uris") or {}).get("normal")

    # Strategy 5: TCG fallback. Used for products Scryfall doesn't index
    # at all (e.g. Foundations deck-theme cards). May be a different size
    # than Scryfall sources — accepted trade-off for coverage.
    if not front_url:
        front_url = upgrade_tcg_image_url(row.get("image_url"))

    return front_url, back_url


def fetch_image_bytes(url: str) -> bytes:
    """Fetch an image, caching the raw bytes on disk indefinitely.

    Card images are immutable per product ID, so there's no TTL.
    """
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    # Strip query/fragment before reading the suffix — URLs like .jpg?12345
    # would otherwise produce filenames invalid on Windows.
    bare_path = url.split("?", 1)[0].split("#", 1)[0]
    suffix = Path(bare_path).suffix.lower() or ".img"
    path = IMAGE_CACHE_DIR / f"{key}{suffix}"
    if path.exists():
        try:
            return path.read_bytes()
        except OSError:
            pass

    req = urllib.request.Request(url, headers={"User-Agent": "TokenPricer/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()

    try:
        IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        pass
    return data


def fmt_age(seconds: float | None) -> str:
    if seconds is None:
        return "fresh"
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


_TOKEN_SUFFIX_RE = re.compile(r"\s+Tokens?\s*$", re.IGNORECASE)


def clean_token_name(name: str) -> str:
    """Strip the trailing ``" Token"`` / ``" Tokens"`` suffix that TCG uses
    but Scryfall doesn't."""
    return _TOKEN_SUFFIX_RE.sub("", (name or "").strip())


def merge_tokens_with_prices(
    products: list[dict], prices: dict, set_abbr: str | None = None
) -> list[dict]:
    rows = []
    for p in products:
        if p.get("rarity") not in CARD_RARITIES:
            continue
        price_entry = prices.get(str(p["id"])) or prices.get(p["id"]) or {}
        tcg = price_entry.get("tcg", {}) if isinstance(price_entry, dict) else {}
        normal = tcg.get("Normal", {}) or {}
        foil = tcg.get("Foil", {}) or {}
        name = p.get("name", "")
        rows.append({
            "id": p.get("id"),
            "name": name,
            "number": p.get("number", ""),
            "rarity": p.get("rarity"),
            "double_sided": " // " in name,
            "gold_stamped": "Gold-Stamped" in name,
            "image_url": p.get("image_url"),
            "image_count": p.get("image_count") or 1,
            "scryfall_id": p.get("scryfall_id"),
            "set_abbr": set_abbr,
            "market": normal.get("market"),
            "low": normal.get("low"),
            "foil_market": foil.get("market"),
            "foil_low": foil.get("low"),
        })
    return rows


def fmt_price(v) -> str:
    return f"${v:.2f}" if isinstance(v, (int, float)) else "—"


def round_card_corners(img: "Image.Image", bg_rgb: tuple[int, int, int] | None = None) -> "Image.Image":
    """Mask the image with rounded card corners so TCG and Scryfall sources
    look uniform. If ``bg_rgb`` is given, the corners are flattened against
    that color; otherwise the result is RGBA with transparent corners.
    """
    radius = max(1, int(img.size[0] * CARD_CORNER_RATIO))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, img.size[0] - 1, img.size[1] - 1), radius=radius, fill=255
    )
    rgba = img.convert("RGBA")
    rgba.putalpha(mask)
    if bg_rgb is None:
        return rgba
    out = Image.new("RGB", img.size, bg_rgb)
    out.paste(rgba, (0, 0), mask)
    return out


def _is_empty(v) -> bool:
    return v is None or v == ""


class SortableTree(ttk.Treeview):
    """Treeview that sorts rows by clicking column headers.

    `columns_spec` is a list of (key, label, width, anchor, sort_type) tuples.
    sort_type is "text" or "number" — numbers sort high-to-low by default.
    Rows are dicts; the value shown comes from `display(row, key)`, the value
    sorted on comes from row[key].
    """

    def __init__(self, parent, columns_spec, default_sort_key, display_fn):
        keys = [c[0] for c in columns_spec]
        super().__init__(parent, columns=keys, show="headings")
        self.columns_spec = columns_spec
        self.display_fn = display_fn
        self.rows: list[dict] = []
        self.sort_key_col = default_sort_key
        self.sort_reverse = self._is_numeric(default_sort_key)

        for key, label, width, anchor, _ in columns_spec:
            self.heading(key, text=label, command=lambda k=key: self._on_header_click(k))
            self.column(key, width=width, anchor=anchor, stretch=(key == columns_spec[0][0]))

    def _is_numeric(self, key: str) -> bool:
        for k, _, _, _, t in self.columns_spec:
            if k == key:
                return t == "number"
        return False

    def set_rows(self, rows: list[dict]):
        self.rows = rows
        self._refresh()

    def _on_header_click(self, key: str):
        if self.sort_key_col == key:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_key_col = key
            self.sort_reverse = self._is_numeric(key)
        self._refresh()

    def _refresh(self):
        self.delete(*self.get_children())
        key = self.sort_key_col
        with_val = [r for r in self.rows if not _is_empty(r.get(key))]
        without_val = [r for r in self.rows if _is_empty(r.get(key))]
        with_val.sort(key=lambda r: r.get(key), reverse=self.sort_reverse)
        rows = with_val + without_val  # empty values always last
        keys = [c[0] for c in self.columns_spec]
        for r in rows:
            self.insert("", "end", iid=str(r.get("id", id(r))),
                        values=tuple(self.display_fn(r, k) for k in keys))
        for k, label, *_ in self.columns_spec:
            arrow = ""
            if k == self.sort_key_col:
                arrow = " ▼" if self.sort_reverse else " ▲"
            self.heading(k, text=label + arrow)


class SetsWindow(tk.Tk):
    COLUMNS = [
        ("name", "Set", 320, "w", "text"),
        ("abbreviation", "Abbr", 70, "w", "text"),
        ("published_on", "Released", 100, "w", "text"),
        ("product_count", "Products", 80, "e", "number"),
    ]

    def __init__(self):
        super().__init__()
        self.title("MTG Token Pricer — Sets")
        self.geometry("640x520")
        self.minsize(500, 360)

        self.all_sets: list[dict] = []
        self.token_windows: dict[int, "TokensWindow"] = {}

        self._build_ui()
        self._load_sets_async()

    def _build_ui(self):
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")

        ttk.Label(top, text="Filter:").pack(side="left")
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *_: self._apply_filter())
        ent = ttk.Entry(top, textvariable=self.filter_var, width=30)
        ent.pack(side="left", padx=(4, 8))
        ent.focus_set()

        self.load_btn = ttk.Button(top, text="Load cards", command=self._open_tokens_window, state="disabled")
        self.load_btn.pack(side="left")

        self.status_var = tk.StringVar(value="Loading sets…")
        ttk.Label(top, textvariable=self.status_var, foreground="#666").pack(side="right")

        body = ttk.Frame(self, padding=(8, 0, 8, 8))
        body.pack(fill="both", expand=True)

        self.tree = SortableTree(body, self.COLUMNS, "published_on", self._cell)
        self.tree.sort_reverse = True  # newest first
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._on_select())
        self.tree.bind("<Double-1>", lambda e: self._open_tokens_window())
        self.tree.bind("<Return>", lambda e: self._open_tokens_window())

        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")

    @staticmethod
    def _cell(row: dict, key: str):
        v = row.get(key)
        if v is None or v == "":
            return "—"
        return v

    def _load_sets_async(self):
        def work():
            try:
                sets = fetch_sets()
            except Exception as exc:
                self.after(0, lambda: self.status_var.set(f"Failed to load sets: {exc}"))
                return
            self.after(0, lambda: self._on_sets_loaded(sets))
        threading.Thread(target=work, daemon=True).start()

    def _on_sets_loaded(self, sets: list[dict]):
        self.all_sets = sets
        age = cache_age_seconds(f"{API_BASE}/{MTG_CAT}/sets")
        self.status_var.set(f"{len(sets)} sets ({fmt_age(age)}) — type to filter, Enter or double-click to open")
        self._apply_filter()

    def _apply_filter(self):
        q = self.filter_var.get().strip().lower()
        if not q:
            rows = list(self.all_sets)
        else:
            rows = [s for s in self.all_sets
                    if q in (s.get("name") or "").lower()
                    or q in (s.get("abbreviation") or "").lower()]
        self.tree.set_rows(rows)
        if rows and not self.tree.selection():
            first = self.tree.get_children()
            if first:
                self.tree.selection_set(first[0])
                self.tree.focus(first[0])

    def _on_select(self):
        self.load_btn.configure(state="normal" if self.tree.selection() else "disabled")

    def _selected_set(self) -> dict | None:
        sel = self.tree.selection()
        if not sel:
            return None
        try:
            sid = int(sel[0])
        except ValueError:
            return None
        return next((s for s in self.all_sets if s.get("id") == sid), None)

    def _open_tokens_window(self):
        s = self._selected_set()
        if not s:
            return
        sid = s["id"]
        existing = self.token_windows.get(sid)
        if existing and existing.winfo_exists():
            existing.deiconify()
            existing.lift()
            existing.focus_force()
            return
        win = TokensWindow(self, s)
        self.token_windows[sid] = win
        win.protocol("WM_DELETE_WINDOW", lambda w=win, k=sid: self._close_token_window(k, w))

    def _close_token_window(self, sid: int, win: "TokensWindow"):
        self.token_windows.pop(sid, None)
        win.destroy()


class TokensWindow(tk.Toplevel):
    COLUMNS = [
        ("name", "Name", 280, "w", "text"),
        ("number", "#", 60, "w", "text"),
        ("market", "Market", 90, "e", "number"),
        ("low", "Low", 90, "e", "number"),
        ("foil_market", "Foil Market", 100, "e", "number"),
        ("foil_low", "Foil Low", 90, "e", "number"),
    ]

    TOKEN_FILTERS = ("Both", "Single-sided", "Double-sided")
    ART_FILTERS = ("Both", "Gold-stamped", "Regular")

    def __init__(self, parent, set_obj: dict):
        super().__init__(parent)
        self.set_obj = set_obj
        self.set_id = set_obj["id"]
        self.set_name = set_obj.get("name", "?")
        self.title(f"Cards — {self.set_name}")
        self.geometry("1080x560")
        self.minsize(820, 400)
        self.all_rows: list[dict] = []
        self._row_by_id: dict[int, dict] = {}
        self._photo_ref = None         # keep a strong reference to PhotoImage
        self._current_image_id = None  # for ignoring stale image fetches
        self._showing_face = 0         # 0 = front, 1 = back
        self._faces_cache: dict[int, tuple[str | None, str | None]] = {}

        self._build_ui()
        self._load_async(force_refresh=False)

    def _build_ui(self):
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")

        ttk.Label(top, text=self.set_name, font=("", 11, "bold")).pack(side="left")
        abbr = self.set_obj.get("abbreviation")
        if abbr:
            ttk.Label(top, text=f"({abbr})", foreground="#666").pack(side="left", padx=(4, 0))

        ttk.Label(top, text="Show:").pack(side="left", padx=(16, 4))
        self.face_var = tk.StringVar(value=self.TOKEN_FILTERS[0])
        self.face_combo = ttk.Combobox(
            top, textvariable=self.face_var, values=self.TOKEN_FILTERS,
            state="readonly", width=14,
        )
        self.face_combo.pack(side="left")
        self.face_combo.bind("<<ComboboxSelected>>", lambda e: self._apply_filter())

        self.refresh_btn = ttk.Button(top, text="Refresh", command=lambda: self._load_async(force_refresh=True))
        self.refresh_btn.pack(side="right")

        self.status_var = tk.StringVar(value="Loading…")
        ttk.Label(top, textvariable=self.status_var, foreground="#666").pack(side="right", padx=(0, 12))

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        left = ttk.Frame(paned)
        paned.add(left, weight=3)

        self.tree = SortableTree(left, self.COLUMNS, "market", self._cell)
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._on_token_select())

        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")

        right = ttk.Frame(paned, padding=8)
        paned.add(right, weight=1)

        self.image_caption_var = tk.StringVar(value="Select a card")
        # Fixed-height frame keeps the image from shifting up/down as the
        # caption grows or shrinks (long names, face indicator, etc).
        caption_box = ttk.Frame(right, height=44)
        caption_box.pack(side="top", fill="x", pady=(0, 8))
        caption_box.pack_propagate(False)
        ttk.Label(
            caption_box, textvariable=self.image_caption_var,
            wraplength=IMAGE_THUMB[0], justify="center", anchor="n",
        ).pack(fill="both", expand=True)

        self.image_label = ttk.Label(
            right, anchor="n", justify="center", foreground="#888",
            text="—", width=int(IMAGE_THUMB[0] / 7),
        )
        self.image_label.pack(side="top", fill="both", expand=True)
        if Image is None:
            self.image_label.configure(
                text="Install Pillow to view card images:\n\npip install Pillow"
            )

        # Flip button is packed/unpacked dynamically by _show_image — only
        # appears for double-sided tokens whose back face was resolvable.
        self.flip_btn = ttk.Button(right, text="Flip ↻", command=self._on_flip)

    @staticmethod
    def _cell(row: dict, key: str):
        v = row.get(key)
        if key in ("market", "low", "foil_market", "foil_low"):
            return fmt_price(v)
        return v if v not in (None, "") else "—"

    def _load_async(self, force_refresh: bool):
        self.refresh_btn.configure(state="disabled")
        self.status_var.set("Refreshing…" if force_refresh else "Loading…")
        sid = self.set_id

        set_abbr = self.set_obj.get("abbreviation")

        def work():
            try:
                products = fetch_set_products(sid, force_refresh=force_refresh)
                prices = fetch_set_pricing(sid, force_refresh=force_refresh)
                rows = merge_tokens_with_prices(products, prices, set_abbr=set_abbr)
                age = pricing_cache_age(sid)
            except Exception as exc:
                self.after(0, lambda: self._on_failed(exc))
                return
            self.after(0, lambda: self._on_loaded(rows, age))
        threading.Thread(target=work, daemon=True).start()

    def _on_failed(self, exc: Exception):
        self.refresh_btn.configure(state="normal")
        self.status_var.set(f"Failed: {exc}")
        messagebox.showerror("Load failed", str(exc), parent=self)

    def _on_loaded(self, rows: list[dict], pricing_age: float | None):
        self.refresh_btn.configure(state="normal")
        self.all_rows = rows
        self._row_by_id = {r["id"]: r for r in rows if r.get("id") is not None}
        self.pricing_age = pricing_age

        # Swap the filter options based on whether this is a token set or
        # an Art Series set. Default to TOKEN_FILTERS for empty/mixed sets.
        is_art = bool(rows) and all(r.get("rarity") == "S" for r in rows)
        new_filters = self.ART_FILTERS if is_art else self.TOKEN_FILTERS
        if tuple(self.face_combo.cget("values")) != new_filters:
            self.face_combo.configure(values=new_filters)
            self.face_var.set(new_filters[0])
        self._apply_filter()

    def _apply_filter(self):
        mode = self.face_var.get()
        if mode == "Single-sided":
            rows = [r for r in self.all_rows if not r.get("double_sided")]
        elif mode == "Double-sided":
            rows = [r for r in self.all_rows if r.get("double_sided")]
        elif mode == "Gold-stamped":
            rows = [r for r in self.all_rows if r.get("gold_stamped")]
        elif mode == "Regular":
            rows = [r for r in self.all_rows if not r.get("gold_stamped")]
        else:
            rows = list(self.all_rows)
        self.status_var.set(
            f"{len(rows)} of {len(self.all_rows)} card(s) — pricing {fmt_age(self.pricing_age)}"
        )
        self.tree.set_rows(rows)

    def _on_token_select(self):
        sel = self.tree.selection()
        if not sel:
            return
        try:
            tid = int(sel[0])
        except ValueError:
            return
        row = self._row_by_id.get(tid)
        if row:
            self._show_image(row)

    def _show_image(self, row: dict):
        self._current_image_id = row.get("id")
        self._showing_face = 0
        self.flip_btn.pack_forget()

        if Image is None:
            self.image_caption_var.set(row.get("name", ""))
            return  # placeholder text already shown in _build_ui

        self._update_caption(row)

        cached = self._faces_cache.get(row["id"])
        if cached:
            front_url, back_url = cached
            self._apply_resolved_faces(row, front_url, back_url)
            return

        # No cached resolution — show a loading state and kick off Scryfall.
        self._photo_ref = None
        self.image_label.configure(image="", text="Loading…")
        self._resolve_faces_async(row)

    def _apply_resolved_faces(self, row: dict, front_url: str | None, back_url: str | None):
        if row.get("double_sided") and back_url:
            self.flip_btn.pack(side="top", pady=(8, 0))
        if front_url:
            self._load_face_image(row["id"], front_url, face_index=0)
        else:
            self._photo_ref = None
            self.image_label.configure(image="", text="(no image found)")

    def _update_caption(self, row: dict):
        self.image_caption_var.set(row.get("name", ""))
        if row.get("double_sided"):
            face_label = "Back" if self._showing_face == 1 else "Front"
            self.flip_btn.configure(text=f"Flip ↻ ({face_label})")
        else:
            self.flip_btn.configure(text="Flip ↻")

    def _load_face_image(self, token_id: int, url: str | None, face_index: int):
        if not url:
            self._photo_ref = None
            self.image_label.configure(image="", text="(no image available)")
            return
        self._photo_ref = None
        self.image_label.configure(image="", text="Loading…")

        def work():
            try:
                data = fetch_image_bytes(url)
            except Exception as exc:
                self.after(0, lambda: self._on_image_failed(token_id, face_index, exc))
                return
            self.after(0, lambda: self._on_image_loaded(token_id, face_index, data))
        threading.Thread(target=work, daemon=True).start()

    def _on_image_loaded(self, token_id: int, face_index: int, data: bytes):
        if self._current_image_id != token_id or self._showing_face != face_index:
            return  # selection or face changed while fetching
        try:
            img = Image.open(io.BytesIO(data))
            img.thumbnail(IMAGE_THUMB)
            img = round_card_corners(img, bg_rgb=self._panel_bg_rgb())
            photo = ImageTk.PhotoImage(img)
        except Exception as exc:
            self.image_label.configure(image="", text=f"(decode error: {exc})")
            return
        self._photo_ref = photo
        self.image_label.configure(image=photo, text="")

    def _panel_bg_rgb(self) -> tuple[int, int, int]:
        """Resolve the actual background color of the image label so masked
        corners blend in seamlessly across themes.
        """
        color = ""
        try:
            color = self.image_label.cget("background") or ""
            if not color:
                color = ttk.Style(self).lookup("TLabel", "background") or ""
        except Exception:
            pass
        if not color:
            color = "SystemButtonFace"
        try:
            r, g, b = self.image_label.winfo_rgb(color)
            return (r // 256, g // 256, b // 256)
        except Exception:
            return (240, 240, 240)

    def _on_image_failed(self, token_id: int, face_index: int, exc: Exception):
        if self._current_image_id != token_id or self._showing_face != face_index:
            return
        self._photo_ref = None
        self.image_label.configure(image="", text=f"(image failed: {exc})")

    def _resolve_faces_async(self, row: dict):
        target_id = row["id"]

        def work():
            try:
                urls = resolve_token_face_urls(row)
            except Exception:
                urls = (row.get("image_url"), None)
            self.after(0, lambda: self._on_faces_resolved(target_id, urls))
        threading.Thread(target=work, daemon=True).start()

    def _on_faces_resolved(self, token_id: int, urls: tuple[str | None, str | None]):
        self._faces_cache[token_id] = urls
        if self._current_image_id != token_id:
            return
        row = self._row_by_id.get(token_id) or {}
        front, back = urls
        self._apply_resolved_faces(row, front, back)

    def _on_flip(self):
        tid = self._current_image_id
        if tid is None:
            return
        urls = self._faces_cache.get(tid)
        if not urls or not urls[1]:
            return
        row = self._row_by_id.get(tid)
        if not row:
            return
        self._showing_face = 1 - self._showing_face
        self._update_caption(row)
        url = urls[self._showing_face]
        self._load_face_image(tid, url, face_index=self._showing_face)


if __name__ == "__main__":
    SetsWindow().mainloop()
