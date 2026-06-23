# ks_playwright_parallel_drive.py
import asyncio
import random
import re
import os
import time
import json
import pandas as pd
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

# ---------------- CONFIG ----------------
folder_path = r"kickstarter_filtered.csv"
folder_path_output = r"dataset"
OUTPUT_CSV = os.path.join(folder_path_output, "nr_projects.csv")

DEBUG_DIR = os.path.join(folder_path_output, "ks_hybrid_debug")
os.makedirs(DEBUG_DIR, exist_ok=True)

CONCURRENT_TABS = 10
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.5 Safari/605.1.15",
]

BATCH_SIZE = 200  # processa 50 righe alla volta

# ---------------- HELPERS ----------------
def random_user_agent() -> str:
    return random.choice(USER_AGENTS)

def save_debug_text(prefix: str, idx: int, text: str):
    t = int(time.time())
    fn = os.path.join(DEBUG_DIR, f"{prefix}_{idx}_{t}.html")
    with open(fn, "w", encoding="utf-8") as f:
        f.write(text)
    print("Saved debug HTML:", fn)

def extract_project_url(urls_json):
    """Estrae solo il project URL dal JSON"""
    if not urls_json or str(urls_json).strip() == "":
        return None
    try:
        data = json.loads(urls_json.replace("'", '"'))
        project_url = data.get("web", {}).get("project")
        return project_url
    except Exception as e:
        print("⚠ Error parsing JSON:", e, urls_json)
        return None

# ---------------- WORKER ----------------
async def fetch_count(browser, idx, row, semaphore):
    async with semaphore:
        project_url = extract_project_url(row.get("urls", ""))

        if not project_url:
            print(f"[{idx}] Missing project URL -> skip")
            return idx, 0

        creator_url = project_url.rstrip("/") + "/creator"

        context = await browser.new_context(
            viewport={"width": 1366, "height": 768},
            user_agent=random_user_agent(),
            locale="en-US"
        )
        page = await context.new_page()
        count = 0

        try:
            await page.goto(creator_url, timeout=30000)

            # Cerca il numero di progetti creati
            try:
                elem = await page.wait_for_selector(
                    "a[href*='/created'] span.kds-type-heading-lg",
                    timeout=10000
                )
                text = await elem.inner_text()
                m = re.search(r"(\d+)", text)
                if m:
                    count = int(m.group(1))
                    print(f"[{idx}] Found {count} for {creator_url}")
            except PlaywrightTimeoutError:
                pass

            # Fallback JSON
            if count == 0:
                try:
                    initial_state = await page.evaluate("() => window.__INITIAL_STATE__")
                    if initial_state and "profile" in initial_state:
                        c = initial_state["profile"].get("createdCount")
                        if c is not None:
                            count = int(c)
                            print(f"[{idx}] Found {count} in JSON for {creator_url}")
                except:
                    pass

        except Exception as e:
            print(f"[{idx}] Playwright error: {e}")
            try:
                html = await page.content()
                save_debug_text("playwright_error", idx, html)
            except:
                pass
        finally:
            await context.close()

        return idx, count

# ---------------- MAIN ASYNC ----------------
async def main_async():
    # Legge il CSV
    df = pd.read_csv(folder_path)
    if "id" not in df.columns:
        raise ValueError("Il CSV deve contenere una colonna 'id'")

    # CSV di checkpoint
    checkpoint_file = OUTPUT_CSV.replace(".csv", "_checkpoint.csv")
    if os.path.exists(checkpoint_file):
        print("⚡ Riprendo dal checkpoint esistente...")
        df_result = pd.read_csv(checkpoint_file)
    else:
        df_result = df[["id"]].copy()
        df_result["created_projects"] = None

    # Assicura che urls siano stringhe
    df_result["urls"] = df.get("urls", "").fillna("").astype(str)

    semaphore = asyncio.Semaphore(CONCURRENT_TABS)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"]
        )

        # Indici delle righe mancanti
        pending_indices = df_result.index[df_result["created_projects"].isna()].tolist()

        for i in range(0, len(pending_indices), BATCH_SIZE):
            batch_indices = pending_indices[i:i+BATCH_SIZE]
            batch_rows = df_result.loc[batch_indices]

            tasks = [fetch_count(browser, idx, row, semaphore) for idx, row in batch_rows.iterrows()]
            results = await asyncio.gather(*tasks)

            for idx, count in results:
                df_result.at[idx, "created_projects"] = int(count)

            # Salvataggio checkpoint
            df_result.to_csv(checkpoint_file, index=False)
            print(f" Checkpoint salvato dopo {i + len(batch_indices)} righe")
            if i + BATCH_SIZE < len(pending_indices):
                print("Attendo 4 minuti prima di continuare con il prossimo batch...")
                await asyncio.sleep(40)
        await browser.close()

    # Salvataggio finale
    df_result.to_csv(OUTPUT_CSV, index=False)
    if os.path.exists(checkpoint_file):
        os.remove(checkpoint_file)

    print(f"\n Saved final CSV: {OUTPUT_CSV}")

# ---------------- MAIN ----------------
if __name__ == "__main__":
    asyncio.run(main_async())
