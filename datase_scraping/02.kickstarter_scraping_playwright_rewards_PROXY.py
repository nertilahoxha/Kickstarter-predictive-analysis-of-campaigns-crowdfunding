"""
Kickstarter Rewards Scraper (Playwright, async + parallel)
"""
import os, re, csv, json, math, asyncio, random, time
from pathlib import Path
from typing import List, Tuple, Optional
from collections import deque
import pandas as pd
import numpy as np

from playwright.async_api import async_playwright, TimeoutError as PWTimeout

# ------------------------------------------------------------
# Config I/O 
# ------------------------------------------------------------
INPUT_CSV  = r"dataset\03.dataset_cutoff50k\Kickstarter_2024-12_urls_dicotomico_50k.csv"   
OUTPUT_CSV = r"dataset\02.dataset_dicotomico\rewards_scraping\30000-40000\Kickstarter_2024-12_rewards_dicotomico_30000-33000.csv"
Path(os.path.dirname(OUTPUT_CSV) or ".").mkdir(parents=True, exist_ok=True)

# Avvio da riga specifica
START_FROM_ROW = 30000
END_ROW = 33000

# Parallellizzazione
MAX_CONCURRENCY = 6
REQUEST_DELAY   = (0.6, 1.4)

# --- RIMOSSO vecchio retry su 0 rewards ---
# MAX_RETRIES_ON_ZERO = 2
# BACKOFF_RANGE_SEC   = (1.5, 3.5)

# Limite richieste/minuto (rolling window)
MAX_REQUESTS_PER_MIN = 100

# Timeouts (ms)
TIMEOUT_DOM_READY   = 15_000
TIMEOUT_REWARDS     = 14_000
TIMEOUT_NETWORKIDLE = 8_000

HEADER = [
    "id","rewards_count","min_amount","max_amount","median_amount","q1_amount","q3_amount",
    "mean_amount","var_amount","currency","reward_amounts"
]

# ============================================================
# PROXY / ROTATION / COOLDOWN
# ============================================================
PROXY_ENABLED = True

# Decodo credentials 
DECO_HOST     = "dc.decodo.com"
DECO_USERNAME = "***"
DECO_PASSWORD = "***"
DECO_PORTS    = list(range(10067, 10100))  # lista proxy

# Modalità di rotazione:
#   - "per_block": ruota ogni PROXY_ROTATE_EVERY_TASKS task
#   - "per_requests": ruota ogni PROXY_ROTATE_EVERY_REQUESTS richieste globali
PROXY_ROTATION_MODE            = "per_block"
PROXY_ROTATE_EVERY_TASKS       = max(1, MAX_CONCURRENCY)
PROXY_ROTATE_EVERY_REQUESTS    = 120

# Cooldown (attesa) quando si cambia proxy
PROXY_COOLDOWN_SEC = (4.0, 9.0)

# Costruzione pool proxy
_PROXY_POOL = [{
    "server": f"http://{DECO_HOST}:{port}",
    "username": DECO_USERNAME,
    "password": DECO_PASSWORD
} for port in DECO_PORTS]

if not _PROXY_POOL:
    PROXY_ENABLED = False

# Gestore rotazione con cooldown
class ProxyManager:
    def __init__(self, pool, mode, every_tasks, every_requests, cooldown_range):
        self.pool = pool
        self.mode = mode
        self.every_tasks = max(1, int(every_tasks))
        self.every_requests = max(1, int(every_requests))
        self.cooldown_range = cooldown_range
        self._lock = asyncio.Lock()
        self._current_index = None  # ultimo indice usato

    async def choose(self, task_idx: int, requests_so_far: int) -> Optional[dict]:
        if not PROXY_ENABLED or not self.pool:
            return None

        # Decidi indice in base alla modalità
        if self.mode == "per_requests":
            block = requests_so_far // self.every_requests  # 0,1,2...
        else:  # "per_block" (default)
            block = (task_idx - 1) // self.every_tasks

        target_index = block % len(self.pool)

        # Se cambia proxy, applica cooldown una sola volta in modo thread-safe
        async with self._lock:
            if self._current_index is None:
                self._current_index = target_index
            elif target_index != self._current_index:
                sleep_for = random.uniform(*self.cooldown_range)
                await asyncio.sleep(sleep_for)
                self._current_index = target_index

            return self.pool[self._current_index]

    async def choose_alt(self) -> Optional[dict]:
        """forza il proxy successivo (round-robin), con cooldown."""
        if not PROXY_ENABLED or not self.pool:
            return None
        async with self._lock:
            if self._current_index is None:
                self._current_index = 0
            next_index = (self._current_index + 1) % len(self.pool)
            sleep_for = random.uniform(*self.cooldown_range)
            await asyncio.sleep(sleep_for)
            self._current_index = next_index
            return self.pool[self._current_index]

    async def choose_alt_avoid(self, tried_servers: set) -> Optional[dict]:
        """# MOD AVOID: scegli il prossimo proxy saltando quelli già provati per questa riga."""
        if not PROXY_ENABLED or not self.pool:
            return None
        async with self._lock:
            start = 0 if self._current_index is None else (self._current_index + 1) % len(self.pool)
            for k in range(len(self.pool)):
                idx = (start + k) % len(self.pool)
                cand = self.pool[idx]
                if cand["server"] not in tried_servers:
                    sleep_for = random.uniform(*self.cooldown_range)
                    await asyncio.sleep(sleep_for)
                    self._current_index = idx
                    return cand
            # se li abbiamo già provati tutti, comunque passa al successivo “naturale”
            next_index = (start + 1) % len(self.pool)
            sleep_for = random.uniform(*self.cooldown_range)
            await asyncio.sleep(sleep_for)
            self._current_index = next_index
            return self.pool[self._current_index]

# ============================================================
# UA random per context
# ============================================================
USER_AGENTS_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Edg/121.0 Chrome/121 Safari/537.36",
]
def pick_user_agent() -> str:
    return random.choice(USER_AGENTS_POOL)

# ============================================================
# Utility
# ============================================================
def ensure_writer(path: str):
    exists = os.path.isfile(path)
    f = open(path, "a", newline="", encoding="utf-8")
    w = csv.writer(f)
    if not exists:
        w.writerow(HEADER)
        f.flush()
    return f, w

def normalize_amount(txt: str) -> Tuple[Optional[float], Optional[str]]:
    if not txt:
        return None, None
    t = (txt or "").replace("\xa0", " ").strip()
    mnum = re.search(r"([0-9][0-9\.\,\s]*)", t)
    if not mnum:
        return None, None
    raw = mnum.group(1)
    num = raw.replace(".", "").replace(" ", "").replace(",", ".")
    try:
        val = float(num)
    except Exception:
        return None, None

    upper = t.upper()
    token_map = {
        "USD": ["USD", "$"], "EUR": ["EUR", "€"], "GBP": ["GBP", "£"], "CAD": ["CAD", "C$"],
        "AUD": ["AUD", "A$"], "NZD": ["NZD", "NZ$"], "JPY": ["JPY", "JP¥", "¥"], "HKD": ["HKD", "HK$"],
        "SGD": ["SGD", "S$"], "MXN": ["MXN"], "PLN": ["PLN"], "SEK": ["SEK"], "NOK": ["NOK"],
        "DKK": ["DKK"], "CHF": ["CHF"], "CZK": ["CZK"], "HUF": ["HUF"], "RON": ["RON"],
        "TRY": ["TRY"], "ZAR": ["ZAR"], "BRL": ["BRL", "R$"], "ILS": ["ILS"], "INR": ["INR", "₹"],
        "KRW": ["KRW", "₩"], "TWD": ["TWD", "NT$"], "PEN": ["PEN"],
    }
    cur = None
    for iso, toks in token_map.items():
        if any(tok and tok in upper for tok in toks):
            cur = iso
            break
    if not cur and "$" in t:
        cur = "USD"
    return val, cur

def fallback_id_from_url(url: str) -> Optional[int]:
    m = re.search(r"(?:/projects/|[?&]id=)(\d{6,})", url)
    try:
        return int(m.group(1)) if m else None
    except Exception:
        return None

PRICE_CANDIDATES = [
    "p.support-700.type-18.m0.shrink0",
    "p.support-700.type-18.m0",
    "p.support-700",
    "header p",
    "header span",
    "header div",
]
REWARD_CARD_SEL = "article[data-test-id^='reward'], article[data-testid^='reward'], article"

async def extract_rewards_from_page(page) -> Tuple[List[float], Optional[str]]:
    amounts, seen_cur = [], []
    cards = await page.query_selector_all(REWARD_CARD_SEL)
    for c in cards:
        price_el = None
        for sel in PRICE_CANDIDATES:
            price_el = await c.query_selector(sel)
            if price_el:
                break
        txt = (await price_el.text_content()) .strip() if price_el else ""
        val, cur = normalize_amount(txt)
        if val is not None:
            amounts.append(val)
            if cur:
                seen_cur.append(cur)
    currency = max(set(seen_cur), key=seen_cur.count) if seen_cur else None
    return amounts, currency

async def accept_cookies_if_present(page):
    selectors = [
        "button:has-text('Accetta')",
        "button:has-text('Accetta tutto')",
        "button:has-text('Accept all')",
        "button:has-text('Allow all')",
    ]
    for sel in selectors:
        try:
            btn = await page.wait_for_selector(sel, timeout=1500)
            if btn:
                await btn.click()
                await page.wait_for_timeout(300)
                break
        except PWTimeout:
            pass

# ============================================================
# RateLimiter con contatore globale richieste
# ============================================================
class RateLimiter:
    def __init__(self, max_calls: int, period: float):
        self.max_calls = max_calls
        self.period = period
        self._events = deque()
        self._lock = asyncio.Lock()
        self.total_calls = 0

    async def acquire(self):
        async with self._lock:
            now = asyncio.get_event_loop().time()
            while self._events and (now - self._events[0]) > self.period:
                self._events.popleft()
            if len(self._events) >= self.max_calls:
                sleep_for = self.period - (now - self._events[0])
            else:
                sleep_for = 0.0

        if sleep_for > 0:
            await asyncio.sleep(sleep_for)

        async with self._lock:
            now = asyncio.get_event_loop().time()
            while self._events and (now - self._events[0]) > self.period:
                self._events.popleft()
            self._events.append(now)
            self.total_calls += 1

async def limited_goto(page, url, limiter, **kwargs):
    await limiter.acquire()
    return await page.goto(url, **kwargs)

async def limited_reload(page, limiter, **kwargs):
    await limiter.acquire()
    return await page.reload(**kwargs)

# ============================================================
async def goto_and_hydrate_rewards(page, url: str, limiter: RateLimiter) -> Tuple[List[float], Optional[str]]:
    await limited_goto(page, url, limiter, wait_until="domcontentloaded", timeout=TIMEOUT_DOM_READY)
    await accept_cookies_if_present(page)

    if not url.rstrip("/").endswith("rewards"):
        proj = url.rstrip("/")
        if not proj.endswith("/rewards"):
            proj = re.sub(r"/rewards/?$", "", proj)
            await limited_goto(page, proj, limiter, wait_until="domcontentloaded", timeout=TIMEOUT_DOM_READY)
            await accept_cookies_if_present(page)
            try:
                tab = await page.wait_for_selector("a.project-nav__link:has-text('Ricompense'), a.project-nav__link:has-text('Rewards')", timeout=2500)
                if tab:
                    await tab.click()
                    await page.wait_for_load_state("networkidle", timeout=TIMEOUT_NETWORKIDLE)
            except PWTimeout:
                pass

    try:
        await page.wait_for_selector(REWARD_CARD_SEL, timeout=TIMEOUT_REWARDS)
    except PWTimeout:
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await page.wait_for_timeout(800)

    vals, cur = await extract_rewards_from_page(page)
    return vals, cur

def compute_stats(vals: List[float]):
    if not vals:
        return [0, None, None, None, None, None, None, None]
    s = pd.Series(vals, dtype=float)
    rewards_count = int(s.size)
    mn = float(s.min()) if rewards_count else None
    mx = float(s.max()) if rewards_count else None
    median = float(s.median()) if rewards_count else None
    q1 = float(s.quantile(0.25)) if rewards_count else None
    q3 = float(s.quantile(0.75)) if rewards_count else None
    mean = float(s.mean()) if rewards_count else None
    var = float(s.var(ddof=1)) if rewards_count > 1 else (0.0 if rewards_count == 1 else None)
    return [rewards_count, mn, mx, median, q1, q3, mean, var]

_print_lock = asyncio.Lock()

async def worker(sem, browser, row, writer, out_file, idx, total, limiter: RateLimiter, proxy_mgr: ProxyManager):
    async with sem:
        src_id = None
        if "id" in row and pd.notna(row["id"]):
            try:
                src_id = int(row["id"])
            except Exception:
                src_id = str(row["id"]).strip()

        url = str(row["urls_rewards"]).strip() if pd.notna(row["urls_rewards"]) else None
        if not url or not url.startswith("http"):
            writer.writerow([src_id, 0, None, None, None, None, None, None, None, None, json.dumps([])])
            out_file.flush()
            async with _print_lock:
                print(f"[{idx}/{total}] id={src_id} URL non valido → rewards=0")
            return

        if not url.rstrip("/").endswith("rewards"):
            url = url.rstrip("/") + "/rewards"

        if not src_id:
            fid = fallback_id_from_url(url)
            if fid:
                src_id = fid

        # ========== MOD ZERO→PROXY(30): cambia IP finché rewards>0, poi stop; max 30 tentativi ==========##############################################
        MAX_ZERO_ATTEMPTS = 5
        attempt = 0
        success = False
        last_stats = None
        last_currency = None
        last_vals_json = json.dumps([])

        tried_servers = set()  # MOD AVOID: proxy già provati su questa riga

        while attempt < MAX_ZERO_ATTEMPTS:
            attempt += 1

            # 1° tentativo: rotazione standard; successivi: scegli proxy evitando quelli già provati
            if attempt == 1:
                proxy = await proxy_mgr.choose(task_idx=idx, requests_so_far=limiter.total_calls)
            else:
                proxy = await proxy_mgr.choose_alt_avoid(tried_servers)

            if proxy:
                tried_servers.add(proxy["server"])

            ua = pick_user_agent()
            ctx_kwargs = dict(
                locale="it-IT",
                user_agent=ua,
                viewport={"width": 1366, "height": 900}
            )
            if proxy:
                ctx_kwargs["proxy"] = {"server": proxy["server"], "username": proxy["username"], "password": proxy["password"]}

            ctx = await browser.new_context(**ctx_kwargs)
            page = await ctx.new_page()

            try:
                vals, cur = await goto_and_hydrate_rewards(page, url, limiter)
                stats = compute_stats(vals)

                rewards_count = stats[0]
                last_stats = stats
                last_currency = cur
                last_vals_json = json.dumps(vals, ensure_ascii=False)

                async with _print_lock:
                    print(f"[{idx}/{total}] id={src_id} try={attempt}/{MAX_ZERO_ATTEMPTS} "
                          f"rewards={rewards_count} min={stats[1]} max={stats[2]} | proxy={(proxy['server'] if proxy else 'NONE')}")

                if rewards_count and rewards_count > 0:
                    success = True
                    break  # abbiamo un valore > 0, passiamo alla riga successiva

                # se 0 → il while continua, cambiando IP al prossimo giro

            except Exception as e:
                # errori: continuiamo comunque (verranno contati dentro i 30 tentativi)
                async with _print_lock:
                    print(f"[{idx}/{total}] id={src_id} try={attempt}/{MAX_ZERO_ATTEMPTS} "
                          f"ERROR ({e.__class__.__name__}) | proxy={(proxy['server'] if proxy else 'NONE')}")
                # non settiamo success: si va avanti finché si esauriscono i tentativi

            finally:
                await page.close()
                await ctx.close()
                await asyncio.sleep(random.uniform(*REQUEST_DELAY))
        # ========== FINE MOD ZERO→PROXY(30) ==========

        # scrittura risultato (successo o 0 dopo 30 tentativi)
        if not success:
            if last_stats is None:
                last_stats = [0, None, None, None, None, None, None, None]
                last_currency = None
                last_vals_json = json.dumps([])
        row_vals = [src_id] + last_stats + [last_currency, last_vals_json]
        writer.writerow(row_vals)
        out_file.flush()

async def main():
    if not os.path.isfile(INPUT_CSV):
        print(f"File sorgente non trovato: {INPUT_CSV}")
        return

    try:
        df = pd.read_csv(INPUT_CSV, dtype={"id": "Int64"})
    except Exception:
        df = pd.read_csv(INPUT_CSV)
    if "urls_rewards" not in df.columns:
        print("Colonna 'urls_rewards' non trovata.")
        return

    if START_FROM_ROW and END_ROW:
        df = df.iloc[START_FROM_ROW - 1 : END_ROW].reset_index(drop=True)
    elif START_FROM_ROW and START_FROM_ROW > 1:
        df = df.iloc[START_FROM_ROW - 1 : ].reset_index(drop=True)
    elif END_ROW:
        df = df.iloc[:END_ROW].reset_index(drop=True)

    print(f"Righe elaborate: {len(df)} (da {START_FROM_ROW} a {END_ROW or 'fine'})")



    out_f, out_w = ensure_writer(OUTPUT_CSV)
    total = len(df)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    limiter = RateLimiter(MAX_REQUESTS_PER_MIN, 60.0)

    # istanzia manager rotazione/cooldown
    proxy_mgr = ProxyManager(
        pool=_PROXY_POOL,
        mode=PROXY_ROTATION_MODE,
        every_tasks=PROXY_ROTATE_EVERY_TASKS,
        every_requests=PROXY_ROTATE_EVERY_REQUESTS,
        cooldown_range=PROXY_COOLDOWN_SEC
    )

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=[
            "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage"
        ])
        tasks = []
        for i, r in df.iterrows():
            idx = i + 1
            tasks.append(worker(sem, browser, r, out_w, out_f, idx, total, limiter, proxy_mgr))
        await asyncio.gather(*tasks, return_exceptions=True)
        await browser.close()

    out_f.close()
    print("Fatto.")

if __name__ == "__main__":
    asyncio.run(main())
