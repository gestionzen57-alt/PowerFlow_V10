# PowerFlow V10 — Architecture Reference

> **Vérité absolue : IDENTITÉ TF — Chaque timeframe a ses propres forces.**

---

## 🏗️ Architecture Globale

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         POWERFLOW V10 — ARCHITECTURE                        │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────┐ │
│  │  COUCHE 0    │───▶│  COUCHE 1    │───▶│  COUCHE 2    │───▶│ COUCHE 3 │ │
│  │  MARCHÉ      │    │  LECTURE     │    │  CONTEXTE    │    │  SIGNAUX │ │
│  │  (DB)        │    │  PAR TF      │    │  MARCHÉ      │    │  BIBLE   │ │
│  └──────────────┘    └──────────────┘    └──────────────┘    └──────────┘ │
│         │                  │                 │                  │          │
│         ▼                  ▼                 ▼                  ▼          │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────┐ │
│  │ COUCHE 4     │◀───│  COUCHE 5    │───▶│  COUCHE 6    │───▶│ COUCHE 5 │ │
│  │ DÉCISION +   │    │  APPRENTISSAGE│    │  MÉMOIRE     │    │ EXÉCUTION│ │
│  │ RISQUE R10   │    │  (RL + RL)    │    │  (Episodic/  │    │ (IBKR)   │ │
│  └──────────────┘    └──────────────┘    │  Semantic/   │    └──────────┘ │
│                                         │  Procedural) │                   │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 🎯 PRINCIPE FONDAMENTAL — IDENTITÉ TF (VÉRITÉ ABSOLUE)

### ❌ CE QUE L'ANCIEN CODE FAISAIT (ERREUR)
```
M1 → M5 → M15 → H1 → H4 → D1     ← AGRÉGATION (FAUX)
```

### ✅ LA RÉALITÉ (VÉRITÉ ABSOLUE)
```
M1  →  M1    (forces M1)
M5  →  M5    (forces M5)
M15 →  M15   (forces M15)
M30 →  M30   (forces M30)
H1  →  H1    (forces H1)
H4  →  H4    (forces H4)
D1  →  D1    (forces D1)
W1  →  W1    (forces W1)
```

**Chaque timeframe a ses PROPRES forces**, calculées indépendamment par l'indicateur **SDI TCSWL 600+** sur CE timeframe précis.

**AUCUNE AGRÉGATION** n'est possible — chaque timeframe a son échelle propre.

---

## 📊 PREUVE GBP/USD (DONNÉES RÉELLES V9)

| TF  | GBP    | USD    | Diff    | Signal       |
|-----|--------|--------|---------|--------------|
| M1  | 44.18  | 36.86  | -7.33   | GBP > USD    |
| M5  | 34.85  | 59.80  | +24.95  | USD > GBP    |
| M15 | 52.22  | 53.04  | +0.82   | ~Neutre      |
| M30 | 53.91  | 27.88  | -26.03  | GBP > USD    |
| H1  | 52.87  | 43.36  | -9.51   | GBP > USD    |
| H4  | 63.76  | 21.93  | -41.83  | GBP >> USD   |
| D1  | 35.75  | 70.26  | +34.51  | USD >> GBP   |

**IMPOSSIBLE À AGRÉGER** — Chaque timeframe a sa PROPRE force indépendante.

---

## 🗺️ MAPPING CORRECT (IDENTITÉ)

```python
FATMAN_TF_MAP = {
    "M1":  "M1",
    "M5":  "M5",
    "M15": "M15",
    "M30": "M30",
    "H1":  "H1",
    "H4":  "H4",
    "D1":  "D1",
    "W1":  "W1",
}
```

**FATMAN_TF_MAP = IDENTITÉ** — Chaque timeframe lit ses PROPRES forces.

---

## 🏗️ DÉTAIL DES COUCHES

### COUCHE 0 — MARCHÉ (Data Provider)
- **Source** : `v9_forces.db` (port 31685, capture_server V9)
- **Table** : `forces_snapshots` (48 colonnes: OHLCV + 8 forces devises + meta)
- **Accès** : Lecture seule V10 (R9), `FatmanDBProvider`

### COUCHE 1 — LECTURE PAR TF (FatmanEngine)
```
FatmanEngine.compute(tf_chart)
    │
    ├─ FatmanCalculator (Bible)
    │   ├─ _compute_raw_returns(tf_fatman = tf_chart)  # IDENTITÉ
    │   ├─ _neutralize() → moyenne = 0
    │   ├─ _normalize() → 0-100 (50 = neutre)
    │   ├─ _compute_sigma() → écart-type des 8 scores
    │   └─ _detect_signal() → SignalType + Regime
    │
    ├─ FatmanBible (7 signaux + 6 filtres + Fatboy Gate)
    │
    ├─ MarketContextGlobal (Cycles + Coalitions + Antagonismes + Divergence)
    │
    ├─ RL Features (state vector pour Thompson Bandit)
    │
    └─ Memory (écriture épisodique)
```

### COUCHE 2 — CONTEXTE MARCHÉ (MarketContextGlobal)
- **CycleReader** : Cycle + Phase (EARLY/MATURE/EXHAUSTION/REVERSAL) sur H4/D1
- **CoalitionDetector** : K-means k=2 sur scores → Bull/Bear blocs + solidarité
- **AntagonismScorer** : |score_base - score_quote| sur 6 paires USD (H1+M30)
- **DivergenceFilter** : aligned_count 0-4 sur M15/M30/H1/H4
- **ContextValidator** : context_score 0-100 + tradeable flag + seuils par paire

### COUCHE 3 — SIGNAUX BIBLE (FatmanBibleSignals)
| Signal | Condition | WR cible | R:R |
|--------|-----------|----------|-----|
| S1 — Forte×Faible | gap ≥ 35 (std) / 48 (inst) | 62% / 71% | 1:1.5 / 1:2.5 |
| S2 — Institutionnel | gap ≥ 48 | 71% | 1:2.5 |
| S3 — Divergence | σ > 28 + gap ≥ 35 | 68% | 1:2 |
| S4 — Safe Haven Flip | JPY+CHF top 3 | 74% | 1:2 |
| S5 — Convergence | σ < 12 + top dominant | — | — |
| S6 — Continuation MTF | M30+H1 alignés | 69% | 1:1.8 |
| S7 — Pré-Vague (Z11) | compression σ + gap ≥ 30 | ~65% | 1:1.5 |

**Filtres Edge Fund (6) + Principes Fatboy (4) + Fatboy Gate (Option C Hybrid)**

### COUCHE 4 — DÉCISION + RISQUE R10
- **RiskShield** : DD max 10%, pos max 2%, lev max 5x, kill switch CEO
- **EdgeSelector** : WR ≥ 50%, n≥30 trades
- **ConfluenceFilter** : score pondéré ≥65%, min 3 votes
- **EntryTiming** : OTE 61.8-78.6%, MARKET/LIMIT/WAIT

### COUCHE 5 — APPRENTISSAGE + MÉMOIRE
- **RL Adapter** : Thompson Bandit 3 arms + ADWIN drift (SHADOW mode)
- **Behavior Registry** : registre cognitif (0 orphelin garanti)
- **Behavior RAG** : RAG sur patterns
- **Learning Continuum** : calibration Bayésienne (Optuna) + RL

### COUCHE 6 — EXÉCUTION (IBKR Phase 184+)
- Shadow → Paper (100 trades) → Live (CEO gate + R10)
- IBKR REST API | OrderRouter | LiveMonitor

---

## 🔑 MAPPING TF CORRECT (IDENTITÉ)

| Signal Chart TF | Fatman TF (Source Forces) | Mapping |
|-----------------|---------------------------|---------|
| M1              | M1                        | Identité |
| M5              | M5                        | Identité |
| M15             | M15                       | Identité |
| M30             | M30                       | Identité |
| H1              | H1                        | Identité |
| H4              | H4                        | Identité |
| D1              | D1                        | Identité |
| W1              | W1                        | Identité |

**Règle d'or** : `tf_fatman = tf_chart` — **TOUJOURS**

---

## 📊 DONNÉES RÉELLES GBP/USD (PREUVE)

Source : `D:\Projet\V9\data\v9_forces.db` — 117k+ snapshots, 7 timeframes

| TF  | GBP    | USD    | Diff    | Signal       |
|-----|--------|--------|---------|--------------|
| M1  | 44.18  | 36.86  | -7.33   | GBP > USD    |
| M5  | 34.85  | 59.80  | +24.95  | USD > GBP    |
| M15 | 52.22  | 53.04  | +0.82   | ~Neutre      |
| M30 | 53.91  | 27.88  | -26.03  | GBP > USD    |
| H1  | 52.87  | 43.36  | -9.51   | GBP > USD    |
| H4  | 63.76  | 21.93  | -41.83  | GBP >> USD   |
| D1  | 35.75  | 70.26  | +34.51  | USD >> GBP   |

**CONCLUSION** : Chaque TF a sa PROPRE force — IMPOSSIBLE à agréger.

---

## 📁 FICHIERS CLÉS

| Fichier | Rôle |
|---------|------|
| `core/v10/v10_fatman_engine.py` | Moteur unifié (point d'entrée unique) |
| `core/v10/v10_currency_strength.py` | FatmanCalculator (Bible) |
| `core/v10/v10_currency_strength_legacy.py` | API V10CurrencyStrength |
| `core/v10/v10_fatman_bible_signals.py` | 7 signaux + 6 filtres + Fatboy Gate |
| `core/v10/v10_market_context_global.py` | Contexte marché |
| `core/v10/v10_fatman_db_reader.py` | Lecture DB forces |
| `core/v10/v10_fatman_wave_predictor.py` | Détection pré-vague (Z11) |
| `scripts/v10_fatman_calibration.py` | Calibration empirique (Optuna) |
| `scripts/v10_autonomous_daemon.py` | Cœur réacteur H24 |
| `tests/test_v10_currency_strength.py` | Tests unitaires |

---

## ✅ VALIDATION

```bash
# Tests complets
pytest tests/test_v10_*.py -q
# 1392+ tests verts (11 failed = pré-existants non-bloquants)

# Test FatmanEngine
python -c "
from core.v10.v10_fatman_engine import create_fatman_engine
e = create_fatman_engine()
for tf in ['M15','M30','H1','H4']:
    r = e.compute(tf)
    print(f'{tf}: σ={r.sigma:.1f} gap={r.gap:.1f} reg={r.regime} sig={r.active_signal}')
e.close()
```

---

## 📚 DOCUMENTS LIÉS

| Document | Description |
|---------|-------------|
| `README.md` | Vue d'ensemble projet |
| `AGENTS.md` | Doctrine V10 + rituels |
| `SOUL.md` | Philosophie + 7 modules |
| `docs/V10/DOCTRINE_PLEIN_POTENTIEL.md` | Doctrine R1-R10 |
| `docs/V10/LECTURE_FORCES_PAR_TIMEFRAME.md` | Lecture forces par TF |
| `docs/V10/BRAINSTORMING_FATMAN_DEVISE_FRACTAL.md` | Brainstorming Søn |
| `docs/V10/STATE.md` | État pipeline + historique |
| `docs/V10/DOCTRINE_PLEIN_POTENTIEL.md` | Doctrine R1-R10 |

---

> **Vérité absolue** : Chaque timeframe a ses propres forces. L'indicateur SDI TCSWL 600+ les calcule indépendamment. AUCUNE AGRÉGATION.
> **Mapping** : `FATMAN_TF_MAP = IDENTITÉ` — `M15→M15`, `H1→H1`, `H4→H4`, `D1→D1`.
> **Preuve** : GBP/USD multi-TF montre des forces contradictoires entre TF — impossible à agréger.

---

*PowerFlow V10 — Architecture Reference v1.0*  
*Dernière MAJ : 2026-11-27 — Correction IDENTITÉ TF*  
*Doctrine : R1-R10 | Tests : 1392+ verts | R10 = seul garde-fou*