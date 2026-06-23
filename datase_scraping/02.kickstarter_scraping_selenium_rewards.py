"""
Kickstarter Rewards Scraper
- legge il CSV sorgente con colonna 'urls_rewards'
- estrae le ricompense dalla pagina /rewards
- salva in append su CSV
- mantiene la colonna 'id' dal sorgente se presente
- calcola median, q1, q3, mean, var, min, max
"""

import os
import re
import csv
import time
import random
from pathlib import Path
import json
import pandas as pd
# from datetime import datetime
"""
from webdriver_manager.chrome import ChromeDriverManager
driver = webdriver.Chrome(ChromeDriverManager().install(), options=opts)
"""

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains


# ------------------------------------------------------------
# Config I/O
# ------------------------------------------------------------
INPUT_CSV  = r"coding\utility\dataset_dariscrepare\dataset_urls_da riscrepare.csv"     
OUTPUT_CSV = r"dataset_dicotomico\rewards_scraping\1-29999\Kickstarter_2024-12_rewards_dicotomico_1-29999_missing2.csv"
DEBUG_DIR  = r"dataset_dicotomico\rewards_scraping\debug_rewards"

Path(DEBUG_DIR).mkdir(parents=True, exist_ok=True)
Path(os.path.dirname(OUTPUT_CSV) or ".").mkdir(parents=True, exist_ok=True)

# ------------------------------------------------------------
# Opzioni scraping
# ------------------------------------------------------------
RECREATE_DRIVER_EACH_URL = False
TIMEOUT_DOM_READY = 15
TIMEOUT_REWARDS   = 14

driver = None
wait   = None


def build_driver():
    opts = ChromeOptions()
    # opts.add_argument("--headless=new")      # Commenta/scommenta a piacere
    opts.add_argument("--disable-gpu")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--lang=it-IT")
    opts.add_argument("--window-size=1366,900")
    opts.add_argument("--log-level=3")
    prefs = {"intl.accept_languages": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7"}
    opts.add_experimental_option("prefs", prefs)

    drv = webdriver.Chrome(options=opts)
    w = WebDriverWait(drv, 25)

    # “stealth” minime
    try:
        drv.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": """
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                Object.defineProperty(navigator, 'languages', {get: () => ['it-IT','it','en-US','en']});
                Object.defineProperty(navigator, 'platform', {get: () => 'Win32'});
                try { window.chrome = { runtime: {} }; } catch(e) {}
            """
        })
    except Exception:
        pass

    # tracker rete per wait_network_idle
    try:
        drv.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": """
              (function(){
                if (window.__netTrackerInstalled) return;
                window.__netTrackerInstalled = true;
                window.__inflight = 0;
                window.__lastNetTs = Date.now();
                const _fetch = window.fetch;
                window.fetch = function(){
                  window.__inflight++; window.__lastNetTs = Date.now();
                  return _fetch.apply(this, arguments).finally(() => {
                    window.__inflight = Math.max(0, window.__inflight - 1);
                    window.__lastNetTs = Date.now();
                  });
                };
                const XHR = window.XMLHttpRequest;
                const open = XHR.prototype.open, send = XHR.prototype.send;
                XHR.prototype.open = function(){ this.__trk = true; return open.apply(this, arguments); };
                XHR.prototype.send = function(){
                  if(this.__trk){
                    window.__inflight++; window.__lastNetTs = Date.now();
                    this.addEventListener('loadend', function(){
                      window.__inflight = Math.max(0, window.__inflight - 1);
                      window.__lastNetTs = Date.now();
                    });
                  }
                  return send.apply(this, arguments);
                };
              })();
            """
        })
    except Exception:
        pass
    return drv, w


def wait_dom_ready(timeout: float = TIMEOUT_DOM_READY):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if driver.execute_script("return document.readyState") == "complete":
                return True
        except Exception:
            pass
        time.sleep(0.15)
    return False


def wait_network_idle(total_timeout: float = 15.0, idle_ms: int = 700) -> bool:
    deadline = time.time() + total_timeout
    last_quiet_from = 0
    while time.time() < deadline:
        try:
            inflight = driver.execute_script("return window.__inflight || 0;") or 0
            last_ts = driver.execute_script("return window.__lastNetTs || Date.now();") or int(time.time()*1000)
        except Exception:
            time.sleep(0.2); continue
        now_ms = int(time.time()*1000)
        quiet = (inflight == 0) and ((now_ms - int(last_ts)) >= idle_ms)
        if quiet:
            if last_quiet_from and (now_ms - last_quiet_from) >= idle_ms:
                return True
            if not last_quiet_from:
                last_quiet_from = now_ms
        else:
            last_quiet_from = 0
        time.sleep(0.15)
    return False


def accept_cookies():
    texts = ["accetta", "accetto", "accept", "agree", "consenso", "consento", "ok"]
    try:
        for b in driver.find_elements(By.TAG_NAME, "button"):
            t = (b.text or "").strip().lower()
            if any(x in t for x in texts):
                try:
                    driver.execute_script("arguments[0].click();", b)
                    time.sleep(0.5)
                    break
                except Exception:
                    pass
    except Exception:
        pass


# ------------------------------------------------------------
# Cloudflare Turnstile (rilevamento + tentativo)
# ------------------------------------------------------------
def _rewards_present() -> bool:
    try:
        if driver.find_elements(By.CSS_SELECTOR, "div[data-testid='rewards-tab-available'],div[data-test-id='rewards-tab-available']"):
            return True
        if driver.find_elements(By.CSS_SELECTOR, "article[data-test-id^='reward'], article[data-testid^='reward']"):
            return True
    except Exception:
        pass
    return False


def _is_cloudflare_challenge() -> bool:
    try:
        if _rewards_present():
            return False
        html = (driver.page_source or "").lower()
        phrase = ("verify you are human" in html) or ("review the security of your connection" in html)
        if phrase:
            return True
        frames = driver.find_elements(
            By.CSS_SELECTOR,
            "iframe[src*='challenge-platform'],iframe[src*='cf-challenge'],iframe[title*='turnstile'],iframe[title*='security']"
        )
        if frames and not _rewards_present():
            return True
    except Exception:
        pass
    return False


def _wait_not_cloudflare(timeout: float = 25.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not _is_cloudflare_challenge() or _rewards_present():
            return True
        time.sleep(0.4)
    return False


def _try_click_turnstile_checkbox() -> bool:
    frames = driver.find_elements(
        By.CSS_SELECTOR,
        "iframe[src*='challenge-platform'],iframe[src*='cf-challenge'],iframe[title*='turnstile'],iframe[title*='security']"
    )
    for fr in frames:
        try:
            driver.switch_to.default_content()
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", fr)
            driver.switch_to.frame(fr)
            for by, sel in [
                (By.CSS_SELECTOR, "input[type='checkbox']"),
                (By.CSS_SELECTOR, "div[role='checkbox']"),
                (By.CSS_SELECTOR, "label input[type='checkbox']"),
            ]:
                els = driver.find_elements(by, sel)
                if not els:
                    continue
                box = els[0]
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", box)
                try:
                    ActionChains(driver).move_to_element(box).pause(0.3).click(box).perform()
                except Exception:
                    driver.execute_script("arguments[0].click();", box)
                time.sleep(1.2)
                driver.switch_to.default_content()
                return True
        except Exception:
            try: driver.switch_to.default_content()
            except Exception: pass
    driver.switch_to.default_content()
    return False


def handle_cloudflare_challenge(max_wait: float = 60.0) -> bool:
    if not _is_cloudflare_challenge():
        return True
    print("Cloudflare rilevato - click checkbox…")
    t0 = time.time()
    while time.time() - t0 < max_wait:
        if _rewards_present():
            return True
        try:
            if _try_click_turnstile_checkbox():
                if _wait_not_cloudflare(timeout=15) or _rewards_present():
                    return True
        except Exception:
            pass
        if _wait_not_cloudflare(timeout=6) or _rewards_present():
            return True
        time.sleep(1.0)
    try:
        # ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        # driver.save_screenshot(f"{DEBUG_DIR}/cloudflare_{ts}.png")
        pass
    except Exception:
        pass
    print("Cloudflare non superato entro il tempo limite.")
    return False


# ------------------------------------------------------------
# Rewards parsing
# ------------------------------------------------------------
_amount_re = re.compile(r"([0-9][0-9\.\,\s]*)\s*([€$£])")

def normalize_amount(txt):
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
        "EUR": ["EUR", "€"],
        "GBP": ["GBP", "£"],
        "USD": ["USD", "US$", "$"],
        "CAD": ["CAD", "CA$", "C$"],
        "AUD": ["AUD", "AU$", "A$"],
        "NZD": ["NZD", "NZ$"],
        "JPY": ["JPY", "JP¥", "¥"],
        "HKD": ["HKD", "HK$"],
        "SGD": ["SGD", "S$"],
        "MXN": ["MXN"],
        "PLN": ["PLN"],
        "SEK": ["SEK"],
        "NOK": ["NOK"],
        "DKK": ["DKK"],
        "CHF": ["CHF"],
        "CZK": ["CZK"],
        "HUF": ["HUF"],
        "RON": ["RON"],
        "TRY": ["TRY"],
        "ZAR": ["ZAR"],
        "BRL": ["BRL", "R$"],
        "ILS": ["ILS"],
        "AED": ["AED"],
        "SAR": ["SAR"],
        "INR": ["INR", "₹"],
        "TWD": ["TWD", "NT$"],
        "KRW": ["KRW", "₩"],
        "THB": ["THB"],
        "PHP": ["PHP"],
        "MYR": ["MYR"],
        "IDR": ["IDR"],
        "ARS": ["ARS"],
        "CLP": ["CLP"],
        "COP": ["COP"],
        "PEN": ["PEN"],
    }

    cur = None
    for iso, toks in token_map.items():
        if any(tok and tok.upper() in upper for tok in toks):
            cur = iso
            break
    if not cur and "$" in upper:
        cur = "USD"

    return val, cur


def wait_for_rewards_section(timeout=TIMEOUT_REWARDS):
    try:
        WebDriverWait(driver, timeout).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "div[data-testid='rewards-tab-available'],div[data-test-id='rewards-tab-available']"))
        )
        return True
    except Exception:
        return False


def hydrate_rewards():
    try:
        container = driver.find_element(By.CSS_SELECTOR, "div[data-testid='rewards-tab-available'],div[data-test-id='rewards-tab-available']")
    except Exception:
        container = None
    if not container:
        return
    for _ in range(6):
        driver.execute_script("arguments[0].scrollBy(0, arguments[0].scrollHeight/3);", container)
        time.sleep(0.35)


def extract_rewards():
    amounts, seen_cur = [], []
    cards = driver.find_elements(By.CSS_SELECTOR, "article[data-test-id^='reward'], article[data-testid^='reward']")
    if not cards:
        cards = driver.find_elements(By.CSS_SELECTOR, "article")

    for c in cards:
        try:
            price_el = None
            cand = c.find_elements(By.CSS_SELECTOR, "p.support-700.type-18.m0.shrink0, p.support-700.type-18.m0, p.support-700")
            if cand:
                price_el = cand[0]
            else:
                cand = c.find_elements(By.CSS_SELECTOR, "header p, header span, header div")
                for el in cand:
                    if any(s in (el.text or "") for s in ["$", "€", "£"]):
                        price_el = el; break
            txt = price_el.text.strip() if price_el else ""
            val, cur = normalize_amount(txt)
            if val is not None:
                amounts.append(val)
                if cur: seen_cur.append(cur)
        except Exception:
            continue

    currency = max(set(seen_cur), key=seen_cur.count) if seen_cur else None
    return amounts, currency


# ------------------------------------------------------------
# Navigazione singolo URL
# ------------------------------------------------------------
def scrape_rewards(url: str):
    try:
        driver.execute_cdp_cmd("Network.clearBrowserCache", {})
        driver.execute_cdp_cmd("Network.clearBrowserCookies", {})
    except Exception:
        pass

    driver.get(url)
    wait_dom_ready(); wait_network_idle(); accept_cookies()

    if not handle_cloudflare_challenge(70) and not _rewards_present():
        return {"rewards": [], "min": None, "max": None, "currency": None}

    if wait_for_rewards_section() or _rewards_present():
        hydrate_rewards(); wait_network_idle()
        vals, cur = extract_rewards()
        if vals:
            return {"rewards": vals, "min": min(vals), "max": max(vals), "currency": cur}

    # fallback: prova dalla pagina progetto e poi tab Ricompense
    project_url = re.sub(r"/rewards/?$", "", url)
    try:
        driver.get(project_url)
        wait_dom_ready(); wait_network_idle(); accept_cookies()
        handle_cloudflare_challenge(60)

        try:
            tab = driver.find_element(By.CSS_SELECTOR, "a#rewards-emoji, a[href*='/rewards']")
            driver.execute_script("arguments[0].click();", tab)
            wait_dom_ready(); wait_network_idle()
        except Exception:
            driver.get(project_url.rstrip("/") + "/rewards")
            wait_dom_ready(); wait_network_idle()

        handle_cloudflare_challenge(60)

        if wait_for_rewards_section() or _rewards_present():
            hydrate_rewards(); wait_network_idle()
            vals, cur = extract_rewards()
            if vals:
                return {"rewards": vals, "min": min(vals), "max": max(vals), "currency": cur}
    except Exception:
        pass

    return {"rewards": [], "min": None, "max": None, "currency": None}


# ------------------------------------------------------------
# CSV helpers
# ------------------------------------------------------------
HEADER = [
    "id",
    # "url_rewards",
    "rewards_count",
    "min_amount",
    "max_amount",
    "median_amount",
    "q1_amount",
    "q3_amount",
    "mean_amount",
    "var_amount",
    "currency",
    # "ts",
    "reward_amounts"
]

def open_output_csv(path=OUTPUT_CSV):
    file_exists = os.path.isfile(path)
    f = open(path, "a", newline="", encoding="utf-8")
    writer = csv.writer(f)
    if not file_exists:
        writer.writerow(HEADER)
        _safe_flush(f)
    return f, writer

def _safe_flush(fobj):
    try:
        fobj.flush()
    except Exception:
        try:
            fobj.close()
        except Exception:
            pass
        raise

# [REM] — NON serve più il parse dell’URL da JSON
# def parse_urls_cell(...): pass

_id_in_url_re = re.compile(r"(?:/projects/|[?&]id=)(\d{6,})")

def fallback_id_from_url(url: str):
    m = _id_in_url_re.search(url or "")
    return m.group(1) if m else None


# ------------------------------------------------------------
# Main
# ------------------------------------------------------------
def main():
    global driver, wait

    print("=== Kickstarter Rewards Scraper ===\n")
    if not os.path.isfile(INPUT_CSV):
        print(f"File sorgente non trovato: {INPUT_CSV}")
        return

    # [MOD] leggi preservando 'id' come Int64 dove possibile
    try:
        df = pd.read_csv(INPUT_CSV, dtype={"id": "Int64"})
    except Exception:
        df = pd.read_csv(INPUT_CSV)

    # [MOD] ora richiede 'urls_rewards' esplicito
    if "urls_rewards" not in df.columns:
        print("Colonna 'urls_rewards' non trovata nel CSV sorgente.")
        return

    # --- INIZIO DA UNA RIGA SPECIFICA ---
    START_FROM_ROW = 244   # 1 per partire dall’inizio ############################################
    if START_FROM_ROW and START_FROM_ROW > 1:
        df = df.iloc[START_FROM_ROW - 1 : ].reset_index(drop=True)
    # --------------------------------------------------------------

    pairs = []
    for _, row in df.iterrows():
        # id (se presente)
        src_id = None
        if "id" in df.columns:
            v = row["id"]
            if pd.notna(v):
                src_id = int(v) if isinstance(v, (int, float)) and not pd.isna(v) else str(v).strip()

        # [MOD] prendi direttamente l'URL dalla colonna 'urls_rewards'
        u = str(row["urls_rewards"]).strip() if pd.notna(row["urls_rewards"]) else None
        if u and u.startswith("http"):
            # [MOD] assicurati che termini con /rewards (in molti casi è già così)
            if not u.rstrip("/").endswith("rewards"):
                u = u.rstrip("/") + "/rewards"
            if not src_id:
                url_id = fallback_id_from_url(u)
                src_id = url_id if url_id else None
            pairs.append((src_id, u))

    print(f"Trovati {len(pairs)} URL\n")

    driver, wait = build_driver()
    out_f, out_w = open_output_csv()

    def write_row_consistent(row_vals):
        nonlocal out_f, out_w
        try:
            out_w.writerow(row_vals)
            _safe_flush(out_f)
        except Exception:
            out_f, out_w = open_output_csv()
            out_w.writerow(row_vals)
            _safe_flush(out_f)

    consec_fail = 0
    for idx, (src_id, url) in enumerate(pairs, start=1):
        print(f"[{idx}/{len(pairs)}] {url}")

        if RECREATE_DRIVER_EACH_URL and idx > 1:
            try: driver.quit()
            except Exception: pass
            time.sleep(random.uniform(0.8, 1.3))
            driver, wait = build_driver()

        try:
            res = scrape_rewards(url)
            vals = res["rewards"]
            mn, mx, cur = res["min"], res["max"], res["currency"]
            ok = len(vals) > 0

            if vals:
                s = pd.Series(vals)
                median = float(s.median())
                q1     = float(s.quantile(0.25))
                q3     = float(s.quantile(0.75))
                mean   = float(s.mean())
                var    = float(s.var(ddof=1)) if len(vals) >= 2 else 0.0
            else:
                median = q1 = q3 = mean = var = None

            print(f"  ✓ {len(vals)} rewards | Min: {cur or 'USD'} {mn} | Max: {cur or 'USD'} {mx}")

            write_row_consistent([
                src_id,                 # id
                # url,                  # url_rewards (commentata)
                len(vals),              # rewards_count
                mn,                     # min_amount
                mx,                     # max_amount
                median,                 # median_amount
                q1,                     # q1_amount
                q3,                     # q3_amount
                mean,                   # mean_amount
                var,                    # var_amount
                cur,                    # currency
                # datetime.now().isoformat(),  # ts (commentata)
                json.dumps(vals, ensure_ascii=False)  # reward_amounts
            ])

            consec_fail = 0 if ok else consec_fail + 1

        except Exception as e:
            consec_fail += 1
            print(f"  Errore: {e}")

            write_row_consistent([
                src_id,     # id
                # url,
                0,
                None, None, None, None, None, None, None,
                None,
                json.dumps([], ensure_ascii=False)
            ])

        if not RECREATE_DRIVER_EACH_URL:
            try:
                driver.get("about:blank")
                driver.delete_all_cookies()
            except Exception:
                pass

        if consec_fail >= 4:
            print("Reset driver per troppi fallimenti consecutivi\n")
            try: driver.quit()
            except Exception: pass
            time.sleep(random.uniform(1.2, 1.8))
            driver, wait = build_driver()
            consec_fail = 0

        time.sleep(random.uniform(0.7, 1.4))

    try:
        out_f.close()
    except Exception:
        pass
    try: driver.quit()
    except Exception: pass
    print("\nFatto.")


if __name__ == "__main__":
    main()
