# GPT SESSION PC — PASSATION POWERFLOW V10
**Date :** 2026-11-29 10:20 UTC  
**Auteur :** ZCode (Plein Potentiel Activé)  
**Contexte :** Bridge v11 corrigé, Health Check ALL PASSED, Prêt Live 22h ce soir  

---

## 🎯 MISSION GPT : CONTINUATION POST-DÉPLOIEMENT 22h

### Objectif Principal
**Surveiller le déploiement live ce soir 22h, valider les premiers trades paper, déclencher la boucle d'apprentissage auto (R4/R8), et faire évoluer le système vers l'autonomie totale.**

---

## 📊 ÉTAT SYSTÈME — VALIDÉ 10:11 UTC

| Composant | Version | Status | Détails |
|-----------|---------|--------|---------|
| **Bridge V10** | v11.0 (corrigé) | ✅ RUNNING | Port 31685 + ZMQ 5555, logs propres |
| **Fatman Engine** | v2.1.0 | ✅ OPÉRATIONNEL | Kalman, QForest, HMM+PELT, XGBoost |
| **EA V10** | v10.0.0 | ✅ COMPILÉ | 44.8 KB, 0E/0W, 8 charts GBPUSD |
| **DB Forming** | schema v1.0 | ✅ 1 bar M1 live | 9 tables, WAL, hot path |
| **DB Closed** | schema v1.0 | ✅ 8 233 bars histo | Partitions mensuelles, cold path |
| **DB Ticks M1** | schema v1.0 | ✅ Template ready | INSERT OR REPLACE, TTL 7j |
| **Tests** | - | ✅ 1403/1403 PASS | 0 failed, 3 skipped |
| **Risk Shield R10** | - | ✅ ACTIF | DD=0%, Kill Switch=OFF |

---

## 🔧 CORRECTIONS BRIDGE v11 (CE MATIN)

| Problème | Fichier | Solution |
|----------|---------|----------|
| Log spam EA (1/sec) | `v10_bridge_v11.py:787` | Rate-limit 30s/IP |
| MessagePack parsing | `v10_bridge_v11.py:98` | `use_msgpack=False` |
| `is_closed_bar` bool | `v10_bridge_v11.py:669` | Support bool + string |
| Schema `bar_time_utc` | `v10_bridge_v11.py:530, 570` | → `bar_close_time` |
| Ticks UNIQUE error | `v10_bridge_v11.py:600` | `INSERT OR REPLACE` |
| Stats bruit 30s | `v10_bridge_v11.py:86` | 60s |

---

## 🚀 COMMANDES CE SOIR 22h

```bash
# Terminal 1 — Bridge (lancer en premier)
python core/v10/v10_bridge_v11.py &

# Terminal 2 — Monitor (forces, régimes, signaux live)
python scripts/v10_monitor.py

# Terminal 3 — Cortex Live (décisions + CoT 5 étapes)
python core/v10/v10_cortex_live.py &

# Validation T+5min
python scripts/v10_health_check.py
```

---

## 📋 PRIORITÉS POST-DÉPLOIEMENT (GPT SESSION)

### 🔴 J+0 (Ce soir 22h → 23h)
- [ ] **Déploiement MT4** : 1 MT4 / 8 charts GBPUSD (M1→H4 selon `STATE.md`)
- [ ] **Health Check T+5min** : Bridge OPEN, ZMQ CONNECTED, Errors=0, Queue=0
- [ ] **Premiers logs Monitor** : Forces, régimes, signaux qui défilent
- [ ] **Premiers logs Cortex** : Chain-of-Thought 5 étapes visible

### 🟠 J+1 à J+3 (Premiers trades paper)
- [ ] **100+ trades paper** : Win Rate > 50%, Max DD < 3%
- [ ] **Validation edge OVERLAP** : 12-16 UTC, |delta_forces|≥15 → WR cible 58%+
- [ ] **Bayesian Thompson Bandit** : Premiers choix stratégiques (ICT OTE vs SMC BOS vs Regime)

### 🟡 J+7 (Semaine 1)
- [ ] **500+ trades** : WR > 52%, DD < 3%
- [ ] **Premier drift détecté** → Auto-recalibration (ADWIN)
- [ ] **Rapport hebdo** : Learning report JSON + métriques

### 🟢 J+14 à J+30
- [ ] **Genetic Search NSGA-III** : Génération 1, Pareto Sharpe/DD/Freq
- [ ] **Auto-deploy** si Sharpe>1.0 & DD<5% (R8)
- [ ] **IBKR Paper → Micro-lot 0.01 live** (R2)

---

## 📁 FICHIERS CLÉS À CONNAÎTRE

| Fichier | Rôle |
|---------|------|
| `STATE.md` | **État complet** — lire en premier |
| `docs/V10/DOCTRINE_PLEIN_POTENTIEL.md` | **La loi** — R1-R10 |
| `docs/V10/V10_SYSTEM_OVERVIEW.md` | Architecture complète |
| `docs/V10/V10_DEPLOYMENT_GUIDE.md` | Checklist déploiement MT4 |
| `docs/V10/V10_TROUBLESHOOTING.md` | Diagnostic erreurs |
| `core/v10/v10_bridge_v11.py` | Bridge corrigé (logs, schema, msgpack) |
| `core/v10/v10_fatman_v21.py` | Fatman v2.1 (Kalman, QForest, HMM+PELT) |
| `core/v10/v10_cortex_live.py` | Cortex Live (CoT, Multi-strat, Bayesian, Kelly) |
| `core/v10/v10_learning_loop_v21.py` | Learning Loop (Behavior Registry, Thompson, NSGA-III) |
| `scripts/v10_health_check.py` | Validation complète |
| `scripts/v10_monitor.py` | Temps réel (fixé f-string ligne 221) |

---

## 🛡️ RÈGLES D'OR (R10 INTACT)

```
DD > 10% → HALT AUTO < 100ms
Position > 2% capital → REJECT
Levier > 5x → REJECT
CEO Override manuel : CEO_CONFIRMED
AUCUNE AUTRE RESTRICTION — Plein Potentiel total
```

---

## ⚡ PROMPT POUR GPT (COPIER-COLLER)

> **VOIR FICHIER : `GPT_CONTINUATION_PROMPT_20261129.md`**

---

## 🔗 RÉFÉRENCES TECHNIQUES

### Architecture Flux Données
```
MT4 (8 charts GBPUSD) → SDI DLL → EA V10 → TCP JSON → Bridge:31685
    ↓
Bridge → Parse → Fatman v2.1 enrichit → INSERT (forming/closed/ticks)
    ↓
ZeroMQ PUB (5555) : forming.*, closed.*, ticks.*
    ↓
Cortex Live (ZMQ SUB) → Chain-of-Thought → Décision → Risk Shield → Ordre
    ↓
Learning Loop (trade clôturé) → Métriques → RL/Thompson/NSGA-III → Recalib
```

### Topics ZeroMQ
| Topic | Contenu | Fréquence |
|-------|---------|-----------|
| `forming.m1`..`forming.w1` | Barres en construction | Temps réel |
| `closed.m1`..`closed.w1` | Barres fermées | À la clôture |
| `ticks.m1` | Vélocité ticks M1 | Chaque tick |

---

## 📈 MÉTRIQUES CIBLES (KPIs)

| Période | Trades | Win Rate | Max DD | Sharpe |
|---------|--------|----------|--------|--------|
| J+1 à J+3 | 100+ | > 50% | < 3% | > 0.8 |
| J+7 | 500+ | > 52% | < 3% | > 1.0 |
| J+30 | 2000+ | > 54% | < 5% | > 1.5 |

---

## 🚨 ALERTES CRITIQUES À SURVEILLER

| Seuil | Action | Canal |
|-------|--------|-------|
| DD > 8% | 🟡 WARNING | Telegram CEO |
| DD > 10% | 🔴 HALT AUTO | AUTO + Telegram CEO |
| Bridge EAs < 8 > 60s | 🔴 CRITICAL | CEO + Hermes |
| Queue > 1000 | 🟡 Backpressure | Hermes |
| Error rate > 1% | 🟡 Bridge errors | Hermes |

**Kill Switch Manuel** : `python -c "from core.v10.v10_risk_shield import create_risk_shield; s=create_risk_shield(); s.manual_kill_switch('CEO_MANUAL')"`

---

## 💡 CONSEILS POUR GPT SESSION

1. **Lis `STATE.md` en premier** — tout l'état est là
2. **Doctrine R1-R10** — le système AGIT sans permission (R1), APPREND en continu (R4), S'AMÉLIORE en boucle (R8)
3. **CEO = stratégique seulement** — pas dans la boucle opérationnelle
4. **Tests verts avant tout commit** — `pytest tests/ -q`
5. **1 commit = 1 DECISIONS_LOG entry** (si décisions structurantes)
6. **Reproductibilité bit-pour-bit** (R9) — git SHA + param hash + data fingerprint

---

## 📞 CONTACTS ESCALADE

| Rôle | Contact |
|------|---------|
| CEO (Søn) | Stratégie, capital scaling, kill switch manuel |
| Hermes | Git operator, architecture, orchestration |
| ZCode (cette session) | Implémentation, debug, docs |

---

*Document généré automatiquement — 2026-11-29 10:20 UTC*  
*ZCode — PowerFlow V10 Plein Potentiel Activé*