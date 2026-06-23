
#Filtro Kickstarter per anno (created_at) e stato (successful/failed).

INPUT_CSV  = r"dataset\01.dataset_clean\Kickstarter_2024-12_variabili.csv"
OUTPUT_CSV = r"dataset\02.dataset_dicotomico\fix\Kickstarter_variabili_2024_dicotomico.csv"

YEARS_TO_KEEP = [2024,2023,2022] 

DATE_COL  = "created_at"      # anno
STATE_COL = "state"           

ALLOWED_STATES = {"successful", "failed"}   


import pandas as pd

def main():
    
    df = pd.read_csv(INPUT_CSV, dtype=str)  
    original_cols = list(df.columns)

    # 2) Parsing colonna DATE_COL (created_at)
    #    - dayfirst=True gestisce formati europei (es. 26/02/2024)
    #    - errors='coerce' mette NaT dove il parsing fallisce
    dt = pd.to_datetime(df[DATE_COL], errors="coerce", dayfirst=True, utc=False)

    # 3) Normalizzazione della colonna STATE_COL (lower/strip) + fix refusi comuni
    state_norm = df[STATE_COL].fillna("").str.strip().str.lower()


    # 4) Filtri:
    #    - anno in YEARS_TO_KEEP
    #    - state in ALLOWED_STATES
    mask_year  = dt.dt.year.isin(YEARS_TO_KEEP)
    mask_state = state_norm.isin(ALLOWED_STATES)
    mask = mask_year & mask_state

    df_filtered = df.loc[mask, original_cols]  # preserva stesso ordine/nomi colonne

    # 5) Salvataggio CSV senza indice, stessi separatori
    #    (usa UTF-8 con BOM per compatibilità Excel; togli 'encoding' se non serve)
    df_filtered.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")

    # Log console
    print(f"Righe input:   {len(df):>7}")
    print(f"Righe output:  {len(df_filtered):>7}")
    kept_years = ", ".join(map(str, YEARS_TO_KEEP))
    print(f"Anni tenuti:   {kept_years}")
    print(f"Stati tenuti:  {', '.join(sorted(ALLOWED_STATES))}")
    print(f"File scritto:  {OUTPUT_CSV}")

if __name__ == "__main__":
    main()
