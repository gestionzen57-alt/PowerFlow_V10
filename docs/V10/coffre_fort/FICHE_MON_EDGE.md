# FICHE MON EDGE — Søn (PowerFlow V10)

> **Cible** : < 5 secondes de lecture | **Mise à jour** : 2026-11-30 | **Statut** : Vivante

---

## Résultats Observés — Étape 0 SDI TCSWL 600+ (30/11/2026)

| Métrique | Résultat | Preuve |
|----------|----------|--------|
| **Comparaison backup/live** | `maxΔ = 0.00` | Barres communes M1/M5/M15 ; forming→closed non mesuré |
| **Oscillateur** | Causal 0–100 | SDI TCSWL 600+ (Kalman + PELT + HMM) |
| **Repères affichés** | 30 / 50 / 70 | Validation statistique à compléter |
| **Somme des forces** | Variable | M1 : 279.27–493.37 ; M5 : 325.69–600.00 ; M15 : 200.00–600.00 |
| **Effet session** | À confirmer | Écarts antérieurs rapportés : M5 **+0.2855** / M15 **+0.2743** |

---

## 3 Piliers Organiques de Søn

1. **Orchestration Horaire** — Sessions Asia / London / NY / Fix / Rollover (filtre 4 sas)
2. **Manipulation Extrême / Prix** — Seuils 30/70 + ATR filter + Double-GAP
3. **Intercroisement Multi-Devises / Multi-TF** — **Sans mélange** (IDENTITÉ TF stricte : H1≠M30≠M15≠M5)

---

## 5 Mécaniques Robustes

| # | Mécanique | Règle Clé |
|---|-----------|-----------|
| 1 | **Anti-Congestion** | `dGBP × dUSD > 0` = CONG → veto entrée |
| 2 | **Double-GAP** | `dGBP × dUSD < 0` + `|dGBP|>P75` + `|dUSD|>P75` = DGAP fort |
| 3 | **Extreme Bend + ATR** | Force >70 ou <30 **ET** ATR expansion = signal |
| 4 | **Mini-Fatboy EUR/GBP & Coalitions** | EUR-GBP ≈ 0 = piège ; coalitions GBP+USD vs EUR = flux |
| 5 | **Masque 21h–23h UTC** | Zone morte post-US / pre-Asia → pas de scan |

---

## 5 Pièges Éliminés

1. Vendre/acheter alignement H1/M30 sans preuve M15/M5
2. Rang 8/8 M15 (ex: GBP 67) avec M5 congestion + EUR-GBP ≈ 0
3. Trade hors créneaux 08-10h / 13-17h Paris
4. Trade pendant WMR Fix (16h45-17h05) ou Rollover (22h-00h)
5. Mental < 7/10 → clic ego

---

## Règles Empiriques Déjà Validées en Live

### Règle #1 — 30/11 13h09 Paris (1.3061)
> **Ne jamais vendre/acheter un alignement H1/M30 quand la devise motrice est déjà en extreme (`>70` ou `<30`) tant que M15 reste en `CONG` et sans clôture M5 recroisant dans le sens du flux.**

### Cas d'école Pre-Londres — 30/11 05h00-06h45 UTC
> **Un rang 8/8 sur M15 (`GBP 67.0`) est un piège quand M5 congestionne puis se retourne 1h avant M15 avec `EUR-GBP ≈ 0`.**

---

## Scorecard Discipline (Hebdo)

| Semaine | Séances | Discipline % | Trades Plan | Trades Hors Plan | Veto Mental | Notes |
|---------|---------|--------------|-------------|------------------|-------------|-------|
| S1 | - | - | - | - | - | Phase 1 |

**Objectif Phase 3** : >85% discipline sur 4 semaines consécutives avant Prop Firm (Q1 2027).
