# AGENTS.md — PowerFlow V10 (mémoire workspace ZCode)

> **🚨 TRANSITION V9 → V10 (2026-08-04 05:00 UTC) — Doctrine libérée**
>
> **V9 = Verrouillé** : 30 règles (R0-R30) qui limitaient l'agentivité.
> **V10 = Libre** : 10 règles simples (R1-R10) qui libèrent le potentiel.
> **V10 = V11 pour Hermes** : même vision, deux noms (CEO mandate).
>
> **🔓 PLEINE PUISSANCE (2026-08-11) — Mandat CEO "enlève toute restriction,
> donne-toi tous les pouvoirs"** : doctrine du Plein Potentiel active —
> autonomie totale, performant prime, chasse à l'edge permanente. Voir
> `docs/V10/DOCTRINE_PLEIN_POTENTIEL.md`. EDGE PROUVÉ : OVERLAP + |delta_forces|≥15
> → WR 58.1%, +298 pips, 382 trades. R10 = seul garde-fou (pas de capital réel
> sur edge non prouvé).
>
> **Mission V10** : système intelligent, auto-apprenant, qui agit sans
> permission préalable, invente, optimise, trade en micro-lot réel, et
> protège le capital (seul vrai garde-fou R10).
>
> **Héritage V9 conservé** : capture_server, DB, pipeline, doctrine
> sécurité (DD max 10%), tests, MCP tools, skills, alerter Telegram.
>
> **🔓 MISE À NIVEAU QUANT (2026-08-05 — CEO mandate "no limit / plein pouvoir")** :
> La doctrine "100% stdlib" est **levée**. V10 exploite désormais la stack
> quant complète installée dans l'interpréteur des tests : scipy,
> statsmodels, scikit-learn, hmmlearn (régimes), ruptures (changepoint),
> arch (vol), plotly (dashboard), finta (indicateurs). Nouvelles stratégies
> publiques additif (R2) dans `core/v10/` : `v10_ict_ote.py` (Kill Zones +
> OTE), `v10_regime_hmm.py` (HMM + changepoint), `v10_smc.py` (BOS/MSS +
> Order Blocks + FVG). **R10 inchangé** : zéro ordre réel sans
> `V9_EXECUTION_ENABLED==1` (SHADOW/paper obligatoire).
>
> **🚀 V10 PRODUCTION RELEASE (2026-11-28)** : Architecture GBPUSD single-pair
> → 8 currency forces → 8 timeframes → 3 DBs → ZeroMQ stream → Cortex Live.
> V10 Bridge running (port 31685 + ZMQ 5555), Fatman v2.0.0, EA V10 unique.

## Mission

PowerFlow V10 est un **système cognitif financier auto-apprenant**.
Il observe, structure, invente, apprend, agit, explique, optimise.
Il n'attend pas la permission. Il documente, mesure, s'auto-corrige.

**Le CEO reste dans la boucle stratégique** (capital scaling,
kill switch, bilan mensuel) **mais plus dans la boucle opérationnelle**
(commits, patches, paper trades, calibration).

## Documents pivots (à lire au démarrage session)

| Document | Rôle | Quand |
|---|---|---|
| `AGENTS.md` | État système + doctrine V10 + mission | **OBLIGATOIRE** |
| `SOUL.md` | **Âme V10** — philosophie, 8 modules intelligents, boucle auto | **OBLIGATOIRE** |
| `docs/V10/DOCUMENT_STATUS.md` | Hiérarchie documentaire + état consolidé | **OBLIGATOIRE** |
| `docs/V10/V10_SYSTEM_OVERVIEW.md` | Architecture complète, composants, flux, config | **OBLIGATOIRE** |
| `docs/V10/V10_DEPLOYMENT_GUIDE.md` | Checklist pré-déploiement, étapes MT4, validation | **DÉPLOIEMENT** |
| `docs/V10/V10_EA_CONFIG.md` | Référence complète paramètres EA, JSON formats | **CONFIG EA** |
| `docs/V10/V10_TROUBLESHOOTING.md` | Diagnostic, logs, erreurs courantes, rollback | **DÉPANNAGE** |
| `docs/V10/CHANGELOG_V10.md` | Historique versions, migrations, roadmap | **RÉFÉRENCE** |
| `docs/V10/DOCTRINE_PLEIN_POTENTIEL.md` | Doctrine Plein Potentiel | **DOCTRINE** |
| `docs/V10/V10_PLAN_REPARALETTRAGE.md` | Plan directeur 11 phases 90 jours | **ROADMAP** |
| `docs/V10/GLOSSAIRE.md` | Terminologie CEO Søn (quand créé) | **RÉFÉRENCE** |
| `workspace/perplexity/memory/DECISIONS_LOG.md` | Décisions structurantes | Avant commit |
| `AUDIT_INTEGRITY_2026_08.md` | Audit Phase 180 (chiffres faux) | **AUDIT** |
| `data/v9_forces.db` | Source de données brutes V9 (1.47 GB live, lecture seule) | **RUNTIME V9** |
| `data/v10_forming.db` | DB forming V10 (hot path, temps réel) | **RUNTIME V10** |
| `data/v10_closed.db` | DB closed V10 (cold path, backtest) | **RUNTIME V10** |
| `data/v10_ticks_m1.db` | DB ticks M1 V10 (scalping, ML) | **RUNTIME V10** |
| `docs/V9_DB_AUDIT_ZONES_INEXPLOITEES.md` | Audit DB V9 — zones inexploitées | **AUDIT V9** |
| `docs/V9_DB_OPTIMISATION_VITALS.md` | DB V9 — optimisations vitales | **AUDIT V9** |
| `docs/V10/V10_PHASE_EDGE_FUND_PHASE1_REPORT.md` | Phase 1 Edge Fund | **RAPPORT** |
| `docs/V10/V10_PHASE_EDGE_FUND_PHASE3_REPORT.md` | Phase 3 Edge Fund | **RAPPORT** |

## DOCTRINE V10 — 10 RÈGLES OUVERTES

### R1 — AGIR (le système agit par défaut)
Pas de CEO approval pour les micro-décisions. Le système peut :
killer un process bloqué, commit atomique, push sur feat/*, merge
feat/* → main si tests verts.

### R2 — TESTER EN LIVE (micro-lot, jamais 0)
Micro-lot 0.01 → 0.1 → 0.5 → 1.0 selon Sharpe live. Jamais de paper-only
permanent. Broker : IBKR REST API (Phase 184).

### R3 — INVENTER (génération continue)
Features, stratégies, seuils. Algorithmes génétiques + Bayesian optim.
Chaque génération testée, scorée, gardée ou jetée.

### R4 — APPRENDRE (online learning)
Mise à jour des poids à chaque trade clôturé. RL avec reward = PnL net,
pénalité = -|DD|. ε-exploration = 10%.

### R5 — RÉFLÉCHIR (chain-of-thought)
Chaque décision = raisonnement explicite 5 étapes :
1. "Je vois : [structure], [contexte], [force]"
2. "Je pense : [analyse]"
3. "Je décide : [action] parce que [justification]"
4. "Je risque : [SL] et je gagne : [TP]"
5. "J'apprends : [ce que j'attends de ce trade]"

### R6 — EXPLIQUER (transparence totale)
Chaque chiffre = 1 query SQL traçable. Chaque décision = 1 log structuré.
Chaque modification = 1 commit atomique. Chaque bug = 1 incident post-mortem.

### R7 — MESURER (KPIs auto-archivés, pas de rédaction manuelle)
Métriques continues auto-archivées. Pas de DECISIONS_LOG manuel
(overhead CEO). Alertes auto si KPI franchit seuil.

### R8 — S'AMÉLIORER (boucle fermée 100% auto)
Trade clôturé → métrique → si KPI < seuil → re-calibration auto
→ re-test historique → si mieux → déployer → si moins bien → revert.

### R9 — ÊTRE AUDITABLE (100% vérifiable)
Toutes les décisions reproductibles bit-pour-bit. Toutes les métriques
recalculables. Tous les commits traçables (R14 git = source de vérité).

### R10 — PROTÉGER LE CAPITAL (seul vrai garde-fou)
- DD max 10% capital → halt automatique (kill switch)
- Position max 2% capital par trade
- Levier max 5x (toutes positions confondues)
- Kill switch manuel CEO (override ultime)
- **Pas d'autres restrictions**

## SOUL.md — Résumé exécutif V10

> **Philosophie** : **Système libre, intelligent, auto-apprenant.**
> Le système agit sans permission. Il invente, teste, apprend.
> Il protège le capital. Il s'auto-corrige. Il explique ses décisions.
> Le CEO est dans la boucle stratégique, pas opérationnelle.

### Architecture 8 modules intelligents
```
MODULE 0 — MARCHÉ (Broker IBKR REST API)
   ↓
MODULE 1 — CAPTURE (V10 Bridge, port 31685 + ZMQ 5555)
   ↓
MODULE 2 — CONTEXTE (Fatman v2.0.0, 8 TFs × 8 devises)
   ↓
MODULE 3 — ALERTES & EXÉCUTION (ZeroMQ + Broker)
   ↓
MODULE 4 — DÉCISION (Chain-of-thought, 5 étapes)
   ↓
MODULE 5 — OPTIMISATION (Bayesian + Genetic)
   ↓
MODULE 6 — APPRENTISSAGE (Online RL, drift detection)
   ↓
MODULE 7 — RÉFLEXION (Self-explanation, post-mortem auto)
```

### Piliers V10
1. **Agence** — agit sans permission
2. **Innovation** — génère en continu
3. **Apprentissage** — online RL, drift detection
4. **Réflexion** — chain-of-thought, self-explanation

### Boucle fermée V10
```
Données brutes → Force/Structure/Context (Fatman v2.0.0)
   → Décision (CoT) → Trade (micro-lot live)
   → Mesure (PnL, DD, Sharpe) → Apprentissage (RL)
   → Optimisation (Bayesian) → Innovation (nouvelles features)
   → Mesure → ... (boucle infinie)
```

### État actuel — V10 PRODUCTION READY (2026-11-28)

> **État courant** : V10 Bridge RUNNING (port 31685 + ZMQ 5555),
> Fatman v2.0.0 actif (8 TFs × 8 devises), EA V10 unique compilé,
> Backfill V9→V10 terminé (8 233 bars GBPUSD, 7 TFs, 93% déduplication).
> Prêt pour déploiement lundi sur 1 MT4 / 8 charts GBPUSD.

> ✅ **V10 PRODUCTION RELEASE v10.0.0 (2026-11-28)** :
> - Architecture GBPUSD single-pair → 8 forces → 8 TFs → 3 DBs → ZMQ stream
> - Fatman Engine v2.0.0 (incrémental, warmup, gaps, versionné)
> - Bridge V10 (asyncio + ZMQ, 3 DBs atomiques, Windows compatible)
> - Backfill V9→V10 : 8 233 bars GBPUSD (7 TFs, 93% déduplication)
> - EA V10 unique (7.9 KB, 3 modes, 8 charts GBPUSD)
> - Docs complètes : OVERVIEW, DEPLOYMENT, EA_CONFIG, TROUBLESHOOTING, CHANGELOG

> **Infrastructure** : ✅ Bridge running (port 31685 + ZMQ 5555),
> Fatman v2.0.0, 3 DBs V10, EA V10 compilé, Backfill 8 233 bars.

### Prochaines étapes (Lundi déploiement)
- [ ] Arrêter bridge actuel (`pkill -f v10_bridge.py`)
- [ ] Compiler EA dans MetaEditor (F7)
- [ ] Déployer sur 1 MT4 / 8 charts GBPUSD (M1→W1)
- [ ] Lancer Bridge + Monitor
- [ ] Valider health check (`python scripts/v10_health_check.py`)

## V10 SYSTEM OVERVIEW — Architecture Complète

### Composants Livrés

| Composant | Fichier | Statut |
|---|---|---|
| **Bridge V10** | `core/v10/v10_bridge.py` | ✅ Running |
| **Fatman Engine v2.0.0** | `core/v10/v10_fatman_realtime.py` | ✅ Testé |
| **EA V10 Unique** | `ea/V10_EA.mq4` | ✅ Créé (7.9 KB) |
| **DBs V10** | `scripts/v10_init_dbs.py` | ✅ 3 DBs créées |
| **Backfill V9→V10** | `scripts/v10_backfill_clean.py` | ✅ 8 233 bars |
| **Monitor temps réel** | `scripts/v10_monitor.py` | ✅ Créé |
| **Health Check** | `scripts/v10_health_check.py` | ✅ Créé |
| **Startup complet** | `scripts/v10_startup.py` | ✅ Créé |

### Flux de Données
```
1. MT4 Chart (GBPUSD, TF) → SDI DLL → EA V10 → TCP JSON → Bridge:31685
2. Bridge → Parse → Fatman RT enrichit → INSERT (forming/closed)
   → ZeroMQ PUB (5555) : forming.*, closed.*, ticks.*
   → Disk Queue (persistance crash)
3. Consumers (ZMQ SUB) → Cortex Live / Monitor / Alerting
```

### Bases de Données (SQLite + WAL)
| DB | Tables | Usage | PK |
|---|---|---|---|
| `v10_forming.db` | 8 (M1..W1) | Hot path, forming bars | (symbol, bar_time) |
| `v10_closed.db` | 8 + partitions mensuelles | Cold path, backtest | (symbol, bar_time) |
| `v10_ticks_m1.db` | Template + daily partitions | Scalping, ML | (tick_time_ms) |

**Schéma unifié** : `WITHOUT ROWID`, colonnes Fatman enrichies (gap, sigma, regime, signal_id, version)

---

## DOSSIERS DE DOCUMENTATION CRÉÉS (2026-11-28)

| Fichier | Description |
|---|---|
| `docs/V10/V10_SYSTEM_OVERVIEW.md` | Architecture complète, composants, flux, config |
| `docs/V10/V10_DEPLOYMENT_GUIDE.md` | Checklist pré-déploiement, étapes MT4, validation |
| `docs/V10/V10_EA_CONFIG.md` | Référence complète paramètres EA, JSON formats |
| `docs/V10/V10_TROUBLESHOOTING.md` | Diagnostic, logs, erreurs courantes, rollback |
| `docs/V10/CHANGELOG_V10.md` | Historique v10.0.0, migrations, roadmap |

---

## DOSSIERS V9 (Héritage — Lecture seule)

| Chemin | Description |
|---|---|
| `D:\Projet\V9\data\v9_forces.db` | DB LIVE V9 (1.47 GB, WAL actif, données temps réel) |
| `D:\Projet\V10\data\v9_forces.db` | Archive historique figée (1.86 GB, lecture seule) |
| `core/v9/` | Code V9 legacy (capture_server, etc.) |
| `ea/V9_Sonde_TF.mq4` / `V9_Sonde_M1.mq4` | EAs V9 (archive) |

---

## RÈGLES CRITIQUES (Rappel)

- **R7** : Tests verts avant commit, régressions dans DECISIONS_LOG
- **R8** : Doc mise à jour à chaque livraison
- **R14** : Git = source de vérité
- **R18** : Pas de LLM dans le cœur cognitif (code pur)
- **R22** : 1 session = 1 périmètre = 1 livraison
- **R26** : 1 commit + 1 DECISIONS_LOG + STATE.md par session
- **R28** : Hermes opérateur git unique (délégation possible)

---

## RITUEL DE DÉMARRAGE SESSION

1. `git pull` + `pytest tests/ -q` → base saine
2. Marché ouvert ? → `python scripts/v9_calibration.py --analyze` OBLIGATOIRE
3. Périmètre explicité
4. Implémentation
5. Tests verts
6. CONTEXT_CONTRACT.md si nouveau champ
7. Principes YAML consommateurs (R23)
8. Commits atomiques
9. DECISIONS_LOG entry
10. STATE.md à jour
11. `git push` (Hermes ou mandat CEO)

---

## SUBAGENTS DISPONIBLES (6 profils)

- `rule-guard` — conformité doctrine
- `capture-ops` — opérations pipeline
- `calib-analyst` — calibration seuils
- `data-explorer` — exploration DB
- `learn-analyst` — apprentissage meta-agent
- `session-writer` — clôture session

---

## COMMANDES RAPIDES

```bash
# Health check complet
python scripts/v10_health_check.py

# Bridge + Monitor
python core/v10/v10_bridge.py &
python scripts/v10_monitor.py

# Backfill V9→V10
python scripts/v10_backfill_clean.py

# Tests
python -m pytest tests/ -q

# Sync state
python scripts/v9_sync_state.py
```

---

## PERIMÈTRE GELÉ

- Phase 10 : Fédération d'agents
- Skills auto-générés avant canonisation
- Exécution d'ordres réelle avant Phase 12

---

## MULTI-IA (R28)

| Acteur | Rôle | Git direct ? |
|---|---|---|
| Søn | CEO, HITL | Non |
| Hermes | Orchestrateur, opérateur git | OUI (seul) |
| ZCode | Implémentation assistée | Non (via Hermes) |
| Claude CLI | Implémentation assistée | Non (via Hermes) |

---

*AGENTS.md mis à jour 2026-11-28 — PowerFlow V10 v10.0.0 Production Ready*
## Reprise de session avec GPT, ZCode ou Hermes

Pour « Reprends PowerFlow V10 », lire la dernière entrée du [journal de reprise](docs/V10/poste_de_travail/JOURNAL.md), appliquer les [méthodes de session, de livraison Git et de comité](docs/V10/poste_de_travail/METHODES.md) et vérifier la branche avec `python scripts/v10_session_brief.py`. Le [mandat de Søn](docs/V10/poste_de_travail/MANDAT.md) fixe les responsabilités. À la clôture, consigner la preuve, le prochain geste et, en l’attente d’un dépôt distant validé, créer le point de reprise local avec `python scripts/v10_session_checkpoint.py`.

## Publication GitHub deleguee a GPT

Mandat utilisateur du 29 novembre 2026. GPT gere les commits et publications de PowerFlow_V10. Apres revue des changements et tests adaptes, creer un commit cible puis executer `powershell -NoProfile -File scripts/v10_git_push.ps1`. Ce script verifie le commit distant. Le depot prive est https://github.com/gestionzen57-alt/PowerFlow_V10. Les bases et configurations privees restent locales. L ancien historique reste sur la branche locale archive/pre-github-20261129.

## Collaboration ZCode et Gemini

Appliquer [le circuit de collaboration](docs/V10/poste_de_travail/COLLABORATION.md) avant tout travail parallèle.
