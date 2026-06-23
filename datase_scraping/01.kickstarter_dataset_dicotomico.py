# -*- coding: utf-8 -*-
import pandas as pd

# ====== PERCORSI (modifica qui) ======
VAR_IN  = r"dataset_clean\Kickstarter_2024-12_variabili.csv"
URLS_IN = r"dataset_clean\Kickstarter_2024-12_urls.csv"
MKT_IN  = r"dataset_clean\Kickstarter_2024-12_marketing.csv"

VAR_OUT  = r"dataset_dicotomico\Kickstarter_2024-12_variabili_dicotomico.csv"
URLS_OUT = r"dataset_dicotomico\Kickstarter_2024-12_urls_dicotomico.csv"
MKT_OUT  = r"dataset_dicotomico\Kickstarter_2024-12_marketing_dicotomico.csv"
# =====================================

ALLOWED = {"successful", "failed"}

# === NEW: raccoglitore risultati per riepilogo finale ===
_results = []

# === MOD: helper per convertire in 0/1 valori come VERO/FALSO, true/false, booleani ===
def _to_01(series: pd.Series) -> pd.Series:
    """
    Converte una serie in 0/1.
    - Gestisce stringhe 'VERO'/'FALSO', 'true'/'false', '1'/'0'
    - Gestisce anche booleani True/False.
    Ritorna dtype Int64 per tollerare eventuali NaN senza rompere.
    """
    mapped = (
        series.astype(str)                     # normalizzo tutto a stringa
              .str.strip()
              .str.lower()
              .map({
                  "vero": 1, "falso": 0,
                  "true": 1, "false": 0,
                  "1": 1, "0": 0,
                  "si": 1, "sì": 1, "no": 0    # opzionale, per robustezza
              })
              .astype("Int64")
    )
    return mapped

def filter_two_states(src, dst):
    df = pd.read_csv(src)
    if "state" not in df.columns:
        raise ValueError(f"Colonna 'state' assente in: {src}")
    before = len(df)  # === NEW ===
    mask = df["state"].astype(str).str.strip().str.lower().isin(ALLOWED)
    kept_df = df.loc[mask]
    after = len(kept_df)  # === NEW ===

    # === MOD: SOLO per il file di variabili (VAR_OUT) trasformo le due colonne in 0/1 ===
    if dst == VAR_OUT:
        for col in ["prelaunch_activated", "staff_pick"]:
            if col in kept_df.columns:
                kept_df[col] = _to_01(kept_df[col])  # conversione robusta
            else:
                # commento informativo in console se la colonna non esiste
                print(f"AVVISO: colonna '{col}' non trovata in {src}, nessuna conversione eseguita.")

    kept_df.to_csv(dst, index=False)
    # stampa dettagliata per terminale (prima/dopo e %)
    pct = (after / before * 100) if before else 0  # === NEW ===
    print(f"OK: {src} -> {dst} | kept {after}/{before} ({pct:.1f}%)")

    # salva nel riepilogo finale
    _results.append({"src": src, "dst": dst, "before": before, "after": after})  # === NEW ===

# esecuzione pipeline
filter_two_states(VAR_IN,  VAR_OUT)
filter_two_states(URLS_IN, URLS_OUT)
filter_two_states(MKT_IN,  MKT_OUT)

# === NEW: Riepilogo finale tabellare ===
if _results:
    print("\n=== RIEPILOGO DICOTOMICO ===")
    print(f"{'File sorgente':<45} {'Out':<10} {'Before':>8} {'After':>8} {'Kept %':>7}")
    for r in _results:
        pct = (r["after"] / r["before"] * 100) if r["before"] else 0
        # mostro solo il nome file (non il path completo) per compattezza
        src_name = r['src'].split('\\')[-1].split('/')[-1]
        dst_name = r['dst'].split('\\')[-1].split('/')[-1]
        print(f"{src_name:<45} {dst_name:<10} {r['before']:>8} {r['after']:>8} {pct:>6.1f}%")
