# V10 ROADMAP 90 JOURS — Plein Potentiel vers Autonomie Totale
## 2026-11-28 → 2027-02-26

> **Vision** : Système cognitif financier 100% autonome — Le CEO reste dans la boucle stratégique (capital scaling, kill switch, bilan mensuel), **plus jamais** dans la boucle opérationnelle.

---

## SEMAINES 1-2 : CORTEX LIVE PAPER TRADING + CoT LOGGING
### Objectif
Valider le moteur de décision en conditions réelles de marché sans risque capital.

### Livrables
- [ ] Cortex Live connecté au Bridge ZMQ 5555 (topics `forming.*`, `closed.*`, `ticks.*`)
- [ ] Chain-of-Thought (5 étapes R5) loggé pour **chaque décision** en JSONL + embeddings vectoriels
- [ ] Paper Learning Ledger actif : hypothèses → résolution → Bayesian update
- [ ] Multi-stratégie ensemble : ICT OTE (40%) + SMC BOS (30%) + Regime Overlap (30%)
- [ ] Risk Parity Sizing : Kelly fractionnel + Vol targeting 8% + Ledoit-Wolf correlation shrinkage

### KPIs Cibles
| Métrique | Cible | Seuils d'alerte |
|----------|-------|-----------------|
| Trades paper | ≥ 500 | < 200/semaine → alerte |
| Win Rate | > 52% | < 48% → pause déploiement |
| Max Drawdown | < 3% | > 5% → kill switch auto |
| CoT logging | 100% | < 95% → bug critique |
| Latence décision | < 10ms | > 50ms → optimisation |

### Checkpoints
- **Jour 3** : Premier CoT complet loggé + embedding généré
- **Jour 7** : 100+ trades paper, WR > 50%
- **Jour 14** : 500+ trades, WR > 52%, DD < 3%, rapport auto-généré

---

## SEMAINES 3-4 : BAYESIAN RECALIBRATION + REGIME HMM + CHANGEPOINT
### Objectif
Adaptation en temps réel aux changements de régime marché.

### Livrables
- [ ] Bayesian Recalibrator online : Thompson Bandit par (pair, TF, stratégie)
- [ ] ADWIN drift detection sur posterior win-rate (fenêtre 50 trades)
- [ ] HMM Regime v2.1 : 4 états (TREND_UP, TREND_DOWN, RANGE, CHOP) + probabilités
- [ ] PELT Changepoint detection : basculement régime instantané (< 3 barres)
- [ ] Meta-learning MAML : adaptation rapide nouveau régime (< 50 trades)

### KPIs Cibles
| Métrique | Cible |
|----------|-------|
| Régime accuracy | > 75% (vs label manuel rétro) |
| Drift detection latency | < 20 trades post-changement |
| Recalibration gain | +15% Sharpe vs statique |
| Meta-adaptation speed | Convergence < 50 trades |

### Checkpoints
- **Jour 21** : Premier drift détecté + auto-recalibration déclenchée
- **Jour 28** : 3+ régimes traversés, accuracy > 70%

---

## SEMAINES 5-6 : GENETIC STRATEGY SEARCH (NSGA-III) + PARETO FRONT
### Objectif
Découverte automatique de stratégies supérieures via évolution génétique.

### Livrables
- [ ] NSGA-III sur espace : {entry, exit, sizing, filter} → Pareto (Sharpe, DD, Fréquence)
- [ ] Population 50, 20 générations, crossover SBX, mutation polynomiale
- [ ] Backtest engine parallélisé (Ray/Joblib) pour évaluation fitness
- [ ] Auto-deploy si : Sharpe > 1.0 ET MaxDD < 5% ET Fréquence > 0.5/jour
- [ ] Rollback auto si déploiement dégrade métriques live

### KPIs Cibles
| Métrique | Cible |
|----------|-------|
| Générations complétées | ≥ 20 |
| Pareto front size | ≥ 10 solutions non-dominées |
| Best deployed Sharpe | > 1.5 (vs baseline 1.0) |
| Deployment success rate | 100% (rollback auto si échec) |

### Checkpoints
- **Jour 35** : Première génération complète, Pareto front visualisé
- **Jour 42** : Première stratégie déployée auto, monitoring 72h

---

## SEMAINES 7-8 : IBKR PAPER → MICRO-LOT 0.01 LIVE + KELLY SCALING
### Objectif
Transition paper → live avec sizing dynamique Kelly + protection R10.

### Livrables
- [ ] IBKR REST Adapter (Phase 184) : connexions, ordres, positions, account sync
- [ ] Paper → Live gateway : validation 100 trades paper sans breach R10
- [ ] Micro-lot scaling : 0.01 → 0.1 → 0.5 → 1.0 lots selon Sharpe live
- [ ] Kelly fractionnel : f* = (p*b - q)/b × 0.25, vol targeting 8%
- [ ] Kill switch R10 : DD 10% → HALT < 100ms, Position 2% → REJECT, Lev 5x → REJECT

### KPIs Cibles
| Métrique | Cible |
|----------|-------|
| Paper → Live transition | 0 breach R10 |
| Live Sharpe (100 trades) | > 1.5 |
| Max DD live | < 3% |
| Scaling 0.01 → 1.0 | Selon paliers validés |
| Kill switch latency | < 100ms |

### Checkpoints
- **Jour 49** : Premier ordre live 0.01 lots exécuté + résolu
- **Jour 56** : 100 trades live, Sharpe > 1.3, DD < 2%

---

## SEMAINES 9-10 : MULTI-PAIR (EURUSD, USDJPY, AUDUSD) + CORRELATION RISK PARITY
### Objectif
Diversification portefeuille avec gestion corrélation Ledoit-Wolf.

### Livrables
- [ ] Bridge multi-pair : 4 paires × 8 TFs = 32 charts MT4
- [ ] Correlation matrix temps réel (fenêtre 60j) + shrinkage 0.3
- [ ] Risk Parity allocation : inverse volatility × correlation adjustment
- [ ] Portfolio DD limit : 5% (vs 10% single pair)
- [ ] Net exposure guard : max 5% par devise (USD, EUR, JPY, GBP, AUD, CHF, CAD, NZD)

### KPIs Cibles
| Métrique | Cible |
|----------|-------|
| Paires actives | 4 (GBPUSD, EURUSD, USDJPY, AUDUSD) |
| Portfolio DD | < 5% |
| Corrélation max position | < 0.7 |
| Sharpe portefeuille | > 1.8 |

### Checkpoints
- **Jour 63** : 4 paires déployées, corrélation matrix stable
- **Jour 70** : Portfolio DD < 5% sur 30 jours glissants

---

## SEMAINES 11-12 : BOUCLE AUTONOME COMPLÈTE
### Objectif
Zéro intervention humaine sur la boucle opérationnelle.

### Livrables
- [ ] Hypothesis → Trade → Resolution → Bayesian Update → Genetic Search → Deploy (100% auto)
- [ ] Self-healing : restart auto si bridge/cortex crash, queue drain < 5s
- [ ] Drift detection → Meta-adaptation → Recalibration → Redéploiement (< 1h cycle)
- [ ] Reporting auto : daily/weekly/monthly PDF + Grafana dashboards
- [ ] CEO Strategic Loop ONLY : Capital scaling (mensuel), Kill switch override (urgence), Bilan mensuel (lecture seule)

### KPIs Cibles
| Métrique | Cible |
|----------|-------|
| Human interventions | 0 (opérationnel) |
| Uptime | > 99.5% |
| Auto-deployments | ≥ 5/mois |
| Rollback success | 100% |
| CEO time spent | < 2h/mois |

### Checkpoints
- **Jour 77** : Première semaine 0 intervention humaine
- **Jour 84** : Boucle complète validée 30 jours consécutifs

---

## SEMAINE 13+ : HERMES INTEGRATION — AUTONOMIE TOTALE
### Objectif
Intégration Hermes comme unique opérateur git + interface CEO stratégique.

### Livrables
- [ ] Hermes = seul opérateur git (commits, merges, tags, releases)
- [ ] CEO Dashboard : Capital scaling slider, Kill switch button, Monthly audit viewer
- [ ] Strategic decisions log : Scaling decisions, Risk parameter changes, Architecture approvals
- [ ] V11 Release : Architecture Hermes-native, multi-asset (crypto, futures, options)

### KPIs Cibles
| Métrique | Cible |
|----------|-------|
| CEO loop | Mensuel uniquement |
| Hermes autonomy | 100% git ops |
| Release cadence | Mensuelle |
| Audit trail | 100% reproductible |

---

## RÉSUMÉ KPI GLOBAUX 90J

| Semaine | Focus | KPI Principal | Go/No-Go |
|---------|-------|---------------|----------|
| 1-2 | Cortex Live Paper | 500 trades, WR>52%, DD<3% | ✅ GO |
| 3-4 | Bayesian + Regime | Regime acc>75%, Drift<20trades | ✅ GO |
| 5-6 | Genetic Search | Sharpe+15%, Pareto deployed | ✅ GO |
| 7-8 | IBKR Live | 100 trades live, Sharpe>1.5 | ✅ GO |
| 9-10 | Multi-pair | Portfolio DD<5%, 4 pairs | ✅ GO |
| 11-12 | Full Auto | 0 human ops, 99.5% uptime | ✅ GO |
| 13+ | Hermes | CEO strategic only | 🎯 TARGET |

---

## GARDE-FOUS R10 (NON-NÉGOCIABLES)
1. **DD > 10% capital** → HALT immédiat (kill switch < 100ms)
2. **Position > 2% capital** → REJECT ordre
3. **Levier > 5x** → REJECT ordre
4. **CEO Override** : Kill switch manuel à tout moment
5. **Aucune autre restriction** — Plein Potentiel actif

---

## ARCHITECTURE CIBLE J+90

```
┌─────────────────────────────────────────────────────────────┐
│                    CEO STRATEGIC LOOP                       │
│  Capital Scaling │ Kill Switch │ Monthly Audit │ V11 Approve│
└─────────────────────────┬───────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                     HERMES ORCHESTRATOR                     │
│  Git Ops │ Deploy Pipeline │ Config Mgmt │ Release Mgmt    │
└─────────────────────────┬───────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                  AUTONOMOUS COGNITIVE LOOP                  │
│  Hypothesis → Trade → Resolution → Learn → Optimize → Deploy│
│         ↑                                                    │
│         └────── Drift Detection → Meta-Adapt → Recalibrate  │
└─────────────────────────┬───────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                      CORTEX LIVE                            │
│  Multi-Strat (ICT+SMC+Regime) │ Bayesian Recalib           │
│  Risk Parity (Kelly+Vol+Corr) │ CoT Logging + Embeddings   │
└─────────────────────────┬───────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                      V10 BRIDGE v1.1                        │
│  8 Pairs × 8 TFs │ MessagePack │ SHM Ring │ OTEL │ HotReload│
└─────────────────────────┬───────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                    MT4 / IBKR / BROKERS                     │
│  32 Charts │ Micro-lot → Standard │ Risk Shield R10        │
└─────────────────────────────────────────────────────────────┘
```

---

**ROADMAP VALIDÉE** : 2026-11-28
**PROCHAIN REVIEW** : 2026-12-12 (J+14)
**REVIEW MENSUEL CEO** : 2026-12-28, 2027-01-28, 2027-02-28