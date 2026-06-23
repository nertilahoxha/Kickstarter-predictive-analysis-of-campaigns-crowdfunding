rm(list=ls())
library(dplyr)
library(forcats)
library(randomForest)
library(rpart)
library(caret)
library(pROC)

DEFAULT_THR <- 0.5    # soglia per la CM
POS_CLASS   <- "0"    # classe positiva fissa
set.seed(1)
setwd("C:/Users/galbisini/OneDrive - Sopra Steria/Desktop/Master/R")
data <- read.csv("Kickstarter_2024-12_JOIN_50k.csv",
                 sep=",", dec = ".", stringsAsFactors = TRUE,
                 na.strings = "NA", row.names = 1)

# Pulizia minima
data$id <- NULL
data$photo_present <- NULL
data$created_at_year <- NULL

# Feature "season"
data <- data %>%
  mutate(season = case_when(
    created_at_month %in% c(12,1,2)  ~ "Winter",
    created_at_month %in% c(3,4,5)   ~ "Spring",
    created_at_month %in% c(6,7,8)   ~ "Summer",
    created_at_month %in% c(9,10,11) ~ "Autumn",
    TRUE ~ "Sconosciuto"
  ))
data$created_at_month <- NULL

# Target come fattore
data$state <- factor(data$state, levels = c("0","1"))


num_vars <- c("goal_usd", "max_amount_usd", "min_amount_usd",
              "rewards_count", "var_amount_usd", "campaign_duration",
              "created_projects")

cat_vars <- c("country","season","slug_category","slug_sub_category",
              "prelaunch_activated","staff_pick","video_present")


data_clean <- data %>%
  select(all_of(num_vars), all_of(cat_vars), state) %>%
  na.omit()  # rimuove NA numeriche

# Celle vuote o "0" nelle categoriche diventano "Other"
for(col in cat_vars){
  data_clean[[col]] <- as.character(data_clean[[col]])
  data_clean[[col]][data_clean[[col]] %in% c("", "0")] <- "Other"
}


idx <- createDataPartition(data_clean$state, p = 0.7, list = FALSE)
train.df <- data_clean[idx, ]
test.df  <- data_clean[-idx, ]


for(col in cat_vars){
  train.df[[col]] <- factor(train.df[[col]])
  
  test.df[[col]] <- as.character(test.df[[col]])
  test.df[[col]][!test.df[[col]] %in% levels(train.df[[col]])] <- "Other"
  test.df[[col]] <- factor(test.df[[col]], levels = levels(train.df[[col]]))
}


train.df$slug_sub_category <- fct_lump_n(train.df$slug_sub_category, n = 15, other_level = "Other")
test.df$slug_sub_category  <- as.character(test.df$slug_sub_category)
test.df$slug_sub_category[!test.df$slug_sub_category %in% levels(train.df$slug_sub_category)] <- "Other"
test.df$slug_sub_category <- factor(test.df$slug_sub_category, levels = levels(train.df$slug_sub_category))


train.rf <- train.df
test.rf  <- test.df

# --- Ora puoi allenare Random Forest ---
set.seed(1)
mod.rf <- randomForest(state ~ ., data = train.rf,
                       ntree = 1000, mtry = 3, nodesize = 10, maxnodes = 15, importance = TRUE)


mod.tree <- rpart(
  state ~ ., 
  data = train.df,
  minsplit = 10,   # minimo numero di osservazioni per fare uno split
  maxdepth = 3,    # profondità massima dell’albero
  method = "class" # classificazione
)


set.seed(1)
mod.ada <- boosting(state ~ ., data = train.df,
                    mfinal = 100, control = rpart.control(maxdepth = 3))

# ==========================================
# FUNZIONI UTILI
# ==========================================
# ASE / Brier score
ase <- function(p, y01) mean((p - y01)^2, na.rm = TRUE)

# Classificazione da probabilità della classe POS_CLASS
classify <- function(p_pos, thr = 0.5, pos_lab = "0", neg_lab = "1") {
  ifelse(p_pos >= thr, pos_lab, neg_lab)
}

# Calcolo CM, Accuracy, ASE su y e p_pos dati
conf_and_metrics <- function(y_fac, p_pos, thr = 0.5, pos_lab = "0") {
  pred_cl <- factor(classify(p_pos, thr, pos_lab, setdiff(c("0","1"), pos_lab)),
                    levels = c("0","1"))
  cm <- confusionMatrix(pred_cl, y_fac, positive = pos_lab)
  y01 <- as.numeric(y_fac == pos_lab)
  list(
    CM  = cm,
    ACC = as.numeric(cm$overall["Accuracy"]),
    ASE = ase(p_pos, y01)
  )
}

# Soglia ottimale F1 (ricerca su griglia)
best_thr_f1 <- function(y_fac, p_pos, pos_lab = "0", grid = seq(0, 1, by = 0.001)) {
  best_f1 <- -Inf; best_thr <- 0.5
  for (t in grid) {
    pred <- factor(classify(p_pos, t, pos_lab, setdiff(c("0","1"), pos_lab)),
                   levels = c("0","1"))
    # Precision e Recall per la classe positiva
    TP <- sum(pred == pos_lab & y_fac == pos_lab)
    FP <- sum(pred == pos_lab & y_fac != pos_lab)
    FN <- sum(pred != pos_lab & y_fac == pos_lab)
    precision <- ifelse((TP + FP) == 0, 0, TP / (TP + FP))
    recall    <- ifelse((TP + FN) == 0, 0, TP / (TP + FN))
    f1 <- ifelse((precision + recall) == 0, 0, 2 * precision * recall / (precision + recall))
    if (f1 > best_f1) { best_f1 <- f1; best_thr <- t }
  }
  c(threshold = best_thr, F1 = best_f1)
}

# ==========================================
# PROBABILITÀ su TEST (classe positiva = "0")
# ==========================================
y_true <- factor(test.df$state, levels = levels(train.df$state))
y01    <- as.numeric(y_true == POS_CLASS)

# --- Probabilità predette ---
p_tree <- predict(mod.tree, newdata = test.df, type = "prob")[, POS_CLASS]
p_rf   <- predict(mod.rf,   newdata = test.df, type = "prob")[, POS_CLASS]

# AdaBoost: gestiamo il problema dei nomi delle colonne
pred_ada <- predict.boosting(mod.ada, newdata = test.df)

# Se non ci sono nomi, li aggiungiamo
if (is.null(colnames(pred_ada$prob))) {
  colnames(pred_ada$prob) <- levels(train.df$state)
}

p_ada <- pred_ada$prob[, POS_CLASS]

# ==========================================
# ROC / AUC su TEST (no-soglia) - confronto visivo
# ==========================================
roc_tree <- roc(response = y_true, predictor = p_tree, levels = levels(train.df$state), direction = ">")
roc_rf   <- roc(response = y_true, predictor = p_rf,   levels = levels(train.df$state), direction = ">")
roc_ada  <- roc(response = y_true, predictor = p_ada,  levels = levels(train.df$state), direction = ">")

# Plot ROC
plot.roc(roc_rf,   lwd = 3, col = "steelblue",  main = "ROC su TEST (positiva = 0)")
plot.roc(roc_tree, lwd = 3, col = "orange",     add = TRUE)
plot.roc(roc_ada,  lwd = 3, col = "seagreen",   add = TRUE)
legend("bottomright",
       legend = c(
         paste0("Random Forest  AUC = ", round(auc(roc_rf),   3)),
         paste0("Decision Tree  AUC = ", round(auc(roc_tree), 3)),
         paste0("AdaBoost       AUC = ", round(auc(roc_ada),  3))
       ),
       col = c("steelblue","orange","seagreen"), lwd = 3, bty = "n")


# ==========================================
# Soglie ottimali
# ==========================================
# 1) Youden J (da ROC) per ciascun modello
thr_youden_tree <- as.numeric(coords(roc_tree, "best", best.method = "youden", ret = "threshold"))
thr_youden_rf   <- as.numeric(coords(roc_rf,   "best", best.method = "youden", ret = "threshold"))
thr_youden_ada  <- as.numeric(coords(roc_ada,  "best", best.method = "youden", ret = "threshold"))

# 2) F1 massimo (ricerca su griglia densa)
thr_f1_tree <- best_thr_f1(y_true, p_tree)["threshold"]
thr_f1_rf   <- best_thr_f1(y_true, p_rf)["threshold"]
thr_f1_ada  <- best_thr_f1(y_true, p_ada)["threshold"]

cat("\n--- Soglie ---\n")
cat("Default 0.5   -> usata per confronto operativo\n")
cat("Youden (Tree) ->", round(thr_youden_tree, 3), "\n")
cat("Youden (RF)   ->", round(thr_youden_rf,   3), "\n")
cat("Youden (ADA)  ->", round(thr_youden_ada,  3), "\n")
cat("F1 (Tree)     ->", round(as.numeric(thr_f1_tree), 3), "\n")
cat("F1 (RF)       ->", round(as.numeric(thr_f1_rf),   3), "\n")
cat("F1 (ADA)      ->", round(as.numeric(thr_f1_ada),  3), "\n\n")

# ==========================================
# METRICHE su TEST per 3 scelte di soglia
# ==========================================
# Helper per compilare risultati di una riga
mk_row <- function(name, p, thr, y_true) {
  m <- conf_and_metrics(y_true, p, thr = thr, pos_lab = POS_CLASS)
  data.frame(
    Modello     = name,
    Soglia      = round(thr, 4),
    Accuracy    = round(m$ACC, 4),
    ASE         = round(m$ASE, 4),
    Sensitivity = round(m$CM$byClass["Sensitivity"], 4),
    Specificity = round(m$CM$byClass["Specificity"], 4),
    PosPredVal  = round(m$CM$byClass["Pos Pred Value"], 4),
    NegPredVal  = round(m$CM$byClass["Neg Pred Value"], 4),
    stringsAsFactors = FALSE
  )
}

# 1) Soglia default 0.5
res_default <- rbind(
  mk_row("Decision Tree", p_tree, DEFAULT_THR, y_true),
  mk_row("Random Forest", p_rf,   DEFAULT_THR, y_true),
  mk_row("AdaBoost",      p_ada,  DEFAULT_THR, y_true)
)

# 2) Soglia Youden
res_youden <- rbind(
  mk_row("Decision Tree", p_tree, thr_youden_tree, y_true),
  mk_row("Random Forest", p_rf,   thr_youden_rf,   y_true),
  mk_row("AdaBoost",      p_ada,  thr_youden_ada,  y_true)
)

# 3) Soglia F1
res_f1 <- rbind(
  mk_row("Decision Tree", p_tree, as.numeric(thr_f1_tree), y_true),
  mk_row("Random Forest", p_rf,   as.numeric(thr_f1_rf),   y_true),
  mk_row("AdaBoost",      p_ada,  as.numeric(thr_f1_ada),  y_true)
)

cat("=== RISULTATI su TEST (soglia = 0.5) ===\n"); print(res_default, row.names = FALSE)
cat("\n=== RISULTATI su TEST (soglia = Youden) ===\n"); print(res_youden, row.names = FALSE)
cat("\n=== RISULTATI su TEST (soglia = F1) ===\n"); print(res_f1, row.names = FALSE)


# ==========================================
# SCELTA SOGLIA ORIENTATA ALLA SENSITIVITY
# ==========================================

# Policy 1: massimizza la Sensitivity con Specificity >= 0.7
MIN_SPEC <- 0.7

best_thr_min_spec <- function(roc_obj, min_spec = 0.7) {
  all <- coords(roc_obj, x = "all",
                ret = c("threshold", "sensitivity", "specificity"),
                transpose = FALSE)
  ok <- all[ all$specificity >= min_spec, , drop = FALSE ]
  if (nrow(ok) == 0) ok <- all[which.max(all$specificity), , drop = FALSE]
  ok[ which.max(ok$sensitivity), , drop = FALSE ]
}

thr_tree_sens <- best_thr_min_spec(roc_tree, MIN_SPEC)$threshold
thr_rf_sens   <- best_thr_min_spec(roc_rf,   MIN_SPEC)$threshold
thr_ada_sens  <- best_thr_min_spec(roc_ada,  MIN_SPEC)$threshold

res_sens <- rbind(
  mk_row("Decision Tree", p_tree, thr_tree_sens, y_true),
  mk_row("Random Forest", p_rf,   thr_rf_sens,   y_true),
  mk_row("AdaBoost",      p_ada,  thr_ada_sens,  y_true)
)

cat("\n=== RISULTATI su TEST (soglia = max Sensitivity con Spec ≥ ", MIN_SPEC, ") ===\n", sep = "");print(res_sens[order(-res_sens$Sensitivity, -res_sens$Specificity), ], row.names = FALSE)

# Policy 2: massimizza Fβ (β>1 ⇒ più peso alla Sensitivity)
best_thr_fbeta <- function(y_fac, p_pos, pos_lab = "0",
                           beta = 2, grid = seq(0, 1, by = 0.001)) {
  best_thr <- 0.5; best_val <- -Inf
  for (t in grid) {
    pred <- factor(ifelse(p_pos >= t, pos_lab, setdiff(c("0","1"), pos_lab)),
                   levels = c("0","1"))
    TP <- sum(pred == pos_lab & y_fac == pos_lab)
    FP <- sum(pred == pos_lab & y_fac != pos_lab)
    FN <- sum(pred != pos_lab & y_fac == pos_lab)
    precision <- ifelse((TP+FP)==0, 0, TP/(TP+FP))
    recall    <- ifelse((TP+FN)==0, 0, TP/(TP+FN))
    b2 <- beta^2
    fbeta <- ifelse((b2*precision + recall)==0, 0,
                    (1+b2)*precision*recall/(b2*precision + recall))
    if (fbeta > best_val) { best_val <- fbeta; best_thr <- t }
  }
  c(threshold = best_thr, Fbeta = best_val)
}

beta_val <- 2  # F2 score
thr_tree_f2 <- as.numeric(best_thr_fbeta(y_true, p_tree, POS_CLASS, beta = beta_val)["threshold"])
thr_rf_f2   <- as.numeric(best_thr_fbeta(y_true, p_rf,   POS_CLASS, beta = beta_val)["threshold"])
thr_ada_f2  <- as.numeric(best_thr_fbeta(y_true, p_ada,  POS_CLASS, beta = beta_val)["threshold"])

res_f2 <- rbind(
  mk_row("Decision Tree", p_tree, thr_tree_f2, y_true),
  mk_row("Random Forest", p_rf,   thr_rf_f2,   y_true),
  mk_row("AdaBoost",      p_ada,  thr_ada_f2,  y_true)
)

cat("\n=== RISULTATI su TEST (soglia = max F", beta_val, ") ===\n", sep = ""); print(res_f2[order(-res_f2$Sensitivity, -res_f2$Specificity), ], row.names = FALSE)


# (Opzionale) LIFT su TEST per RF, utile per marketing targeting
# pr <- ROCR::prediction(p_rf, y01)
# perf_lift <- ROCR::performance(pr, "lift", "rpp")
# plot(perf_lift, main = "Lift Chart (positiva = 0)", lwd = 2); abline(h=1, lty=2)

