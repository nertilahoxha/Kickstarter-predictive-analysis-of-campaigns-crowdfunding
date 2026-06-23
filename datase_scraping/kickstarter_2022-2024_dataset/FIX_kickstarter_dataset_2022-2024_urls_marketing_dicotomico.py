#Filtra i file *_marketing e *_urls mantenendo solo gli ID presenti nel CSV base.

import pandas as pd
from pathlib import Path


IDS_CSV = r"dataset\02.dataset_dicotomico\Kickstarter_variabili_2022-2024_dicotomico.csv"   # estrarre gli ID


TARGET_FILES = [
    (r"dataset\01.dataset_clean\Kickstarter_2024-12_marketing.csv", r"dataset\02.dataset_dicotomico\Kickstarter_marketing_2022-2024_dicotomico.csv"),
    
    (r"dataset\01.dataset_clean\Kickstarter_2024-12_urls.csv",      r"dataset\02.dataset_dicotomico\Kickstarter_urls_2022-2024_dicotomico.csv"),
]

# --- Colonna ID (esplicita) ---
ID_COL = "id"

# ------------------------------------------------------------

def read_ids(csv_path: str, id_col: str) -> set:
    """Legge il CSV base ed estrae l'insieme degli ID come stringhe pulite."""
    df_ids = pd.read_csv(csv_path, dtype=str)
    if id_col not in df_ids.columns:
        raise KeyError(f"Colonna '{id_col}' non trovata in: {csv_path}")
    ids = (
        df_ids[id_col]
        .astype(str)
        .str.strip()
        .str.replace(r"\.0$", "", regex=True)  # gestisce eventuali import da Excel tipo 123.0
    )
    return set(ids.dropna().tolist())

def filter_file_by_ids(in_path: str, out_path: str, id_set: set, id_col: str):
    """Filtra un file mantenendo solo le righe con ID presenti in id_set."""
    df = pd.read_csv(in_path, dtype=str)
    original_cols = list(df.columns)
    if id_col not in df.columns:
        raise KeyError(f"Colonna '{id_col}' non trovata in: {in_path}")

    ids_in_file = (
        df[id_col]
        .astype(str)
        .str.strip()
        .str.replace(r"\.0$", "", regex=True)
    )

    mask = ids_in_file.isin(id_set)
    df_filt = df.loc[mask, original_cols]

    # Salva senza indice, UTF-8 con BOM (compatibile Excel). Puoi cambiare encoding se preferisci.
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    df_filt.to_csv(out_path, index=False, encoding="utf-8-sig")

    # Log essenziale
    missing = len(id_set.difference(set(ids_in_file[mask].tolist())))
    print(f"[OK] {in_path} -> {out_path}")
    print(f"     Righe input:  {len(df):>7} | Righe output: {len(df_filt):>7} | ID richiesti non presenti nel file: {missing}")

def main():
    print(">>> Lettura ID dal CSV base…")
    id_set = read_ids(IDS_CSV, ID_COL)
    print(f"ID unici letti: {len(id_set)}")

    print("\n>>> Filtraggio file di destinazione…")
    for in_path, out_path in TARGET_FILES:
        filter_file_by_ids(in_path, out_path, id_set, ID_COL)

    print("\nFatto.")

if __name__ == "__main__":
    main()
