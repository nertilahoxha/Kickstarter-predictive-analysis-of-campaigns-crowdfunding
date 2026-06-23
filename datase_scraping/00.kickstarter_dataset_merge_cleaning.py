"""
ZIP Unione - ID unici - Export tematici
- Legge tutti i CSV direttamente da uno ZIP
- Elimina righe con id vuoto e duplicati su id
- Converte i timestamp (created_at, launched_at, deadline, state_changed_at) in 'YYYY-MM-DD'
- Crea 3 CSV: variabili, urls, marketing
- Derivate:
    * video_present (0/1)
    * photo_present (0/1)
  incluse sia in marketing che in variabili
"""

# =========================
# [IMPORT]
# =========================
import os
import re                       # fallback regex su JSON "sporchi"
import json
import math
import zipfile                  # lettura CSV dallo ZIP
import pandas as pd
from io import TextIOWrapper    # leggere entry dello ZIP come testo
from collections import OrderedDict
from urllib.parse import unquote, urlparse

# =========================
# [CONFIG] Input/Output
# =========================

INPUT_ZIP = r"dataset\Kickstarter_2024-12-12T03_20_04_455Z.zip"

# Estrai YYYY-MM direttamente dal basename dello zip
ym = re.search(r"\d{4}-\d{2}", os.path.basename(INPUT_ZIP)).group(0)
ZIP_PREFIX = f"Kickstarter_{ym}"

# Output finali
OUT_VARIABILI = fr"dataset_clean\{ZIP_PREFIX}_variabili.csv"
OUT_URLS      = fr"dataset_clean\{ZIP_PREFIX}_urls.csv"
OUT_MARKETING = fr"dataset_clean\{ZIP_PREFIX}_marketing.csv"

ID_COLUMN  = "id"
INCLUDE_ID = True

# =========================
# [CONFIG] Specifiche export
#   Regole:
#   - "colonna": None  -> copia la colonna tal quale (pass-through)
#   - "colonna": ["chiave", "a.b.c"] - estrae dal JSON e crea "colonna_chiave"
# =========================

# 1) CSV "variabili" (+ slug split, + video_present & photo_present)
SPEC_VARIABILI = OrderedDict([
    ("goal", None),
    ("currency", None),
    ("static_usd_rate", None),
    ("current_currency", None),
    ("country", None),
    ("state", None),
    ("category", ["slug"]),         # slug_category / slug_sub-category
    ("created_at", None),           # convertita in data
    ("launched_at", None),          # convertita in data
    ("deadline", None),             # convertita in data
    ("state_changed_at", None),     # convertita in data
    ("prelaunch_activated", None),
    ("staff_pick", None),
    
])
SLUG_SOURCE_FOR_VARIABILI = "category_slug"
DROP_ORIGINAL_SLUG_VARIABILI = True

# 2) CSV "urls"
SPEC_URLS = OrderedDict([
    ("name", None),                     
    ("state", None),                    
    ("urls", ["web.project", "web.rewards"]),
    ("source_url", None),
])


# 3) CSV "marketing" (estrae video + una variante foto)
SPEC_MARKETING = OrderedDict([
    ("state", None),                    
    ("video", ["hls", "high", "base", "frame"]),
    ("photo", ["full"]),
])


# =========================
# [FUNZIONI DI SUPPORTO]
# =========================
def parse_json_cell(x):
    """Ritorna dict da cella (dict, stringa JSON, NaN). None se non parsabile."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    if isinstance(x, dict):
        return x
    if isinstance(x, str):
        s = x.strip()
        if not s:
            return None
        try:
            return json.loads(s)
        except Exception:
            return None
    return None

def get_by_path(d, path):
    """Estrae valore seguendo un percorso 'a.b.c' da un dict nidificato."""
    if d is None:
        return None
    cur = d
    for key in path.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    if isinstance(cur, (dict, list)):
        return json.dumps(cur, ensure_ascii=False)
    return cur

def extract_key_via_regex(raw_text, final_key):
    """Fallback minimale: cerca '\"key\":\"value\"' nel testo se il JSON non è parsabile."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None
    m = re.search(rf'"{re.escape(final_key)}"\s*:\s*"([^"]*)"', raw_text)
    if m:
        return m.group(1)
    # supporta key:null
    if re.search(rf'"{re.escape(final_key)}"\s*:\s*null', raw_text):
        return None
    return None

# Conversione epoch -> data (YYYY-MM-DD), per-riga
def epoch_to_date_series(s):
    """
    Converte una Series di timestamp Unix in stringhe 'YYYY-MM-DD'.
    - Rileva per-valore secondi/ms.
    - Scarta 0, negativi e valori fuori range plausibile (2008–2035).
    """
    s_num = pd.to_numeric(s, errors="coerce")
    MIN_SEC = 1_200_000_000   # ~2008-01-09
    MAX_SEC = 2_055_000_000   # ~2035-03-14

    def convert(v):
        if pd.isna(v) or v <= 0:
            return None
        ts_sec = v / 1000.0 if v > 1e12 else v
        if ts_sec < MIN_SEC or ts_sec > MAX_SEC:
            return None
        try:
            return pd.to_datetime(ts_sec, unit="s", utc=True).strftime("%Y-%m-%d")
        except Exception:
            return None

    return s_num.apply(convert)

def export_from_spec(df, spec, out_path, include_id=True, id_col="id",
                     slug_source_col=None, drop_original_slug=False):
    """
    Genera un CSV in base a 'spec':
      - pass-through o estrazione chiavi da JSON
      - opzionale split dello slug (slug_category, slug_sub-category)
    Ritorna il DataFrame esportato.
    """
    cols_out, data_out = [], {}

    if include_id:
        cols_out.append(id_col)
        data_out[id_col] = df[id_col] if id_col in df.columns else pd.Series([None]*len(df))

    for col, keys in spec.items():
        if keys is None:
            cols_out.append(col)
            data_out[col] = df[col] if col in df.columns else pd.Series([None]*len(df))
            continue

        if col not in df.columns:
            for path in keys:
                last_key = path.split(".")[-1]
                new_col = f"{col}_{last_key}"
                cols_out.append(new_col)
                data_out[new_col] = pd.Series([None]*len(df))
            continue

        raw_series = df[col]
        parsed_series = df[col].apply(parse_json_cell)

        for path in keys:
            last_key = path.split(".")[-1]
            new_col = f"{col}_{last_key}"
            cols_out.append(new_col)

            def _extract(d, raw):
                val = get_by_path(d, path)
                if val is not None:
                    return val
                return extract_key_via_regex(raw if isinstance(raw, str) else str(raw), last_key)

            data_out[new_col] = [
                _extract(d, raw) for d, raw in zip(parsed_series, raw_series)
            ]

    df_out = pd.DataFrame({c: data_out[c] for c in cols_out})

    # Split dello slug, se richiesto
    if slug_source_col and slug_source_col in df_out.columns:
        decoded = df_out[slug_source_col].astype(str).apply(lambda s: unquote(s) if s else s)

        def split_slug(s):
            if not isinstance(s, str) or s.strip() == "" or s.lower() == "nan":
                return (None, None)
            parts = s.split("/", 1)
            cat = parts[0].strip() if len(parts) >= 1 else None
            sub = parts[1].strip() if len(parts) == 2 else None
            return (cat or None, sub or None)

        pairs = decoded.apply(split_slug)
        slug_cat = pairs.apply(lambda t: t[0])
        slug_sub = pairs.apply(lambda t: t[1])

        pos = df_out.columns.get_loc(slug_source_col)
        df_out.insert(pos + 1, "slug_category", slug_cat)
        df_out.insert(pos + 2, "slug_sub-category", slug_sub)

        if drop_original_slug:
            df_out = df_out.drop(columns=[slug_source_col])

    df_out.to_csv(out_path, index=False)
    print(f"Creato: {out_path}  | Righe: {len(df_out)}  | Colonne: {list(df_out.columns)}")
    return df_out

# === NEW: calcola video_present (1 se almeno uno tra hls/high/base è presente) ===
def compute_video_present_cell(x):
    """
    Ritorna 1 se in 'video' c'è almeno uno tra hls/high/base non nullo; altrimenti 0.
    Funziona con dict o stringa JSON; fallback regex se necessario.
    """
    d = parse_json_cell(x)
    def has_val(dct, key):
        v = dct.get(key) if isinstance(dct, dict) else None
        return (v is not None) and (str(v).strip() != "")
    if isinstance(d, dict):
        return int(has_val(d, "hls") or has_val(d, "high") or has_val(d, "base"))
    if isinstance(x, str):  # fallback su stringa
        for k in ("hls", "high", "base"):
            v = extract_key_via_regex(x, k)
            if v is not None and v.strip() != "":
                return 1
    return 0

# === calcola photo_present (0/1) da 'photo' contando file distinti ===
def _normalize_url_to_file(url: str):
    """Normalizza l'URL di immagine a 'path/filename', ignorando la querystring."""
    if not isinstance(url, str) or not url.strip().lower().startswith(("http://", "https://")):
        return None
    u = urlparse(url.strip())
    return u.path  # path + filename (senza ?query)

def compute_photo_present_cell(x):
    """
    Ritorna 1 se in 'photo' c'è almeno **una foto distinta** (copertina) altrimenti 0.
    'photo' nel dataset è la sola copertina con più taglie; quindi è tipicamente 0/1.
    """
    urls = []

    d = parse_json_cell(x)
    if isinstance(d, dict):
        urls = [v for v in d.values() if isinstance(v, str)]
    elif isinstance(x, str):
        s = x.strip()
        if s:
            try:
                d = json.loads(s)
                if isinstance(d, dict):
                    urls = [v for v in d.values() if isinstance(v, str)]
                else:
                    urls = re.findall(r'https?://[^"\'\s]+', s)
            except Exception:
                urls = re.findall(r'https?://[^"\'\s]+', s)
    else:
        return 0

    files = {fp for fp in (_normalize_url_to_file(u) for u in urls) if fp}
    return int(len(files) > 0)

# =========================
# [STEP 1] Unione CSV (dal file ZIP)
# =========================
print("=== STEP 1: Unione CSV (dal file ZIP) ===")
df_list = []
with zipfile.ZipFile(INPUT_ZIP) as z:
    csv_members = [n for n in z.namelist() if n.lower().endswith(".csv") and not n.endswith("/")]
    print(f"Trovati {len(csv_members)} file CSV nel ZIP...")
    for name in csv_members:
        print(f" → Aggiungo: {name}")
        with z.open(name) as f:
            df_list.append(pd.read_csv(TextIOWrapper(f, encoding="utf-8")))

merged_df = pd.concat(df_list, ignore_index=False)
print(f"Unione completata | Righe totali: {len(merged_df)}")

# =========================
# [STEP 2] Pulizia ID
# =========================
print("\n=== STEP 2: Pulizia ID (vuoti e duplicati) ===")
df = merged_df.copy()
print(f"Righe iniziali: {len(df)}")

df = df[df[ID_COLUMN].notna()]
df = df[df[ID_COLUMN].astype(str).str.strip() != ""]
df_id_unici = df.drop_duplicates(subset=ID_COLUMN, keep="first")
print(f"Righe dopo pulizia: {len(df_id_unici)}")

# =========================
# [STEP 2.5] Conversione timestamp
# =========================
print("\n=== STEP 2.5: Conversione timestamp in date 'YYYY-MM-DD' ===")
for ts_col in ["created_at", "launched_at", "deadline", "state_changed_at"]:
    if ts_col in df_id_unici.columns:
        df_id_unici[ts_col] = epoch_to_date_series(df_id_unici[ts_col])

# =========================
# [STEP 3] Export tematici
# =========================
print("\n=== STEP 3: Export tematici ===")

# 3.1 Variabili (export base)
var_df = export_from_spec(
    df_id_unici,
    SPEC_VARIABILI,
    OUT_VARIABILI,
    include_id=INCLUDE_ID,
    id_col=ID_COLUMN,
    slug_source_col=SLUG_SOURCE_FOR_VARIABILI,
    drop_original_slug=DROP_ORIGINAL_SLUG_VARIABILI
)

# === (goal_usd) : calcolo importo in USD omogeneo ===
# goal_usd = goal * static_usd_rate
if {"goal", "static_usd_rate"}.issubset(var_df.columns):
    # cast robusto a numerico
    goal_num = pd.to_numeric(var_df["goal"], errors="coerce")
    rate_num = pd.to_numeric(var_df["static_usd_rate"], errors="coerce")

    # fallback: se la current_currency è USD e il rate è NaN -> usa 1.0
    if "current_currency" in var_df.columns:
        usd_mask = var_df["current_currency"].astype(str).str.upper().eq("USD")
        rate_num = rate_num.where(~(usd_mask & rate_num.isna()), 1.0)

    goal_usd = (goal_num * rate_num).round(2)

    # inserisci subito dopo 'goal' per mantenere un ordine leggibile
    insert_pos = var_df.columns.get_loc("goal") + 3
    var_df.insert(insert_pos, "goal_usd", goal_usd)

# === (campaign_duration) : durata campagna in giorni =====================
# Calcoliamo la durata come differenza tra deadline e launched_at.
# NB: in var_df queste colonne sono stringhe 'YYYY-MM-DD' -> le riconvertiamo a datetime.
if {"launched_at", "deadline"}.issubset(var_df.columns):
    launched_dt = pd.to_datetime(var_df["launched_at"], errors="coerce", utc=True)
    deadline_dt = pd.to_datetime(var_df["deadline"],   errors="coerce", utc=True)
    campaign_duration = (deadline_dt - launched_dt).dt.days

    # Inseriamo subito dopo 'deadline' per leggibilità
    insert_pos = var_df.columns.get_loc("deadline") + 1
    var_df.insert(insert_pos, "campaign_duration", campaign_duration)

    # --- opzionale (lasciato commentato): altre finestre temporali utili ---
    # Preparazione (giorni tra creazione bozza e lancio)
    # created_dt = pd.to_datetime(var_df["created_at"], errors="coerce", utc=True)
    # var_df.insert(var_df.columns.get_loc("launched_at")+1,
    #               "prep_days", (launched_dt - created_dt).dt.days)
    #
    # Chiusura effettiva (se diverso dalla deadline): quanto dopo il lancio lo stato è cambiato
    # state_changed_dt = pd.to_datetime(var_df["state_changed_at"], errors="coerce", utc=True)
    # var_df.insert(var_df.columns.get_loc("state_changed_at")+1,
    #               "launch_to_statechange_days", (state_changed_dt - launched_dt).dt.days)
# =============================================================================


# 3.2 URLs
export_from_spec(
    df_id_unici,
    SPEC_URLS,
    OUT_URLS,
    include_id=INCLUDE_ID,
    id_col=ID_COLUMN
)

# 3.3 Marketing
mkt_df = export_from_spec(
    df_id_unici,
    SPEC_MARKETING,
    OUT_MARKETING,
    include_id=INCLUDE_ID,
    id_col=ID_COLUMN
)

# === Derivate da sorgente grezza (stessa logica per entrambi gli output) ===
video_present_series = (
    df_id_unici["video"].apply(compute_video_present_cell)
    if "video" in df_id_unici.columns else pd.Series([0]*len(df_id_unici))
)
photo_present_series = (
    df_id_unici["photo"].apply(compute_photo_present_cell)
    if "photo" in df_id_unici.columns else pd.Series([0]*len(df_id_unici))
)

# ---- MARKETING: aggiungi colonne e risalva ----
# Inserisci 'video_present' vicino alle colonne video_*
insert_pos = None
for col in ["video_hls", "video_high", "video_base", "video_frame"]:
    if col in mkt_df.columns:
        insert_pos = mkt_df.columns.get_loc(col) + 1
        break
if insert_pos is None:
    mkt_df["video_present"] = video_present_series.values
else:
    mkt_df.insert(insert_pos, "video_present", video_present_series.values)

# Inserisci 'photo_present' accanto a photo_full se presente
if "photo_full" in mkt_df.columns:
    pos = mkt_df.columns.get_loc("photo_full") + 1
    mkt_df.insert(pos, "photo_present", photo_present_series.values)
else:
    mkt_df["photo_present"] = photo_present_series.values

mkt_df.to_csv(OUT_MARKETING, index=False)
print(f"Aggiornato {OUT_MARKETING} con derivate: ['video_present', 'photo_present']")

# ---- VARIABILI: aggiungi video_present e photo_present e risalva ----
# (in coda; se preferisci altra posizione posso spostarle con DataFrame.insert)
var_df["video_present"] = video_present_series.values
var_df["photo_present"] = photo_present_series.values
var_df.to_csv(OUT_VARIABILI, index=False)
print(f"Aggiornato {OUT_VARIABILI} con derivate: ['video_present', 'photo_present']")

print("\n Pipeline completata.")
