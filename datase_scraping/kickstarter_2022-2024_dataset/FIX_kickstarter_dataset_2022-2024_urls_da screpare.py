#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Sottrae gli ID del file 'DA_SOTTRARRE' dal file 'BASE' e
scrive un TERZO CSV identico al BASE ma filtrato.

- Mantiene esattamente le stesse colonne e lo stesso ordine del BASE.
- Tratta gli ID come stringhe e rimuove eventuali '.0' tipici degli export Excel.
- Logga righe input/output e righe rimosse.
"""

import pandas as pd
from pathlib import Path

# --- PERCORSI (MODIFICA QUI) ---
BASE_CSV        = r"dataset\02.dataset_dicotomico\Kickstarter_urls_2022-2024_dicotomico.csv"      # file da cui partire (verrà filtrato)
DA_SOTTRARRE_CSV= r"dataset\03.dataset_cutoff50k\Kickstarter_2024-12_urls_dicotomico_50k.csv"        # contiene gli ID da rimuovere
OUT_CSV         = r"dataset\02.dataset_dicotomico\Kickstarter_urls_2022-2024_dicotomico_da riscrpepare.csv"  # terzo file in output

# --- COLONNA ID (ESPlicita) ---
ID_COL = "id"

# ------------------------------------------------------------

def read_id_set(path: str, id_col: str) -> set:
    """Ritorna l'insieme degli ID (stringhe pulite) da un CSV."""
    df = pd.read_csv(path, dtype=str)
    if id_col not in df.columns:
        raise KeyError(f"Colonna '{id_col}' non trovata in: {path}")
    ids = (
        df[id_col]
        .astype(str)
        .str.strip()
        .str.replace(r"\.0$", "", regex=True)  # gestisce '123.0' -> '123'
    )
    return set(ids.dropna().tolist())

def main():
    # 1) Leggi gli ID da sottrarre
    ids_to_remove = read_id_set(DA_SOTTRARRE_CSV, ID_COL)
    print(f"ID da sottrarre: {len(ids_to_remove)}")

    # 2) Leggi il BASE mantenendo l'ordine delle colonne
    df_base = pd.read_csv(BASE_CSV, dtype=str)
    original_cols = list(df_base.columns)
    if ID_COL not in df_base.columns:
        raise KeyError(f"Colonna '{ID_COL}' non trovata in: {BASE_CSV}")

    # 3) Normalizza gli ID del BASE
    base_ids_norm = (
        df_base[ID_COL]
        .astype(str)
        .str.strip()
        .str.replace(r"\.0$", "", regex=True)
    )

    # 4) Filtra (tieni solo righe i cui ID NON sono in ids_to_remove)
    mask_keep = ~base_ids_norm.isin(ids_to_remove)
    df_out = df_base.loc[mask_keep, original_cols]

    # 5) Scrivi il TERZO CSV
    Path(OUT_CSV).parent.mkdir(parents=True, exist_ok=True)
    df_out.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")

    # 6) Log
    print(f"Righe BASE input:  {len(df_base):>7}")
    print(f"Righe OUT output:  {len(df_out):>7}")
    print(f"Righe rimosse:     {len(df_base) - len(df_out):>7}")
    print(f"File scritto:      {OUT_CSV}")

if __name__ == "__main__":
    main()
