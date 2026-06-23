"""
Join INNER su 'id' di 2 CSV (CSV_A, CSV_B) con selezione colonne
+ aggiunta colonne *_usd moltiplicando per 'static_usd_rate'.
Per 'Var_amount' aggiunge una colonna '_usd' moltiplicata per (static_usd_rate)^2.
- Case-insensitive per la conversione importi.
- Collisioni di nomi (tranne 'id'): colonne di B rinominate con suffisso.
"""

import os
import pandas as pd

# =========================
# CONFIGURAZIONE PERCORSI
# =========================
INPUT_A = r"dataset\03.dataset_cutoff50k\Kickstarter_2024-12_variabili_dicotomico_50k.csv"
INPUT_B = r"dataset\03.dataset_cutoff50k\Kickstarter_2024-12_rewards_dicotomico_50k_fixed.csv"

OUTPUT_CSV = r"dataset\03.dataset_cutoff50k\Kickstarter_2024-12_rewards_dicotomico_50k_fixed_usd.csv"

# ===================================================
# LISTE COLONNE (come negli script originali)
# ===================================================

# CSV_A (variabili_dicotomico_50k)
COLS_A = [
    "static_usd_rate",
]

# CSV_B (rewards_dicotomico_50k)
COLS_B = [
    "id",
    "rewards_count",
    "min_amount",
    "max_amount",
    "median_amount",
    "q1_amount",
    "q3_amount",
    "mean_amount",
    "var_amount",
    "currency",          
    "reward_amounts",
]

# ===================================================
# Opzioni rinomina in caso di collisione nomi di colonna
# (escluso 'id'): B -> suffisso_B
# ===================================================
SUFFIX_B = "_B"

# ===================================================
# COLONNE DI IMPORTO DA CONVERTIRE (matching case-insensitive)
# (lista mantenuta come nello script di conversione)
# ===================================================
AMOUNT_COLS = [
    "Min_amount",
    "Max_amount",
    "Median_amount",
    "Q1_amount",
    "Q3_amount",
    "Mean_amount",
    "Var_amount",  # Var_amount_usd = Var_amount × (static_usd_rate)^2
]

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

def build_case_map(columns):
    """Crea una mappa {nome_lower: nome_originale} per ricerca case-insensitive."""
    return {c.lower(): c for c in columns}

def find_col(case_map, colname):
    """Ritorna il nome originale della colonna se presente (case-insensitive), altrimenti None."""
    return case_map.get(colname.lower())

def main():
    # 1) Carico i due CSV filtrando alle colonne richieste (se esistono)
    df_a = load_csv(INPUT_A, COLS_A).copy()
    df_b = load_csv(INPUT_B, COLS_B).copy()

    # 2) Drop duplicati su 'id'
    for name, df in (("A", df_a), ("B", df_b)):
        if "id" not in df.columns:
            raise ValueError(f"Nel CSV {name} manca la colonna 'id'.")
        before = len(df)
        df.drop_duplicates(subset=["id"], keep="last", inplace=True)
        after = len(df)
        if before != after:
            print(f">>> Rilevati duplicati su 'id' in {name}: {before - after} righe rimosse.")

    # 3) Gestione collisioni di nomi (escluso 'id'):
    #    - se un nome di B esiste in A (tranne 'id'), rinomina in <col>+SUFFIX_B
    cols_a_set = set(df_a.columns) - {"id"}
    rename_b = {}
    for col in (set(df_b.columns) - {"id"}):
        if col in cols_a_set:
            rename_b[col] = col + SUFFIX_B
    if rename_b:
        df_b = df_b.rename(columns=rename_b)

    # 4) Merge INNER su 'id'
    merged = df_a.merge(df_b, on="id", how="inner")

    # 5) Verifica univocità 'id' dopo il merge
    dup_after = merged["id"].duplicated().sum()
    if dup_after > 0:
        print(f"ATTENZIONE: trovati {dup_after} id duplicati dopo il merge. Verranno rimossi mantenendo l'ultima occorrenza.")
        merged = merged.drop_duplicates(subset=["id"], keep="last")

    # 6) Riordino colonne: id, A, B (post-rinomina)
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

    ordered_cols = ["id"] + A_cols_final + COLS_B_effective
    remaining = [c for c in merged.columns if c not in ordered_cols]
    merged = merged[ordered_cols + remaining]

    # =========================
    # 7) CONVERSIONE IN USD
    # =========================
    case_map = build_case_map(merged.columns)

    # trova static_usd_rate (case-insensitive, con fallback a possibili suffissi)
    rate_col = find_col(case_map, "static_usd_rate")
    if rate_col is None:
        for cand in ("static_usd_rate_b", "static_usd_rate_c"):
            rate_col = find_col(case_map, cand)
            if rate_col is not None:
                break
    if rate_col is None:
        raise KeyError("Colonna 'static_usd_rate' non trovata nel dataset unito (neanche con possibili suffissi).")

    rate_series = pd.to_numeric(merged[rate_col], errors="coerce")

    missing, created = [], []
    for col in AMOUNT_COLS:
        orig = find_col(case_map, col)
        if orig is None:
            missing.append(col)
            continue

        if col.lower() == "var_amount":
            # Var in USD: moltiplica per rate^2
            usd_col = f"{orig}_usd"
            merged[usd_col] = pd.to_numeric(merged[orig], errors="coerce") * (rate_series ** 2)
            created.append(usd_col)
        else:
            usd_col = f"{orig}_usd"
            merged[usd_col] = pd.to_numeric(merged[orig], errors="coerce") * rate_series
            created.append(usd_col)

    # 8) Salvataggio finale (direttamente nell'OUTPUT_CSV richiesto)
    os.makedirs(os.path.dirname(OUTPUT_CSV) or ".", exist_ok=True)
    merged.to_csv(OUTPUT_CSV, index=False, encoding="utf-8")

    # 9) Log riepilogo
    print(">>> JOIN completato + conversione USD.")
    print(f" - Righe in A: {len(df_a)}")
    print(f" - Righe in B: {len(df_b)}")
    print(f" - Righe in output (INNER): {len(merged)}")
    print(f" - Colonna tasso: {rate_col}")
    if created:
        print(f" - Colonne create: {', '.join(created)}")
    if missing:
        print(f" - Colonne indicate ma non trovate (saltate): {', '.join(missing)}")
    print(f" - Output: {OUTPUT_CSV}")

if __name__ == "__main__":
    main()
