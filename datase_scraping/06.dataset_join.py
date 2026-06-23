"""
Join INNER su 'id' 3 CSV (CSV_A, CSV_B, CSV_C) con selezione colonne.
- Configura i percorsi relativi e le liste colonne in alto.
- Mantiene SOLO gli id presenti in TUTTI e 3 i CSV.
- Output con id univoco e colonne nell'ordine: id, colonne A, colonne B, colonne C.
- Gestione collisioni di nomi (escluso 'id'): le colonne di B e C che coincidono con A
  vengono rinominate con suffissi '_B' e '_C'.
- definizione dei dtype per ogni colonna + casting automatico post-merge.
"""

import os
import pandas as pd


INPUT_A = r"dataset\03.dataset_cutoff50k\Kickstarter_2024-12_variabili_dicotomico_50k.csv"
INPUT_B = r"dataset\03.dataset_cutoff50k\Kickstarter_2024-12_rewards_dicotomico_50k_fixed_usd.csv"
INPUT_C = r"dataset\03.dataset_cutoff50k\Kickstarter_2024-12_creator_dicotomico_50k.csv"

OUTPUT_CSV = r"dataset\Kickstarter_2024-12_JOIN_modelli_50k.csv"



# CSV_A (variabili_dicotomico_50k)
COLS_A = [
    "id",
    "goal_usd",
    "country",
    "created_at",
    "created_at_month",
    "state",
    "slug_category",
    "slug_sub-category",
    "campaign_duration",
    "prelaunch_activated",
    "staff_pick",
    "video_present",
    "photo_present",
]

# CSV_B (rewards_dicotomico_50k)
COLS_B = [
    "rewards_count",
    "min_amount_usd",
    "max_amount_usd",
    "var_amount_usd",
]

# CSV_C (creator_dicotomico_50k)
COLS_C = [
    "created_projects",
]

# ===================================================
# Opzioni rinomina in caso di collisione nomi di colonna
# (escluso 'id'): B -> suffisso_B, C -> suffisso_C
# ===================================================
SUFFIX_B = "_B"
SUFFIX_C = "_C"

# ===================================================
#     DTYPE per colonne 
#    'string', 'Int64', 'float', 'boolean', 'datetime'
#    'Int64' è il dtype pandas nullable per interi (consigliato).
# ===================================================

DTYPE_A = {
    #"id": "Int64",
    "goal_usd": "float",
    "country": "string",
    "created_at" : "Int64",
    "created_at_month": "Int64",
    "state": "Int64",  
    "slug_category": "string",
    "slug-sub-category": "string" if False else "string",  
    "slug_sub-category": "string",
    "campaign_duration": "Int64",
    "prelaunch_activated": "Int64",  
    "staff_pick": "Int64",
    "video_present": "Int64",
    "photo_present": "Int64",
}

DTYPE_B = {
    "rewards_count": "Int64",
    "min_amount_usd": "float",
    "max_amount_usd": "float",
    "var_amount_usd": "float",
}

DTYPE_C = {
    "created_projects": "Int64",
}

# ===================================================
# FUNZIONI DI SUPPORTO
# ===================================================

def load_csv(path, usecols=None):
    """
    Carica un CSV forzando 'id' come stringa.
    Se usecols è fornito, filtra alle colonne disponibili.
    """
    sample = pd.read_csv(path, nrows=0)
    available = sample.columns.tolist()

    if usecols is not None:
        filtered = [c for c in usecols if c in available]
    else:
        filtered = available

    if "id" in available and "id" not in filtered:
        filtered = ["id"] + filtered

    df = pd.read_csv(path, usecols=filtered, dtype={"id": "string"})
    return df

def cast_series(s: pd.Series, target_dtype: str) -> pd.Series:
    """
    >>> MODIFICA: casting robusto ai dtype richiesti (nullable-friendly).
    target_dtype in {'string','Int64','float','boolean','datetime'}
    """
    if target_dtype == "string":
        return s.astype("string")
    elif target_dtype == "Int64":
        return pd.to_numeric(s, errors="coerce").astype("Int64")
    elif target_dtype == "float":
        return pd.to_numeric(s, errors="coerce").astype("float")
    elif target_dtype == "boolean":
        # converte 0/1/'true'/'false' -> boolean; mantiene NA come <NA>
        s_num = pd.to_numeric(s, errors="ignore")
        try:
            # se già numerico 0/1
            return s_num.replace({1: True, 0: False}).astype("boolean")
        except Exception:
            return s.astype("string").str.strip().str.lower().map(
                {"true": True, "t": True, "1": True, "yes": True, "y": True,
                 "false": False, "f": False, "0": False, "no": False, "n": False}
            ).astype("boolean")
    elif target_dtype == "datetime":
        return pd.to_datetime(s, errors="coerce")
    else:
        # fallback: nessun cast
        return s

def apply_schema(df: pd.DataFrame, schema: dict) -> pd.DataFrame:
    """
    >>> MODIFICA: applica lo schema (solo alle colonne presenti).
    """
    for col, t in schema.items():
        if col in df.columns:
            df[col] = cast_series(df[col], t)
    return df

def remap_schema_for_renames(schema: dict, rename_map: dict) -> dict:
    """
    >>> MODIFICA: se una colonna è stata rinominata (collisione),
    propaga il dtype alla colonna rinominata.
    """
    out = schema.copy()
    for original, renamed in rename_map.items():
        if original in schema:
            out[renamed] = schema[original]
            # opzionale: rimuovi l'originale; utile perché nel df non esisterà più
            out.pop(original, None)
    return out

def main():
    # 1) Carico i tre CSV filtrando alle colonne richieste (se esistono)
    df_a = load_csv(INPUT_A, COLS_A).copy()
    df_b = load_csv(INPUT_B, COLS_B).copy()
    df_c = load_csv(INPUT_C, COLS_C).copy()

    # state in Int64 (successful=1, failed=0)
    if "state" in df_a.columns:
        df_a["state"] = (
            df_a["state"]
            .astype("string")
            .str.strip()
            .str.lower()
            .map({"successful": 1, "failed": 0})
            .astype("Int64")
        )
    
    # created_at: estrai ANNO e MESE dal valore data di input
    if "created_at" in df_a.columns:
        _dt = pd.to_datetime(df_a["created_at"], errors="coerce")
        df_a["created_at_month"] = _dt.dt.month.astype("Int64")  # >>> AGGIUNTA
        df_a["created_at"] = _dt.dt.year.astype("Int64")         # (come prima)



    # 2) Drop duplicati su 'id' in ciascun DataFrame (teniamo l'ultima occorrenza)
    for name, df in (("A", df_a), ("B", df_b), ("C", df_c)):
        if "id" not in df.columns:
            raise ValueError(f"Nel CSV {name} manca la colonna 'id'.")
        before = len(df)
        df.drop_duplicates(subset=["id"], keep="last", inplace=True)
        after = len(df)
        if before != after:
            print(f">>> Rilevati duplicati su 'id' in {name}: {before - after} righe rimosse.")

    # 3) Gestione collisioni di nomi (escluso 'id'):
    cols_a_set = set(df_a.columns) - {"id"}
    rename_b = {}
    for col in (set(df_b.columns) - {"id"}):
        if col in cols_a_set:
            rename_b[col] = col + SUFFIX_B
    if rename_b:
        df_b = df_b.rename(columns=rename_b)

    cols_a_b_set = (set(df_a.columns) | set(df_b.columns)) - {"id"}
    rename_c = {}
    for col in (set(df_c.columns) - {"id"}):
        if col in cols_a_b_set:
            rename_c[col] = col + SUFFIX_C
    if rename_c:
        df_c = df_c.rename(columns=rename_c)

    # schemi ai rename (se presenti)
    dtype_b_effective = remap_schema_for_renames(DTYPE_B, rename_b)
    dtype_c_effective = remap_schema_for_renames(DTYPE_C, rename_c)

    # 4) Merge INNER su 'id'
    merged = (
        df_a.merge(df_b, on="id", how="inner")
            .merge(df_c, on="id", how="inner")
    )

    # 5) Verifica univocità 'id' dopo il merge
    dup_after = merged["id"].duplicated().sum()
    if dup_after > 0:
        print(f"ATTENZIONE: trovati {dup_after} id duplicati dopo il merge. Verranno rimossi mantenendo l'ultima occorrenza.")
        merged = merged.drop_duplicates(subset=["id"], keep="last")

    # 6) Riordino colonne: id, A, B, C (rispettando eventuali rinomine)
    def actual_cols(df, desired_list):
        return [c for c in desired_list if c in df.columns and c != "id"]

    A_cols_final = actual_cols(merged, COLS_A)

    COLS_B_effective = []
    for c in COLS_B:
        if c == "id":
            continue
        c_eff = rename_b.get(c, c)
        if c_eff in merged.columns:
            COLS_B_effective.append(c_eff)

    COLS_C_effective = []
    for c in COLS_C:
        if c == "id":
            continue
        c_eff = rename_c.get(c, c)
        if c_eff in merged.columns:
            COLS_C_effective.append(c_eff)

    ordered_cols = ["id"] + A_cols_final + COLS_B_effective + COLS_C_effective
    remaining = [c for c in merged.columns if c not in ordered_cols]
    merged = merged[ordered_cols + remaining]

    # casting dei tipi (post-merge), unendo gli schemi
    # 'id' sempre string
    merged["id"] = merged["id"].astype("string")

    full_schema = {}
    full_schema.update(DTYPE_A)
    full_schema.update(dtype_b_effective)
    full_schema.update(dtype_c_effective)

    merged = apply_schema(merged, full_schema)

    # 7) Salvataggio
    os.makedirs(os.path.dirname(OUTPUT_CSV) or ".", exist_ok=True)
    merged.to_csv(OUTPUT_CSV, index=False, encoding="utf-8")

    # 8) Log riepilogo
    print(">>> JOIN completato + casting tipi.")
    print(f" - Righe in A: {len(df_a)}")
    print(f" - Righe in B: {len(df_b)}")
    print(f" - Righe in C: {len(df_c)}")
    print(f" - Righe in output (INNER su tutti): {len(merged)}")
    print(f" - Output: {OUTPUT_CSV}")

if __name__ == "__main__":
    main()
