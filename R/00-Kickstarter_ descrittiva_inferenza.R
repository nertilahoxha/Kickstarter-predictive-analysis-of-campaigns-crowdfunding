setwd("C:\\Users\\nertila.hoxha\\Downloads")


data <- read.csv("Kickstarter_2024-12_JOIN_modelli_50k (3).csv",
                 sep=",", dec = ".", stringsAsFactors = TRUE,
                 na.strings = "NA", row.names = 1)
summary(data)
head(data)

# Rimuovi le colonne 'id' e 'photo_present'
data$id <- NULL
data$photo_present <- NULL
data$created_at_year <- NULL
head(data)
num_categories <- length(unique(data$slug_category))
cat("Numero di categorie:", num_categories, "\n")

#Frequenze per per ogni categoria
category_counts <- table(data$slug_category)
print(category_counts)

#Frequenze per per ogni sotto categoria
sub_category_counts <- table(data$slug_sub_category)
print(sub_category_counts)

#### Numero di sottocategorie per ogni categoria
subcat_per_cat <- tapply(data$slug_sub_category, data$slug_category, function(x) length(unique(x)))
print(subcat_per_cat)

library(ggplot2)

# Creiamo il data frame dalla lista
subcat_df <- data.frame(
  category = names(subcat_per_cat),
  num_subcategories = as.numeric(subcat_per_cat)
)

# Grafico a barre con count sulle barre
col1 <- rgb(174,197,152,alpha = 100, maxColorValue = 255)
col2 <- rgb(201,175,56,alpha = 100, maxColorValue = 255)

ggplot(subcat_df, aes(x = reorder(category, -num_subcategories), y = num_subcategories)) +
  geom_bar(stat = "identity", fill = col1) +
  geom_text(aes(label = num_subcategories), vjust = -0.5, size = 3.5) +
  labs(
    title = "Numero di sottocategorie per categoria",
    x = "Categoria",
    y = "Numero di sottocategorie"
  ) +
  theme_minimal() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1))

##### info dettagliato sulle sottocategorie per ogni categoria
unique(data[, c("slug_category", "slug_sub_category")])
unique_pairs <- unique(data[, c("slug_category", "slug_sub_category")])
ordered_pairs <- unique_pairs[order(unique_pairs$slug_category, unique_pairs$slug_sub_category), ]
print(ordered_pairs)
# Aggiungiamo colonne con il numero di progetti 1 e 0ordered_pairs$projects_success <- mapply(function(cat, subcat) {
ordered_pairs$projects_success <- mapply(function(cat, subcat) {
  sum(data$slug_category == cat & data$slug_sub_category == subcat & data$state == 1, na.rm = TRUE)
}, ordered_pairs$slug_category, ordered_pairs$slug_sub_category)
print(ordered_pairs)

ordered_pairs$projects_failed <- mapply(function(cat, subcat) {
  sum(data$slug_category == cat & data$slug_sub_category == subcat & data$state == 0, na.rm = TRUE)
}, ordered_pairs$slug_category, ordered_pairs$slug_sub_category)
print(ordered_pairs)

################################### I GRAFICI PER OGNI SOTTOC CATEGORIA##############################
library(ggplot2)
library(dplyr)
library(tidyr)
col1 <- rgb(174,197,152,alpha = 100, maxColorValue = 255)
col2 <- rgb(201,175,56,alpha = 100, maxColorValue = 255)
# Trasforma i dati in formato lungo
all_data <- ordered_pairs %>%
  mutate(total_projects = projects_success + projects_failed) %>%
  pivot_longer(cols = c(projects_success, projects_failed),
               names_to = "state",
               values_to = "count") %>%
  mutate(state = recode(state,
                        projects_success = "Success",
                        projects_failed = "Failed"))

# Prendi tutte le categorie uniche
categories <- unique(all_data$slug_category)

# Cartella dove salvare i grafici
output_dir <- "C:/Users/nertila.hoxha/Downloads/plots/"
dir.create(output_dir, showWarnings = FALSE)  # crea la cartella se non esiste

# Loop per creare e salvare un grafico per ogni categoria
for(cat in categories){
  
  cat_data <- all_data %>% 
    filter(slug_category == cat) %>%
    # Raggruppa per sottocategoria e ordina per numero totale di progetti
    group_by(slug_sub_category) %>%
    ungroup() %>%
    arrange(desc(total_projects)) %>%
    mutate(slug_sub_category = factor(slug_sub_category, levels = unique(slug_sub_category)))
  
  # Salta la categoria se non ci sono dati
  if(nrow(cat_data) == 0) next
  
  # Crea il grafico
  p <- ggplot(cat_data, aes(x = slug_sub_category, y = count, fill = state)) +
    geom_bar(stat = "identity") +
    geom_text(aes(label = count), position = position_stack(vjust = 0.5), size = 3) +
    labs(x = "Sottocategoria", y = "Numero di progetti", fill = "Stato") +
    theme(axis.text.x = element_text(angle = 45, hjust = 1, size = 10)) +
    scale_fill_manual(values = c("Success" = col1, "Failed" = col2)) +
    ggtitle(paste("Progetti riusciti vs falliti - Categoria:", cat))
  
  # Salva il grafico in PNG
  file_name <- paste0(output_dir, "Progetti_", gsub("[^A-Za-z0-9]", "_", cat), ".png")
  ggsave(filename = file_name, plot = p, width = 10, height = 6, dpi = 300)
  
  # Mostra il grafico (opzionale)
  print(p)
}


### LA % Progetti failed o succeful per ogni categoria
prop.table(table(data$slug_category, data$state), margin = 1)

library(dplyr)
library(tidyr)
library(ggplot2)
col1 <- rgb(174,197,152,alpha = 100, maxColorValue = 255)
col2 <- rgb(201,175,56,alpha = 100, maxColorValue = 255)
# Calcolo percentuali di success/fail per categoria
category_summary_perc <- data %>%
  group_by(slug_category) %>%
  summarise(
    success = sum(state == 1, na.rm = TRUE),
    failed = sum(state == 0, na.rm = TRUE),
    total = n()
  ) %>%
  mutate(
    perc_success = (success / total) * 100,
    perc_failed = (failed / total) * 100
  ) %>%
  select(slug_category, perc_success, perc_failed)

# Trasformiamo in formato long per ggplot
category_summary_long <- category_summary_perc %>%
  pivot_longer(
    cols = c("perc_success", "perc_failed"),
    names_to = "status",
    values_to = "percentage"
  )

# Ordine e nomi delle etichette
category_summary_long$status <- factor(category_summary_long$status,
                                       levels = c("perc_failed", "perc_success"),
                                       labels = c("Fallimento", "Successo"))

# Grafico a barre impilate con etichette %
ggplot(category_summary_long, aes(x = slug_category, y = percentage, fill = status)) +
  geom_bar(stat = "identity", position = "stack") +
  geom_text(aes(label = paste0(round(percentage, 1), "%")),
            position = position_stack(vjust = 0.5), size = 3, color = "black") +
  labs(
    title = "Percentuale di progetti di successo e fallimento per categoria",
    x = "Categoria",
    y = "Percentuale (%)",
    fill = "Stato del progetto"
  ) +
  scale_fill_manual(values = c(col2, col1)) +  
  theme_minimal() +
  theme(
    axis.text.x = element_text(angle = 45, hjust = 1),
    plot.title = element_text(face = "bold", hjust = 0.5)
  )


# Categorie chisq tets
table_cat <- table(data$slug_category, data$state)
print(table_cat)
chisq.test(table_cat)

# Sottocategorie chisq tets
table_cat <- table(data$slug_sub_category, data$state)
print(table_cat)
chisq.test(table_cat)

# Tabella di contingenza
table_cat_sub_state <- table(data$slug_category, data$slug_sub_category, data$state)

# combinazioni categoria+sotto-categoria
#data$cat_sub <- paste(data$slug_category, data$slug_subcategory, sep = " - ")  ### quando si fa importance si commenta questa riga
#table_flat <- table(data$cat_sub, data$state)

# Test chi-quadrato
#chi2_test <- chisq.test(table_flat)
#chi2_test
######### CREATED_AT_MONTH   ################
####creo fasce per i mesi
library(dplyr)
data <- data %>%
  mutate(
    season = case_when(
      created_at_month %in% c(12, 1, 2) ~ "Winter",
      created_at_month %in% c(3, 4, 5)  ~ "Spring",
      created_at_month %in% c(6, 7, 8)  ~ "Summer",
      created_at_month %in% c(9, 10, 11) ~ "Autumn",
      TRUE ~ "Sconosciuto"
    )
  )
print(data$season)
table_cat <- table(data$season, data$state)
chisq.test(table_cat)

library(dplyr)
library(ggplot2)
library(tidyr)

# Calcolo delle percentuali di success/fail per ogni stagione
season_summary <- data %>%
  group_by(season) %>%
  summarise(
    success = sum(state == 1, na.rm = TRUE),
    failed = sum(state == 0, na.rm = TRUE),
    total = n()
  ) %>%
  mutate(
    perc_success = (success / total) * 100,
    perc_failed = (failed / total) * 100
  ) %>%
  select(season, perc_success, perc_failed)

# Trasformazione in formato long per ggplot
season_long <- season_summary %>%
  pivot_longer(
    cols = c("perc_success", "perc_failed"),
    names_to = "status",
    values_to = "percentage"
  )

# Ordine e nomi leggibili
season_long$status <- factor(season_long$status,
                             levels = c("perc_failed", "perc_success"),
                             labels = c("Failed", "Success"))

# Ordine stagionale corretto
col1 <- rgb(174,197,152,alpha = 100, maxColorValue = 255)
col2 <- rgb(201,175,56,alpha = 100, maxColorValue = 255)
season_long$season <- factor(season_long$season,
                             levels = c("Winter", "Spring", "Summer", "Autumn"))

# Grafico a barre impilate con etichette %
ggplot(season_long, aes(x = season, y = percentage, fill = status)) +
  geom_bar(stat = "identity") +
  geom_text(aes(label = paste0(round(percentage, 1), "%")),
            position = position_stack(vjust = 0.5), color = "black", size = 4) +
  scale_fill_manual(values = c(col2, col1)) +
  labs(
    title = "Percentuale di progetti di Successo e Fallimento per Stagione",
    x = "Stagione",
    y = "Percentuale (%)",
    fill = "Stato"
  ) +
  theme_minimal() +
  theme(
    plot.title = element_text(face = "bold", hjust = 0.5),
    axis.text.x = element_text(face = "bold")
  )

###############COUNTRY################à

num_country <- length(unique(data$country))
cat("Numero di COUNTRY:", num_country, "\n")

country_summary <- data %>%
  group_by(country) %>%
  summarise(
    projects_success = sum(state == 1, na.rm = TRUE),
    projects_failed = sum(state == 0, na.rm = TRUE),
    total_projects = n()
  ) %>%
  arrange(country)
print(country_summary)

# --- GRAFICO ---
country_long <- country_summary %>%
  select(country, projects_success, projects_failed, total_projects) %>%
  pivot_longer(cols = c(projects_success, projects_failed),
               names_to = "esito",
               values_to = "numero")

# Usa total_projects per l’ordinamento, ma solo da country_summary
ggplot(country_long, aes(x = reorder(country, total_projects), y = numero, fill = esito)) +
  geom_bar(stat = "identity") +
  labs(title = "Progetti riusciti e falliti per paese (Barre impilate)",
       x = "Paese",
       y = "Numero di progetti",
       fill = "Esito") +
  theme_minimal() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1))

table_country <- table(data$country, data$state)
chisq.test(table_country)

#######GOAL#############

#Ipotesi del test:H0 (nulla): i dati seguono una distribuzione normale
#H1 (alternativa): i dati non seguono una distribuzione normale
#Interpretazione del risultato: p-value < 0.05, rifiuti H0 i dati non sono normali p-value >= 0.05, non rifiuti H0, i dati possono essere considerati normali
library(nortest)
ad.test(data$goal_usd)  # Anderson-Darling
hist(data$goal_usd, breaks=50)
qqnorm(data$goal_usd); qqline(data$goal_usd)

library(nortest)
ad.test(data$var_amount_usd)  # Anderson-Darling
hist(data$var_amount_usd, breaks=50)
qqnorm(data$var_amount_usd); 
qqline(data$var_amount_usd)

ad.test(data$min_amount_usd)  # Anderson-Darling
hist(data$min_amount_usd, breaks=50)
qqnorm(data$min_amount_usd); 
qqline(data$min_amount_usd)

ad.test(data$max_amount_usd)  # Anderson-Darling
hist(data$max_amount_usd, breaks=50)
qqnorm(data$max_amount_usd); 
qqline(data$max_amount_usd)

#Il t-test qui è un t-test a un campione (one-sample t-test).
#Si verifica se la media del campione (mean(data$goal)) è significativamente diversa da mu.
#Ipotesi del test:
#H0 (nulla): la media del campione = 10000
#H1 (alternativa): la media del campione ≠ 10000
#Output: t-value, p-value, media del campione, ti dice se puoi rifiutare H0.

t.test(data$goal, mu = 10000)

# modello di classificazione importanza variabili
library(rpart)
library(rpart.plot)
data$created_at_month <- NULL
data$season <- as.factor(data$season)
names(data)

mod <- rpart(state ~ ., data = data, method = "class", control = rpart.control(cp = 0.01))

# visualizza l’albero
rpart.plot(mod)
mod$variable.importance

# Mostra l'importanza delle variabili
mod$variable.importance


#Test solo di importanza variabile season
mod_season <- rpart(state ~ season, data = data, method = "class", control = rpart.control(cp = 0.01))
rpart.plot(mod_season)
mod_season$variable.importance
library(ggplot2)

imp <- data.frame(
  Variable = names(mod$variable.importance),
  Importance = as.numeric(mod$variable.importance)
)

ggplot(imp, aes(x = reorder(Variable, Importance), y = Importance)) +
  geom_bar(stat = "identity", fill = col1) +
  coord_flip() +
  labs(title = "Importanza delle variabili", x = "Variabile", y = "Importanza") +
  theme_minimal() +
  theme(plot.title = element_text(hjust = 0.5, face = "bold"))

# Lista delle variabili categoriche
# Lista delle variabili categoriche utili per chi-quadrato
# Discretizza le variabili numeriche in 4 bin
num_vars <- c("max_amount_usd", "min_amount_usd", "rewards_count", "var_amount_usd", "campaign_duration", "created_projects")

for(v in num_vars){
  data[[v]] <- cut(data[[v]], breaks = 4, include.lowest = TRUE)
}

# Lista finale di tutte le variabili da testare
categorical_vars <- c(
  "slug_category",
  "slug_sub_category",
  "season",
  "country",
  "staff_pick",
  "prelaunch_activated",
  "video_present",
  num_vars  # aggiungi le variabili discretizzate
)

# Loop per calcolare chi-quadrato + p-value
chi_results <- lapply(categorical_vars, function(var){
  tbl <- table(data[[var]], data$state)
  test <- chisq.test(tbl)
  data.frame(
    Variable = var,
    Chi_squared = round(test$statistic, 2),
    df = test$parameter,
    p_value = test$p.value,
    Significant = test$p.value < 0.05
  )
})

chi_results_df <- do.call(rbind, chi_results)
print(chi_results_df)
names(data)
cor(data[, sapply(data, is.numeric) & colnames(data) != "state"], use = "complete.obs")
names(data)

new_data <- data
write.csv(new_data, "data_transformed.csv", row.names = FALSE)


### ================================
### goal_usd vs state (0/1): t-test o Wilcoxon
### ================================

# 1) Dati puliti e fattorizzazione
df <- subset(data, !is.na(goal_usd) & state %in% c(0,1))
df$state_f <- factor(df$state, levels = c(0,1), labels = c("Failed","Success"))

# 2) Descrittive semplici per gruppo
cat("---- Descrittive per gruppo ----\n")
des <- aggregate(goal_usd ~ state_f, data = df, FUN = function(x)
  c(n = length(x), media = mean(x), mediana = median(x), sd = sd(x)))
des <- do.call(data.frame, des)
print(des); cat("\n")

# 3) Verifica normalità (Shapiro-Wilk) nei due gruppi
#    Nota: Shapiro richiede n<=5000 per avere p-value affidabili; campioniamo se necessario.
shap_p <- tapply(df$goal_usd, df$state_f, function(x) {
  x <- x[is.finite(x)]
  if (length(x) > 5000) set.seed(1); 
  if (length(x) > 5000) x <- sample(x, 5000)
  if (length(unique(x)) < 3) return(NA_real_)  # troppi valori uguali
  suppressWarnings(shapiro.test(x)$p.value)
})

shap_p <- tapply(df$min_amount_usd, df$state_f, function(x) {
  x <- x[is.finite(x)]
  if (length(x) > 5000) set.seed(1); 
  if (length(x) > 5000) x <- sample(x, 5000)
  if (length(unique(x)) < 3) return(NA_real_)  # troppi valori uguali
  suppressWarnings(shapiro.test(x)$p.value)
})

cat("---- Normalità (Shapiro p-value) ----\n")
print(shap_p); cat("\n")

cat("---- Normalità (Shapiro p-value) ----\n")
print(shap_p); cat("\n")

# 4) Scelta test:
#    - Se entrambi i gruppi ~normali (p>=0.05) -> Welch t-test (robusto a varianze diverse)
#    - Altrimenti -> Wilcoxon-Mann-Whitney (non parametrico)
use_ttest <- all(is.finite(shap_p)) && all(shap_p >= 0.05)

if (use_ttest) {
  cat("==> Dati ~normali in entrambi i gruppi: uso Welch t-test\n\n")
  tt <- t.test(goal_usd ~ state_f, data = df, var.equal = FALSE)
  print(tt)
  cat("\nInterpretazione: p-value < 0.05 -> media goal_usd diversa tra Failed e Success.\n")
} else {
  cat("==> Dati NON normali in almeno un gruppo: uso Wilcoxon-Mann-Whitney\n\n")
  wt <- wilcox.test(goal_usd ~ state_f, data = df, exact = FALSE, conf.int = TRUE)
  print(wt)
  cat("\nInterpretazione: p-value < 0.05 -> distribuzione/mediana goal_usd diversa tra gruppi.\n")
}

# Boxplot veloce per visualizzare le differenze
library(ggplot2)
ggplot(df, aes(x = state_f, y = goal_usd, fill = state_f)) +
  geom_boxplot(outlier.alpha = 0.4) +
  scale_y_continuous(labels = scales::comma) +
  labs(x = "Stato", y = "goal_usd", title = "goal_usd per stato (Failed vs Success)") +
  theme_minimal() + theme(legend.position = "none")


