"""MTG token pricer — browse tokens by set with TCGplayer prices.

Uses the Open TCG API at https://tcgtracking.com/tcgapi/ (no auth required).
"""

import hashlib
import json
import os
import threading
import time
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import messagebox, ttk

API_BASE = "https://tcgtracking.com/tcgapi/v1"
MTG_CAT = 1
TOKEN_RARITY = "T"

CACHE_DIR = Path(__file__).resolve().parent / "cache"
TTL_SETS = 24 * 3600          # set list: 1 day
TTL_PRODUCTS = 30 * 24 * 3600  # product catalog per set: 30 days (rarely changes)
TTL_PRICING = 12 * 3600        # pricing per set: 12 hours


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

    req = urllib.request.Request(url, headers={"User-Agent": "TokenPricer/1.0"})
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


def merge_tokens_with_prices(products: list[dict], prices: dict) -> list[dict]:
    rows = []
    for p in products:
        if p.get("rarity") != TOKEN_RARITY:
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
            "double_sided": " // " in name,
            "market": normal.get("market"),
            "low": normal.get("low"),
            "foil_market": foil.get("market"),
            "foil_low": foil.get("low"),
        })
    return rows


def fmt_price(v) -> str:
    return f"${v:.2f}" if isinstance(v, (int, float)) else "—"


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

        self.load_btn = ttk.Button(top, text="Load tokens", command=self._open_tokens_window, state="disabled")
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
        ("name", "Token", 280, "w", "text"),
        ("number", "#", 60, "w", "text"),
        ("market", "Market", 90, "e", "number"),
        ("low", "Low", 90, "e", "number"),
        ("foil_market", "Foil Market", 100, "e", "number"),
        ("foil_low", "Foil Low", 90, "e", "number"),
    ]

    FACE_FILTERS = ("Both", "Single-sided", "Double-sided")

    def __init__(self, parent, set_obj: dict):
        super().__init__(parent)
        self.set_obj = set_obj
        self.set_id = set_obj["id"]
        self.set_name = set_obj.get("name", "?")
        self.title(f"Tokens — {self.set_name}")
        self.geometry("820x520")
        self.minsize(600, 360)
        self.all_rows: list[dict] = []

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
        self.face_var = tk.StringVar(value=self.FACE_FILTERS[0])
        face_combo = ttk.Combobox(
            top, textvariable=self.face_var, values=self.FACE_FILTERS,
            state="readonly", width=14,
        )
        face_combo.pack(side="left")
        face_combo.bind("<<ComboboxSelected>>", lambda e: self._apply_filter())

        self.refresh_btn = ttk.Button(top, text="Refresh", command=lambda: self._load_async(force_refresh=True))
        self.refresh_btn.pack(side="right")

        self.status_var = tk.StringVar(value="Loading tokens…")
        ttk.Label(top, textvariable=self.status_var, foreground="#666").pack(side="right", padx=(0, 12))

        body = ttk.Frame(self, padding=(8, 0, 8, 8))
        body.pack(fill="both", expand=True)

        self.tree = SortableTree(body, self.COLUMNS, "market", self._cell)
        self.tree.pack(side="left", fill="both", expand=True)

        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")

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

        def work():
            try:
                products = fetch_set_products(sid, force_refresh=force_refresh)
                prices = fetch_set_pricing(sid, force_refresh=force_refresh)
                rows = merge_tokens_with_prices(products, prices)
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
        self.pricing_age = pricing_age
        self._apply_filter()

    def _apply_filter(self):
        mode = self.face_var.get()
        if mode == "Single-sided":
            rows = [r for r in self.all_rows if not r.get("double_sided")]
        elif mode == "Double-sided":
            rows = [r for r in self.all_rows if r.get("double_sided")]
        else:
            rows = list(self.all_rows)
        self.status_var.set(
            f"{len(rows)} of {len(self.all_rows)} token(s) — pricing {fmt_age(self.pricing_age)}"
        )
        self.tree.set_rows(rows)


if __name__ == "__main__":
    SetsWindow().mainloop()
