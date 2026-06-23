"""
Kickstarter Media Counter (Story) - Playwright, async + parallel

  - photo_num: numero di foto nella sezione "Storia" (img + picture, esclusi poster/thumbnail video)
  - video_num: numero di video nella sezione "Storia" (video, iframe YouTube/Vimeo, wrapper player, e link con miniatura a YouTube/Vimeo)

Requisiti:
    pip install playwright pandas numpy
    playwright install chromium
"""

import os, re, csv, asyncio, random
from pathlib import Path
from typing import Tuple, Optional
from collections import deque
import pandas as pd

from playwright.async_api import async_playwright, TimeoutError as PWTimeout

# ------------------------------------------------------------
# Config I/O
# ------------------------------------------------------------
INPUT_CSV  = r"dataset_dicotomico\cutoff50k\Kickstarter_2024-12_urls_dicotomico_50k.csv"
OUTPUT_CSV = r"dataset_dicotomico\photo_video_scraping\Kickstarter_2024-12_photo_video_dicotomico_test.csv"
Path(os.path.dirname(OUTPUT_CSV) or ".").mkdir(parents=True, exist_ok=True)

# MOD: CSV dedicato alle righe con (photo_num=0 e video_num=0) – stessa struttura dell'output principale
ZERO_OUTPUT_CSV = r"dataset_dicotomico\photo_video_scraping\Kickstarter_2024-12_photo_video_dicotomico_test_ZERO.csv"
Path(os.path.dirname(ZERO_OUTPUT_CSV) or ".").mkdir(parents=True, exist_ok=True)

START_FROM_ROW = 1
END_TO_ROW = 10000

# Parallellizzazione
MAX_CONCURRENCY = 6
REQUEST_DELAY   = (0.6, 1.4)

# Limite richieste/minuto (rolling window)
MAX_REQUESTS_PER_MIN = 100

# Timeouts (ms)
TIMEOUT_DOM_READY    = 15_000
TIMEOUT_STORY_WAIT   = 14_000
TIMEOUT_NETWORKIDLE  = 8_000

# Attese media (ms)
WAIT_MEDIA_APPEAR_MS = 9_000
WAIT_AFTER_SCROLL_MS = 1_200

# Header output
HEADER = ["id", "state", "photo_num", "video_num"]

# ============================================================
# PROXY / ROTATION / COOLDOWN
# ============================================================
PROXY_ENABLED = True
DECO_HOST     = "dc.decodo.com"
DECO_USERNAME = "***"
DECO_PASSWORD = "***"
DECO_PORTS    = list(range(10001, 10051))

PROXY_ROTATION_MODE            = "per_block"
PROXY_ROTATE_EVERY_TASKS       = max(1, MAX_CONCURRENCY)
PROXY_ROTATE_EVERY_REQUESTS    = 120
PROXY_COOLDOWN_SEC = (4.0, 9.0)

_PROXY_POOL = [{
    "server": f"http://{DECO_HOST}:{port}",
    "username": DECO_USERNAME,
    "password": DECO_PASSWORD
} for port in DECO_PORTS]
if not _PROXY_POOL:
    PROXY_ENABLED = False

class ProxyManager:
    def __init__(self, pool, mode, every_tasks, every_requests, cooldown_range):
        self.pool = pool
        self.mode = mode
        self.every_tasks = max(1, int(every_tasks))
        self.every_requests = max(1, int(every_requests)) if every_requests else 1
        self.cooldown_range = cooldown_range
        self._lock = asyncio.Lock()
        self._current_index = None

    async def choose(self, task_idx: int, requests_so_far: int) -> Optional[dict]:
        if not PROXY_ENABLED or not self.pool:
            return None
        if self.mode == "per_requests":
            block = requests_so_far // self.every_requests
        else:
            block = (task_idx - 1) // self.every_tasks
        target_index = block % len(self.pool)
        async with self._lock:
            if self._current_index is None:
                self._current_index = target_index
            elif target_index != self._current_index:
                await asyncio.sleep(random.uniform(*self.cooldown_range))
                self._current_index = target_index
            return self.pool[self._current_index]

    async def choose_alt_avoid(self, tried_servers: set) -> Optional[dict]:
        if not PROXY_ENABLED or not self.pool:
            return None
        async with self._lock:
            start = 0 if self._current_index is None else (self._current_index + 1) % len(self.pool)
            for k in range(len(self.pool)):
                idx = (start + k) % len(self.pool)
                cand = self.pool[idx]
                if cand["server"] not in tried_servers:
                    await asyncio.sleep(random.uniform(*self.cooldown_range))
                    self._current_index = idx
                    return cand
            next_index = (start + 1) % len(self.pool)
            await asyncio.sleep(random.uniform(*self.cooldown_range))
            self._current_index = next_index
            return self.pool[self._current_index]

# ------------------------------------------------------------
# UA random
# ------------------------------------------------------------
USER_AGENTS_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Edg/121.0 Chrome/121 Safari/537.36",
]
def pick_user_agent() -> str:
    import random as _r
    return _r.choice(USER_AGENTS_POOL)

# ------------------------------------------------------------
# Utility I/O
# ------------------------------------------------------------
def ensure_writer(path: str):
    exists = os.path.isfile(path)
    f = open(path, "a", newline="", encoding="utf-8")
    w = csv.writer(f)
    if not exists:
        w.writerow(HEADER)
        f.flush()
    return f, w

# ------------------------------------------------------------
# RateLimiter
# ------------------------------------------------------------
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
            sleep_for = self.period - (now - self._events[0]) if len(self._events) >= self.max_calls else 0.0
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

# ------------------------------------------------------------
# Cookie/GDPR
# ------------------------------------------------------------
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

# ------------------------------------------------------------
# “Storia” – selezione root e conteggio
# ------------------------------------------------------------
STORY_SELECTORS = [
    "#story .rte__content",
    ".rte__content",
    ".story-content .rte__content",
    "#story",
    ".story-content",
    "section[data-test-id='story'] .rte__content",
    "section[data-test-id='story']",
    ".js-story",
]

# ===========================
# SCROLL ROBUSTO (3 vie)
# ===========================
async def smart_scroll(page, story_selector: str):
    """Scroll globale + wheel + scroll interno alla sezione 'Storia' + fallback; poi forzo lazy-image."""
    try:
        await page.evaluate("window.scrollTo(0, 0)")
        # 1) scroll globale
        await page.evaluate("""
            async () => {
                const total = document.body.scrollHeight;
                const steps = 10;
                for (let i = 0; i <= steps; i++) {
                    window.scrollTo(0, (total * i) / steps);
                    await new Promise(r => setTimeout(r, 400));
                }
            }
        """)
        # 2) wheel
        for _ in range(8):
            await page.mouse.wheel(0, 1400)
            await page.wait_for_timeout(350)
        await page.wait_for_timeout(600)
        # 3) scroll interno
        root = await page.query_selector(story_selector)
        if root:
            box = await root.bounding_box()
            if box:
                await page.mouse.move(box["x"] + box["width"]/2, box["y"] + 10)
                for _ in range(8):
                    await page.mouse.wheel(0, 1400)
                    await page.wait_for_timeout(300)
            await page.eval_on_selector(story_selector, """
                async el => {
                    const H = el.scrollHeight;
                    const steps = 8;
                    for (let i=0; i<=steps; i++){
                        el.scrollTop = (H * i) / steps;
                        await new Promise(r=>setTimeout(r, 400));
                    }
                }
            """)
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await page.wait_for_timeout(WAIT_AFTER_SCROLL_MS)
        # forza lazy-image
        if (await page.query_selector(story_selector)) is not None:
            await page.eval_on_selector(story_selector, """
                el => {
                    const imgs = el.querySelectorAll('img');
                    imgs.forEach(img => {
                        const ds = img.getAttribute('data-src');
                        const dss = img.getAttribute('data-srcset');
                        if (ds && !img.getAttribute('src')) img.setAttribute('src', ds);
                        if (dss && !img.getAttribute('srcset')) img.setAttribute('srcset', dss);
                    });
                }
            """)
            await page.wait_for_timeout(400)
    except Exception as e:
        print(f"Scroll error: {e}")

# --- attesa esplicita media nella root ---
async def wait_media_in_story(page, story_selector: str):
    try:
        sel = f"{story_selector} img, {story_selector} picture, {story_selector} video, {story_selector} iframe, " \
              f"{story_selector} figure.image, {story_selector} figure.video-upload, {story_selector} .video-player"
        await page.wait_for_selector(sel, timeout=WAIT_MEDIA_APPEAR_MS)
    except PWTimeout:
        pass

# --- pick migliore root se quella iniziale non contiene media
async def choose_better_story_root(page, current_root: str) -> str:
    candidates = [
        current_root,
        "#story .rte__content",
        ".rte__content",
        "section[data-test-id='story'] .rte__content",
        "section[data-test-id='story']",
        ".story-content .rte__content",
        ".story-content",
        ".js-story",
    ]
    best_root = current_root
    best_score = -1
    for sel in candidates:
        try:
            exists = await page.query_selector(sel)
            if not exists:
                continue
            score = await page.evaluate("""(s) => {
                const r = document.querySelector(s);
                if (!r) return -1;
                const imgs = r.querySelectorAll('img').length;
                const pics = r.querySelectorAll('picture').length;
                const vids = r.querySelectorAll('video, iframe, .video-player, figure.video-upload, .video-player-container, .video-wrapper').length;
                const ytlinks = r.querySelectorAll('a[href*="youtube.com"], a[href*="youtu.be"], a[href*="vimeo.com"]').length;
                return imgs + pics + vids + ytlinks;
            }""", sel)
            if score > best_score:
                best_score = score
                best_root = sel
        except Exception:
            continue
    return best_root


########################################################################################################################################à

async def goto_and_count_media(page, project_url: str, limiter: RateLimiter) -> Tuple[int, int]:
    proj = project_url.rstrip("/")
    proj = re.sub(r"/rewards/?$", "", proj)

    await limited_goto(page, proj, limiter, wait_until="domcontentloaded", timeout=TIMEOUT_DOM_READY)
    await accept_cookies_if_present(page)

    # porta su "Campagna" se non già selezionata
    try:
        tab = await page.wait_for_selector(
            "a.project-nav__link:has-text('Campagna'), a.project-nav__link:has-text('Campaign')",
            timeout=2500
        )
        if tab:
            await tab.click()
            await page.wait_for_load_state("networkidle", timeout=TIMEOUT_NETWORKIDLE)
    except PWTimeout:
        pass

    # trova una root plausibile
    found_root = None
    for sel in STORY_SELECTORS:
        try:
            if await page.query_selector(sel):
                found_root = sel
                break
        except Exception:
            continue

    if not found_root:
        await page.mouse.wheel(0, 1600)
        await page.wait_for_timeout(500)
        for sel in STORY_SELECTORS:
            try:
                if await page.query_selector(sel):
                    found_root = sel
                    break
            except Exception:
                continue

    if not found_root:
        return 0, 0

    # SCROLL + ATTESA MEDIA
    await smart_scroll(page, found_root)
    await wait_media_in_story(page, found_root)
    found_root = await choose_better_story_root(page, found_root)
    await page.wait_for_timeout(600)

    # ---- FOTO (Scenario C: conteggio semplificato) ----
    # MOD (Scenario C): ridotto a un conteggio “cheap” degli <img> nella root, escludendo solo i casi evidenti
    # (thumbnail/ancoraggi a YT/Vimeo o wrapper video). Meno filtri => meno overhead JS.
    img_count = await page.evaluate(
        """(sel) => {
            const root = document.querySelector(sel);
            if (!root) return 0;
            let n = 0;
            const imgs = root.querySelectorAll('img');
            imgs.forEach(img => {
                const anc = img.closest('a, .video-player, .video_upload, figure.video-upload, .video-player-container, .video-wrapper');
                if (anc) {
                    const href = (anc.getAttribute && anc.getAttribute('href')) || '';
                    const h = (href || '').toLowerCase();
                    if (h.includes('youtube.com') || h.includes('youtu.be') || h.includes('vimeo.com')) return; // exclude obvious video thumbs
                }
                n += 1;
            });
            return n;
        }""",
        found_root
    )

    # ---- VIDEO (conteggio semplificato) ----
    # MOD (Scenario C): niente parsing di ID/normalizzazione; contiamo <video>/<iframe> e i link YT/Vimeo con thumbnail.
    video_count = await page.evaluate(
        """(sel) => {
            const root = document.querySelector(sel);
            if (!root) return 0;
            const seen = new Set();

            // video/iframe nella sezione storia
            root.querySelectorAll('video, iframe').forEach(el => {
                let key = el.tagName.toLowerCase();
                const src = (el.getAttribute('src') || '').split('#')[0].split('?')[0];
                if (src) key += '|' + src;
                seen.add(key);
            });

            // link YT/Vimeo con miniatura (pattern comune)
            root.querySelectorAll('a[href*="youtube.com"], a[href*="youtu.be"], a[href*="vimeo.com"]').forEach(a => {
                if (a.querySelector('img, picture')) {
                    const href = (a.getAttribute('href') || '').split('#')[0].split('?')[0];
                    seen.add('link|' + href);
                }
            });

            return seen.size;
        }""",
        found_root
    )

    if img_count == 0 and video_count == 0:
        try:
            body_imgs = await page.evaluate("() => document.querySelectorAll('img').length")
            story_exists = await page.evaluate("(sel)=>!!document.querySelector(sel)", found_root)
            print(f"DEBUG zero-media | story_found={story_exists} | body_img={body_imgs} | root='{found_root}'")
        except Exception:
            pass

    return int(img_count or 0), int(video_count or 0)

###########################################################################################################################################

# ------------------------------------------------------------
# Worker
# ------------------------------------------------------------
_print_lock = asyncio.Lock()

# MOD: aggiunti parametri zero_writer e zero_out_file per il CSV degli 0,0
async def worker(sem, browser, row, writer, out_file, zero_writer, zero_out_file, idx, total, limiter: RateLimiter, proxy_mgr: ProxyManager):
    async with sem:
        src_id = None
        if "id" in row and pd.notna(row["id"]):
            try:
                src_id = int(row["id"])
            except Exception:
                src_id = str(row["id"]).strip()

        state = str(row["state"]).strip() if "state" in row and pd.notna(row["state"]) else ""
        url   = str(row["urls_project"]).strip() if "urls_project" in row and pd.notna(row["urls_project"]) else None

        # MOD: invalid URL → instradato nel CSV ZERO (0,0)
        if not url or not url.startswith("http"):
            zero_writer.writerow([src_id, state, 0, 0])  # MOD
            zero_out_file.flush()                        # MOD
            async with _print_lock:
                print(f"[{idx}/{total}] id={src_id} URL non valido → photo=0, video=0 → ZERO_CSV")
            return

        # MOD: rimosso retry degli 0,0 → un solo tentativo per riga
        MAX_ZERO_ATTEMPTS = 3  # MOD

        attempt = 0
        last_photo = 0
        last_video = 0
        tried_servers = set()

        while attempt < MAX_ZERO_ATTEMPTS:
            attempt += 1
            proxy = await (proxy_mgr.choose(task_idx=idx, requests_so_far=limiter.total_calls) if attempt == 1
                           else proxy_mgr.choose_alt_avoid(tried_servers))
            if proxy:
                tried_servers.add(proxy["server"])

            ua = pick_user_agent()
            ctx_kwargs = dict(locale="it-IT", user_agent=ua, viewport={"width": 1366, "height": 900})
            if proxy:
                ctx_kwargs["proxy"] = {"server": proxy["server"], "username": proxy["username"], "password": proxy["password"]}

            ctx = await browser.new_context(**ctx_kwargs)
            page = await ctx.new_page()

            try:
                photo_num, video_num = await goto_and_count_media(page, url, limiter)
                last_photo, last_video = photo_num, video_num

                async with _print_lock:
                    print(f"[{idx}/{total}] id={src_id} try={attempt}/{MAX_ZERO_ATTEMPTS} "
                          f"photo={photo_num} video={video_num} | proxy={(proxy['server'] if proxy else 'NONE')}")
            except Exception as e:
                async with _print_lock:
                    print(f"[{idx}/{total}] id={src_id} try={attempt}/{MAX_ZERO_ATTEMPTS} "
                          f"ERROR ({e.__class__.__name__}) | proxy={(proxy['server'] if proxy else 'NONE')} - {e}")
            finally:
                await page.close()
                await ctx.close()
                await asyncio.sleep(random.uniform(*REQUEST_DELAY))

        # MOD: instradamento output – solo se almeno uno > 0 va nel CSV principale; altrimenti nel CSV ZERO
        if (last_photo > 0) or (last_video > 0):
            writer.writerow([src_id, state, last_photo, last_video])   # MOD
            out_file.flush()                                           # MOD
        else:
            zero_writer.writerow([src_id, state, last_photo, last_video])  # MOD
            zero_out_file.flush()                                          # MOD

# ------------------------------------------------------------
# Main
# ------------------------------------------------------------
async def main():
    if not os.path.isfile(INPUT_CSV):
        print(f"File sorgente non trovato: {INPUT_CSV}")
        return

    try:
        df = pd.read_csv(INPUT_CSV, dtype={"id": "Int64"})
    except Exception:
        df = pd.read_csv(INPUT_CSV)

    required = {"id", "state", "urls_project"}
    if not required.issubset(set(df.columns)):
        print("Colonne richieste mancanti. Servono: id, state, urls_project")
        return

    # [START_FROM_ROW, END_TO_ROW] 1-based → iloc 0-based [start_idx:end_idx)
    start_idx = max((START_FROM_ROW or 1) - 1, 0)
    end_idx   = END_TO_ROW if END_TO_ROW else None
    df = df.iloc[start_idx:end_idx].reset_index(drop=True)

    out_f, out_w = ensure_writer(OUTPUT_CSV)
    # MOD: writer per CSV ZERO
    zero_f, zero_w = ensure_writer(ZERO_OUTPUT_CSV)  # MOD

    total = len(df)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)
    limiter = RateLimiter(MAX_REQUESTS_PER_MIN, 60.0)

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
            # MOD: passati zero_w e zero_f al worker
            tasks.append(worker(sem, browser, r, out_w, out_f, zero_w, zero_f, idx, total, limiter, proxy_mgr))  # MOD
        await asyncio.gather(*tasks, return_exceptions=True)
        await browser.close()

    out_f.close()
    zero_f.close()  # MOD
    print("Fatto.")

if __name__ == "__main__":
    asyncio.run(main())
