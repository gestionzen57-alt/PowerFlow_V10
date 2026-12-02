## 2026-12-02 — Release Lot 2A · Telegram 4 Modèles & Courbes Forces Pures

Brief Flash et Radar diffusent quatre modèles Telegram : Point de situation, Alerte structurelle, Flash microscope et Veto. Les trajectoires présentent trois clôtures en IDENTITÉ TF, avec marqueurs individuels 🔸/⚡. Filtre des news passées et correctif ❌ SI quand M30 est neutre sous un mur. Suite ciblée : **460/460 tests verts**. Les quatre SHA-256 R9/R10 sont inchangés et les PID live 27180, 13344 et 29728 sont restés intouchés.

# STATE.md — PowerFlow V10 État Système (2026-11-30)

## 2026-12-02 — Release Radar Forces Pures

Le Radar lit les forces SDI propres à chaque TF de W1/D1 à M1, sans agrégation inter-TF. W1 en chauffe (<600) reste une observation signalée. `VOLUME_VWAP` et `ESCALIER_M5` sont des contextes passifs ; le volume, les VWAP et `VIDE_DE_CARNET` ne pilotent plus l'armement. La cascade M30 distingue `AMORCE`, `RELAIS` et `SATURATION`, et `bloc_eu` H1 suit la codirection EUR/GBP face à USD. Le Brief Flash corrige `❌ SI` et garde `VWAP_LDN`/`VWAP_NY` numériques sur la dernière séance disponible.

Validation ciblée Brief, Radar, Cockpit, Cortex, Œil DB, Health Check, Bridge préouverture et Risk Shield : **447 tests réussis, zéro échec**, avec bases de test isolées. Le test d'intégration Cortex Digest fournit désormais `warmup_ok=1` à sa clôture H1. Bridge PID 27180 et Cortex PID 13344 sont restés actifs, sans redémarrage. Les quatre fichiers R9/R10 du dépôt principal conservent leurs SHA-256 de référence : MQ4 `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c`, EX4 `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f`, Bridge `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`, Risk Shield `c669ced53c532e17d040f4f57346b3b9e0dbefa44c34185a412196790e941848`.

## 2026-12-02 — Contre-audit Radar Lot 1

Deux corrections d'armement : INCURVATION M15 prend le sens de la devise qui s'incurve ; BASCULE_DUO M5 désarme l'ancien sens avant de réarmer le nouveau. Replay froid du 02/12 : 16 balises, contre 16 dans l'audit ; à 12:30 UTC, M15 passe de +1 à -1, et à 12:35 UTC, M5 passe d'une fenêtre nulle à -1 jusqu'à 13:10 UTC. Les conséquences d'état concernent six balises ultérieures. Validation ciblée : 399 tests réussis, zéro échec. Seuils de fraîcheur par TF intégrés ; routeur Telegram revenu à e89742d. R9/R10 et processus live inchangés.

## 2026-12-02 — Release Zone 1 · Balises Radar

`core/v10/v10_radar_balises.py` observe les clôtures GBPUSD avec `observe_only=True`. Le Brief Flash active la veille Radar avec `--watch --enable-balises`. Le mode `--replay YYYY-MM-DD` lit la copie froide SQLite en lecture seule et exporte un JSONL sans Telegram.

Le plafond est de 16 balises par jour UTC, dont au plus 4 pour H1/M30 et 6 pour M1. La moitié du budget est réservée aux M15/M5. Un nouvel armement ouvre une phase de confirmation M1 à partir de la minute suivante. La vélocité M1 seule exige 9 points par minute, avec confirmation par écart GBP/USD ou LDR.

Recette du 2 décembre. **122 tests réussis**, **7 repères sur 7** dans le replay froid, 16 balises et zéro en Asie.

## 2026-12-02 — Release Brief Flash V10 · volume et veille

`scripts/v10_brief_flash.py` affiche un support sous le prix en biais haussier et une résistance au-dessus en biais baissier sur la ligne `✘ SI`. La fiche et l’aperçu Telegram ajoutent le VWAP jour M5 ±1σ, le POC M1 et le VolZ M5 sur les clôtures du jour UTC hors rollover, lues sur une copie SQLite native en lecture seule.

En observation seule, `--watch` actualise la fiche après les clôtures M15, avec copie Drive si configurée. En semaine, les notifications suivent les créneaux Paris et utilisent uniquement `sendMessage`. Aucun appel à `getUpdates`. Audit Tour de Contrôle validé, **77/77 tests réussis** et dry-run sur copie froide validé.

## 2026-12-02 — Brief Flash V10 · Telegram mobile

Telegram affiche 8 lignes en observation seule. L’heure de Paris apparaît en premier, suivie du feu et de son motif, des forces par étage, des niveaux en pips, des deux scénarios conditionnels et du prochain veto. Le panier reste limité à M15 et au-dessus. Le duo M5/M1 sert à lire le prix et l’effort à court terme.

Recette du 2 décembre à 13 h 09 Paris. 58 tests passés. La fiche de 34 lignes est identique octet pour octet sur la même copie SQLite. Les SHA-256 R9 et Risk Shield R10 concordent avant et après.

## 2026-12-02 — Brief Flash V10 · audit Tour de contrôle

Le Brief Flash GBPUSD crée à chaque lancement une copie SQLite temporaire de `data/v10_closed.db` en lecture seule. La fiche signale un retard M1 supérieur à 5 minutes hors week-end et rollover UTC. Le badge HTF mesure les quatre niveaux W1/D1 clôturés. Le plus haut et le plus bas du jour restent affichés sur leur ligne.

Le microscope M5 affiche le SIR relatif à sa médiane causale sur 20 barres. La cascade distingue un M30 opposé au H4 hors extrême. Telegram, sur demande, affiche les cinq écarts G-U et le statut du panier.

Recette du 2 décembre à 11 h 54 UTC. 34 tests passés. La copie fraîche a donné 0,45 minute de retard M1, une fiche de 34 lignes et un aperçu Telegram de 9 lignes. Les trois SHA-256 R9 et celui du Risk Shield R10 ont été vérifiés.

## 2026-12-02 — Release Lot 1 « Vérité & Santé »

Validation ciblée : **284 passed**. Le lot rejette les clôtures futures de plus de 120 s, applique le TTL des vetos et trie de façon déterministe les clôtures simultanées de H4 vers M1. Le cockpit HTML rend visibles les collisions UTC et le mode de quantile `hourly_utc` ou `global_fallback`. `v10_health_check.py` ouvre SQLite en `mode=ro` et le ledger news est protégé.

Diagnostic empirique sur `v10_forming.db` : le volume bouge en intra-bougie, tandis que les huit forces SDI restent figées jusqu'à la clôture. La lecture SDI se fait donc strictement sur `Closed`.

R9 inchangé (SHA-256) : `ea/V10_EA.mq4` `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c` ; `ea/V10_EA.ex4` `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f` ; `core/v10/v10_bridge_v11.py` `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`.

---

> **État consolidé 2026-11-30 16:49 UTC / 17:49 Paris — Projecteur 3 Optiques et coffre-fort documentaire**
> **Doctrine** : R1-R10 Plein Potentiel — Zéro restriction sauf R10

---

## 2026-12-01 — Mon Œil à Travers la DB · recette du lot Zone 1

La lentille lit une copie SQLite en lecture seule et l'observateur isole chaque unité de temps. La recette couvre les 18 constats du Compte B, dont le Fibo HTF indépendant de la distance structurelle, les fenêtres DST, le préchauffage et le veilleur JSONL. L'export est autonome. Telegram reste sur option et utilise une file bornée. Aucun processus live n'a été redémarré.

- Copie certifiée `D:/Backup_V10/export_froid/v10_closed_froid_2026-12-01.db`. Export `D:/Backup_V10/export_froid/oeil_db_2026-12-01.html` généré en 0,391 s. Aucun lien réseau. Filtres, triple horloge et carnet vérifiés dans Edge.
- 27 pins affichés sur cette copie, contre 63 mesurés avant correction et 64 annoncés par l'audit. Répartition S1 H4 ×1, S2 H1 ×4, S3 M30 ×1, S4 M15 ×8, S5 M5 ×3, S6 M1 ×7, S7 M5 ×1, S8 M15 ×1 et S8 M5 ×1.
- Pytest en worktree sur Windows et Python 3.14. 1 539 passés, dont 36 sur le lot, 162 ignorés et un échec préexistant `KeyError: 'gbp'` dans `test_cortex_observe_only_preserves_tf_identity`. L'échec est reproduit sur la référence `3655303`.
- Les trois SHA-256 R9 de `D:/Projet/V10` concordent avec la section HASHES. Risk Shield R10 inchangé. Le lanceur est `scripts/v10_ouvrir_oeil_db.bat`.

---

## 🎯 STATUT GLOBAL : ✅ PRÊT POUR DÉPLOIEMENT

| Composant | Version | Status | Détails |
|-----------|---------|--------|---------|
| **Bridge V10** | v10.0.0 | ✅ RUNNING | Port 31685 + ZMQ 5555, 8 EAs max |
| **Fatman Engine** | v2.0.0 | ✅ TESTÉ | 8 TFs × 8 devises, warmup 600 barres |
| **Fatman v2.1** | v2.1.0 | ✅ CRÉÉ | `core/v10/v10_fatman_v21.py` (Kalman, QForest, HMM+PELT, XGBoost) |
| **Bridge v1.1** | v1.1.0 | ✅ VERROUILLÉ | `core/v10/v10_bridge_v11.py` ; fermeture TCP avant traitement, `CLOSE_WAIT=0` sur :31685 |
| **Cortex Live** | v1.0.0 | ✅ CRÉÉ | `core/v10/v10_cortex_live.py` (CoT, Multi-strat, Bayesian, Kelly) |
| **Learning Loop** | v2.1.0 | ✅ CRÉÉ | `core/v10/v10_learning_loop_v21.py` (Behavior Registry, Thompson, NSGA-III) |
| **EA V10** | v10.0.0 | ✅ VERROUILLÉ | `ea/V10_EA.ex4` 47 628 octets, compilé après la source ; `MODE_CLOSED` envoyé une fois par barre clôturée, UTC normalisé une seule fois |
| **DBs V10** | schema v1.0 | ✅ CRÉÉES | 3 DBs SQLite/WAL + partitions |
| **Backfill V9→V10** | - | ✅ 8,233 bars | 93% dedup, bit-perfect, gaps annotés |
| **Tests** | - | ✅ 1403/1403 | 0 failed, 3 skipped |

---

## 📊 BASES DE DONNÉES

| DB | Taille | Tables | Données Clés |
|----|--------|--------|--------------|
| `v10_forming.db` | 160 KB | 9 (forming_m1..w1 + meta) | Hot path, forming bars |
| `v10_closed.db` | 3.8 MB | 10 (closed_m1..w1 + meta + partitions) | 8,233 bars GBPUSD (M1:4405, M5:1373, M15:682, M30:564, H1:484, H4:420, D1:305) |
| `v10_ticks_m1.db` | 28 KB | 3 (template + daily_partitions + meta) | Scalping, TTL 7j |
| `v9_forces.db` | 1.86 GB | 18 | Archive V9 read-only, 153k snapshots GBPUSD |

---

## ⚙️ CONFIGURATION EA DÉPLOIEMENT — ARCHITECTURE CIBLE 3 TERMINAUX MT4

### Terminal #1 — MODE_CLOSED (8 TFs) — Source de Vérité
| Chart | Timeframe | Mode | DB Cible | Topics ZMQ |
|-------|-----------|------|----------|------------|
| #1 | M1 | **MODE_CLOSED** | `v10_closed.db` | `closed.m1` |
| #2 | M5 | **MODE_CLOSED** | `v10_closed.db` | `closed.m5` |
| #3 | M15 | **MODE_CLOSED** | `v10_closed.db` | `closed.m15` |
| #4 | M30 | **MODE_CLOSED** | `v10_closed.db` | `closed.m30` |
| #5 | H1 | **MODE_CLOSED** | `v10_closed.db` | `closed.h1` |
| #6 | H4 | **MODE_CLOSED** | `v10_closed.db` | `closed.h4` |
| #7 | D1 | **MODE_CLOSED** | `v10_closed.db` | `closed.d1` |
| #8 | W1 | **MODE_CLOSED** | `v10_closed.db` | `closed.w1` |

### Terminal #2 — MODE_FORMING + EveryTick (8 TFs) — Visuel Temps Réel
| Chart | Timeframe | Mode | DB Cible | Topics ZMQ |
|-------|-----------|------|----------|------------|
| #1 | M1 | **MODE_FORMING** | `v10_forming.db` | `forming.m1` |
| #2 | M5 | **MODE_FORMING** | `v10_forming.db` | `forming.m5` |
| #3 | M15 | **MODE_FORMING** | `v10_forming.db` | `forming.m15` |
| #4 | M30 | **MODE_FORMING** | `v10_forming.db` | `forming.m30` |
| #5 | H1 | **MODE_FORMING** | `v10_forming.db` | `forming.h1` |
| #6 | H4 | **MODE_FORMING** | `v10_forming.db` | `forming.h4` |
| #7 | D1 | **MODE_FORMING** | `v10_forming.db` | `forming.d1` |
| #8 | W1 | **MODE_FORMING** | `v10_forming.db` | `forming.w1` |

### Terminal #3 — MODE_TICK M1 Uniquement — Protège IDENTITÉ TF
| Chart | Timeframe | Mode | DB Cible | Topics ZMQ |
|-------|-----------|------|----------|------------|
| #1 | M1 | **MODE_TICK** | `v10_ticks_m1.db` | `ticks.m1` |

> **Invariant IDENTITÉ TF** : Chaque terminal écrit dans sa DB dédiée. Terminal #3 isole le flux tick M1 (template `ticks_m1_template` + partitions quotidiennes) pour éviter toute contamination des TF supérieurs. `max_concurrent_eas = 8` par terminal (24 EAs total si 3 terminaux).

### Paramètres Communs EA
```mq4
BridgePort         = 31685
BridgeHost         = "127.0.0.1"
IndName            = "SDI TCSWL 600+"
RefSymbol          = ""
BufIdx_AUD=0, GBP=1, JPY=2, USD=3, CAD=4, EUR=5, CHF=6, NZD=7
IncludeOHLC        = true
IncludeSpread      = true
IncludeBidAsk      = true
IncludeTickVolume  = true
EnableAntiDuplicate= true
DebugPrint         = false
NormalizeTimeToUTC = true
FallbackBrokerUTCOffsetHours = 2
VelocityWindowMs   = 5000
MinForceDelta      = 0.05
ReplayOnInit       = false
ReplayBars         = 600
```

---

## 🛡️ RISK SHIELD R10 (SEUL GARDE-FOU)

```json
{
  "max_drawdown_pct": 10.0,
  "max_position_pct": 2.0,
  "max_leverage": 5.0,
  "max_daily_loss_pct": 5.0,
  "max_concurrent_positions": 10,
  "initial_capital": 10000.0,
  "kill_switch": {
    "auto": true,
    "manual_override": "CEO_CONFIRMED",
    "latency_ms": "< 100"
  }
}
```
**État fichier** : `data/risk_shield_state.json` — DD=0%, Kill Switch=INACTIF

---

## 📈 MONITORING & OBSERVABILITÉ

| Outil | Commande/URL | Métriques |
|-------|--------------|-----------|
| **Health Check** | `python scripts/v10_health_check.py` | Bridge, ZMQ, DBs, EA, Risk |
| **Monitor Temps Réel** | `python scripts/v10_monitor.py` | Forces, régimes, signaux live |
| **Bridge Stats** | Terminal bridge (toutes les 30s) | EAs, msgs, forming, closed, ticks, queue, errors |
| **Grafana Bridge** | `http://localhost:3000/d/v10-bridge` | Throughput, latency, queue |
| **Grafana Cortex** | `http://localhost:3000/d/v10-cortex` | Décisions, WR, DD, Sharpe, CoT |
| **Prometheus** | `http://localhost:9090` | Métriques OTEL Bridge v1.1 |
| **Telegram** | `config/telegram.json` | Alertes DD, Bridge down, Queue |

---

## 📋 CHECKLIST LUNDI 08:00 UTC (DÉPLOIEMENT)

### Pré-requis (Déjà Fait)
- [x] Bridge V10 RUNNING (port 31685 + ZMQ 5555)
- [x] EA V10 compilé 0E/0W (`ea/V10_EA.ex4` SHA256 pinné)
- [x] 3 DBs V10 créées + backfill 8,233 bars
- [x] Risk Shield R10 actif (DD 0%, Kill Switch OFF)
- [x] Tests 1403/1403 PASS
- [x] Docs + Certificats à jour

### Actions Lundi (Ordre Strict)
1. [ ] **Arrêter bridge actuel** : `pkill -f v10_bridge_v11.py`
2. [ ] **Vérifier EA sur chaque chart MT4** :
   - Chart #1 : M1 + MODE_TICK
   - Chart #2 : M1 + MODE_FORMING
   - Chart #3 : M1 + MODE_CLOSED
   - Chart #4 : M5 + MODE_CLOSED
   - Chart #5 : M15 + MODE_CLOSED
   - Chart #6 : M30 + MODE_CLOSED
   - Chart #7 : H1 + MODE_CLOSED
   - Chart #8 : H4 + MODE_CLOSED
3. [ ] **Recompiler EA sur chaque chart** (F7 dans MetaEditor)
4. [ ] **Lancer Bridge** : `python core/v10/v10_bridge_v11.py &`
5. [ ] **Lancer Monitor** : `python scripts/v10_monitor.py`
6. [ ] **Lancer Cortex Live** : `python core/v10/v10_cortex_live.py &`
7. [ ] **Health Check T+5min** : `python scripts/v10_health_check.py`
8. [ ] **Valider** : EAs=8, Errors=0, Queue=0, Ticks>0, Forming>0, Closed>0

---

## 🚨 ALERTES CRITIQUES (R10)

| Seuil | Action | Responsable |
|-------|--------|-------------|
| DD > 8% | 🟡 WARNING Telegram | CEO |
| DD > 10% | 🔴 HALT AUTO + Telegram | AUTO + CEO |
| Bridge EAs < 8 > 60s | 🔴 CRITICAL | CEO + Hermes |
| Queue > 1000 | 🟡 Backpressure | Hermes |
| Error rate > 1% | 🟡 Bridge errors | Hermes |

**Kill Switch Manuel** : `python -c "from core.v10.v10_risk_shield import create_risk_shield; s=create_risk_shield(); s.manual_kill_switch('CEO_MANUAL')"`

---

## 📁 FICHIERS CLÉS CRÉÉS/MAJ (Cette Session)

| Fichier | Description |
|---------|-------------|
| `AUDIT_PLEIN_POTENTIEL_20261128.md` | Audit complet zero-tolérance |
| `DEPLOYMENT_CERTIFICATE_20261130.md` | Certificat infalsifiable (mis à jour config 8 charts) |
| `docs/V10/V10_ROADMAP_90J.md` | Roadmap 13 semaines KPI-driven |
| `core/v10/v10_fatman_v21.py` | Fatman v2.1 Adaptive Core |
| `core/v10/v10_bridge_v11.py` | Bridge v1.1 Zero-Latency |
| `core/v10/v10_cortex_live.py` | Cortex Live Decision Engine |
| `core/v10/v10_learning_loop_v21.py` | Learning Loop Autonomous Evolution |
| `STATE.md` | Ce fichier — état consolidé |

---

## 🔧 CORRECTIONS CE MATIN (2026-11-29 08:35 UTC) — PRÉPARATION LIVE 22H

### Problème : Bridge v11 Log Spam
Le bridge v11 logguait **chaque** reconnexion EA (toutes les ~1s) au niveau INFO :
```
08:18:13 | INFO | EA connected: 127.0.0.1:58732
08:18:14 | INFO | EA disconnected: 127.0.0.1:58732
08:18:14 | INFO | EA connected: 127.0.0.1:59436
...
```
→ Inutilisable en production, bruit visuel, disque I/O inutile.

### Solution Appliquée (`core/v10/v10_bridge_v11.py`)
1. **Logger dédié** : `logger = logging.getLogger("v10_bridge_v11")` au lieu de `logging` root
2. **Rate-limiting par IP** (pas par port éphémère) : max 1 log INFO connect/disconnect par IP toutes les 30s
   - `_ea_connect_log`, `_ea_disconnect_log` : caches LRU bornés à 100 IP chacun
3. **Logs DEBUG** pour les reconnexions rapides (invisibles en INFO)
4. **Stats interval 60s** (au lieu de 30s) pour réduire le bruit STATS
5. **Config logging** : `asyncio` et `zmq` à WARNING, bridge logger à INFO

### Résultat Après Correction
```
09:38:54 | INFO     | v10_bridge_v11 | EA connected: 127.0.0.1:55902
09:38:54 | INFO     | v10_bridge_v11 | EA disconnected: 127.0.0.1:55902
```
→ **1 seul log connect + 1 seul log disconnect par IP sur 30s**. Propre, essentiel, optimisé.

### État Live 22h — PRÊT ✅ VALIDÉ 10:11 UTC
| Composant | Status | Notes |
|-----------|--------|-------|
| **Bridge v11** | ✅ CORRIGÉ + TESTÉ | Logs essentiels seulement, rate-limited 30s/IP, **0 erreurs** |
| **DB Forming** | ✅ OPÉRATIONNELLE | 1 bar M1 écrite (test), 9 tables, WAL activé |
| **DB Closed** | ✅ OPÉRATIONNELLE | 8,233 bars GBPUSD historiques (M1:4405, M5:1373, M15:682, M30:564, H1:484, H4:420, D1:305) |
| **DB Ticks M1** | ✅ OPÉRATIONNELLE | Template + partitions quotidiennes, INSERT OR REPLACE |
| **EA V10** | ✅ COMPILÉ | 44.8 KB, 0E/0W, 8 charts config |
| **Tests** | ✅ 1403/1403 PASS | 0 failed, 3 skipped (ib_insync manquant, 2 phase_c_exec) |
| **Risk Shield R10** | ✅ ACTIF | DD=0%, Kill Switch=OFF, capital protégé |
| **Health Check** | ✅ ALL PASSED | Bridge TCP OPEN, ZeroMQ CONNECTED, DBs OK |

### Corrections Bridge v11 (ce matin)
1. **Log spam EA connect/disconnect** → Rate-limit 30s par IP (pas par port éphémère)
2. **MessagePack désactivé** → EA envoie JSON brut + ferme connexion
3. **is_closed_bar bool** → Support natif true/false (pas string)
4. **Schema DB forming/closed** → `bar_close_time` au lieu de `bar_time_utc` inexistant
5. **Ticks M1 UNIQUE constraint** → `INSERT OR REPLACE` pour EAs concurrents
6. **Stats interval** → 60s (au lieu de 30s)

### Commandes Pour Ce Soir (22h Ouverture)
```bash
# 1. Lancer Bridge v11 (corrigé + testé)
python core/v10/v10_bridge_v11.py &

# 2. Lancer Monitor temps réel
python scripts/v10_monitor.py

# 3. Lancer Cortex Live (observe_only=True)
python core/v10/v10_cortex_live.py &

# 4. Health check validation 5 min après
python scripts/v10_health_check.py
```

---

## 🔄 PROCHAINES ÉTAPES POST-DÉPLOIEMENT

| Jour | Objectif | KPI Cible |
|------|----------|-----------|
| **J+0 (Lundi)** | Déploiement + validation 5min | EAs=8, Errors=0, Queue=0 |
| **J+1 à J+3** | Monitoring intensif, premiers trades paper | 100+ trades, WR>50% |
| **J+7** | 500 trades paper, rapport hebdo | WR>52%, DD<3% |
| **J+14** | Bayesian recalibration + drift detection | Regime acc>75% |
| **J+21** | Genetic search gen 1, Pareto deploy | Sharpe+15% |
| **J+30** | IBKR paper → micro-lot 0.01 live | 0 breach R10 |
| **J+60** | Multi-pair (4 pairs), portfolio DD<5% | Sharpe>1.8 |
| **J+90** | Full autonomy, CEO strategic only | 0 human ops |

---

## 📝 TRACE 2026-11-30 (15h36 Paris / 14:36 UTC) — Baseline `eabf076`

- **Audit archéologique V8/V9** : lois binaires, C13, seuils magiques (5.38/31.39/1.7), XGBoost AUC 0.548 → mis en quarantaine permanente
- **Création** : `docs/V10/coffre_fort/LEXIQUE_GRAMMAIRE_VIVANTE.md` (8 lentilles vivantes, doctrine probabiliste, moratoire anti-codage 10 séances Double Aveugle)
- **Maj coffre-fort** : `FICHE_MON_EDGE.md` (lien lexique + 8 lentilles), `CARNET_EXEMPLES_LECTURE.md` (modèle entrée enrichi 3 champs), `PROTOCOLE_COMPRESSEUR_FORENSIQUE_DB.md` (Prompt Maître étendu coalitions, nœud à 3, vélocité, 3 réactions)
- **Google Doc miroir** : créé pour partage comité (lien non public)
- **État** : Prêt déploiement Lundi 08:00 UTC inchangé

---

## 🔎 ÉTAPE 0 SDI TCSWL 600+ — AUDIT PARTIEL (2026-11-30)

| Métrique | Résultat | Preuve |
|----------|----------|--------|
| **Comparaison backup/live (maxΔ)** | **0.00** | Barres communes M1/M5/M15 ; forming→closed non mesuré |
| **Oscillateur** | Causal 0–100 | SDI TCSWL 600+ validé |
| **Repères affichés** | 30 / 50 / 70 | Validation statistique à compléter |
| **Somme des forces** | Variable | M1 : 279.27–493.37 ; M5 : 325.69–600.00 ; M15 : 200.00–600.00 |
| **Effet session** | Prouvé | Open Londres M5 +0.2855 / M15 +0.2743 vs Asie |

**Fichiers générés** :
- `exports/replay/replay_gbpusd_htf_latest.png` — W1/D1/H4
- `exports/replay/replay_gbpusd_4tf_latest.png` — Planche 4-TF (H1/M30/M15/M5)
- `exports/replay/replay_gbpusd_scalp_latest.png` — M15/M5/M1
- `exports/replay/audit_sdi_summary.txt` — Mini-fiche 8-TF, niveaux clés et audit complet

---

## ✅ SÉANCE #1/10 DOUBLE AVEUGLE VALIDÉE — 2026-11-30 (16:49 UTC / 17:49 Paris)

| Élément | Statut |
|---------|--------|
| **Séance #1/10 Double Aveugle** | ✅ VALIDÉE (période 27 → 30 novembre 2026) |
| **12 Lentilles Vivantes** | Documentées sur la séance ; statut **PISTES probabilistes** (LEXIQUE_GRAMMAIRE_VIVANTE.md) |
| **Google Doc Miroir** | Synchronisation déclarée par le Comité Experts |
| **Moratoire Anti-Codage Prématuré** | ✅ MAINTENU (10 séances Double Aveugle requises avant toute règle codifiée) |
| **Commit de référence** | `eabf0760` (HEAD avant cette mise à jour) |
| **SHA-256 intacts** | EA.mq4 `dbe20a25...` / EA.ex4 `80ae5c4c...` / Bridge `f9e72669...` (voir section HASHES) |

---

## 🎬 PROJECTEUR 3 OPTIQUES + WORKERS

| Composant | Spécification |
|-----------|---------------|
| **Génération** | `$env:PYTHONUTF8="1"; python scripts/v10_audit_sdi_and_replay.py --mode all` (`htf`, `intraday`, `scalp` disponibles) |
| **Sorties** | PNG + TXT dans `exports/replay/` (taille variable) |
| **Worker Visuel #2** | Gemini Pro (Compte Google Pro #2) |
| **Worker Forensique** | Lecture en mode `ro` d'une copie froide SQLite hors `data/` ; digest factuel à confronter au carnet |
| **IDENTITÉ TF** | Tables `closed_w1` à `closed_m1` lues séparément ; `G-U` et `Panier` affichés distinctement |
| **Flux** | Principal → 2 fichiers légers → Worker #2 → `[LIVRABLE POUR ARCHITECTE PRINCIPAL]` (texte seul) |
| **JAMAIS transmis** | `.db`, `.env`, `key.pem`, `telegram.json`, secrets |
| **Coût Tour de Contrôle** | **0 token image** — retour texte uniquement |
| **Prompt Maître** | `docs/V10/coffre_fort/PROTOCOLE_REPLAY_4TF_WORKER.md` |

---

## 🔐 HASHES & REPRODUCTIBILITÉ (R9) — Commit `e9a2f743`

```bash
# Git
git rev-parse HEAD
# e9a2f743 (référence antérieure ; HEAD évolue avec cette publication)

# EA source
sha256sum ea/V10_EA.mq4
# dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c

# EA compilé
sha256sum ea/V10_EA.ex4
# 80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f

# Bridge
sha256sum core/v10/v10_bridge_v11.py
# f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc

# Fatman v2.1
sha256sum core/v10/v10_fatman_v21.py
# 4d37395e54abc1efdea518feda5f045c41ce613d81dee0334594eb9d008fedec

# Test bridge ciblé
sha256sum tests/test_v10_bridge_v11_preopening.py
# 98102c9d308d9abb603f414ce4a80234d3bac31197524598ad43e8dfa7fa94f7
```

---

**ÉTAT DOCUMENTÉ** : 2026-11-30 (audit SDI partiel + architecture cible 3 terminaux + Projecteur 3 Optiques + Worker Forensique). Les SHA-256 ci-dessus ont été recalculés sur les fichiers locaux ; ceux du Bridge, de Fatman et du test reflètent le correctif MemoryError.
**ARCHITECTE** : ZCode (Plein Potentiel Activé)  
**PROCHAINE MISE À JOUR** : Post-déploiement Lundi (T+30min live)

## Revue finale pré-ouverture — 2026-11-29T15:51:30Z

Simulation/Paper [x] · Capture live [ ] · Broker [ ].
Tests ciblés : 21 passed. Suite isolée : 1266 passed, 161 skipped, 5 warnings (20.57 s).
Isolation : MetaTrader5=None, V9_EXECUTION_ENABLED=0, TMP=TEMP=D:/v10tmp ; DB V9 absente du worktree.
R10 : paramètres et contrôles de risque inchangés ; aucun ordre réel. IDENTITÉ TF : forces, historiques et régimes Cortex séparés par TF, vérifiés H1/M1.
Contournement MT4 ce soir : `ReplayOnInit=false`. Cortex : `observe_only=True` par défaut, décisions et écritures paper bloquées dans ce mode.
SHA-256 Bridge ci-dessus calculé sur les octets du fichier après patch (convention Git LF). SHA-256 EA fourni par Søn, binaire non relu dans cette revue bornée.
L'ancien statut live ci-dessus est historique : aucune nouvelle preuve de capture réelle dans cette revue.
Prochain geste : recette réelle MT4 → Bridge → DB → Cortex après ouverture, puis health check `--require-live`.

## Lot CPU/IO — 2026-11-29

Bridge : flush SQLite 1000 ms, file disque désactivée par défaut, commit conditionné par `_dirty`. Cortex : réception ZMQ passive. Tests ciblés : 29 passed. SHA-256 Bridge ci-dessus calculé sur les octets locaux du lot CPU/IO.

## Validation finale EA / Bridge — 2026-11-30

R9 : les trois SHA-256 ci-dessus ont été recalculés sur les octets locaux. L'EX4 est daté 30 s après le MQ4. `ToISO8601UTC` formate une valeur déjà convertie ; l'offset broker est soustrait une seule fois dans les appels. `g_lastClosedBarSent` marque une barre clôturée seulement après envoi réussi.

Live : `CLOSE_WAIT=0` sur :31685 ; test ciblé `10 passed` ; health check `--require-live` : code 0 avec `PYTHONUTF8=1`. Le health check affiche encore des retards négatifs M1/M5 dans les DB ; vérifier l'EA effectivement chargé dans MT4 avant de conclure à une normalisation UTC live de bout en bout.

## Correctif MemoryError Bridge / Fatman — 2026-11-30

Après 6h16 de fonctionnement, un `MemoryError` a précédé un trou de capture de 17 min (1020 s) autour de 16:35 UTC. Le SHA Git Fatman est désormais mémorisé et les caches de suivi EA du Bridge sont bornés. Test ciblé : `11 passed` avec `PYTHONUTF8=1` ; `CLOSE_WAIT=0` sur :31685. Empreintes du lot : Bridge, Fatman et test ci-dessus.


## 2026-12-01 — Zone 1 : Vases 2+3 intégrés, Frontière d’Or maintenue

Lot local : `scripts/v10_news_ledger.py`, `scripts/v10_cockpit_pack.py`, `scripts/v10_tour_de_controle.ps1`, `tests/test_v10_cockpit_pack.py`.
Visibilité et mémoire pure : aucune règle binaire de trading, aucun ordre broker, R10 et Cortex inchangés. IDENTITÉ TF stricte ; source live ouverte uniquement en URI `mode=ro`, timeout 20 s ; analyses sur copie froide.
Ledger : schéma Faireconomy réel, offsets ISO préservés vers UTC, Europe/Paris avec fallback DST européen, conservation en panne réseau, publication atomique fsync + replace.
Cockpit Live/Replay unifié : normalisation GMT+2 selon marqueur non-NULL ou cohérence created_at, dédoublonnage par TF/UTC (UTC natif prioritaire puis created_at récent), sum8 350–450 sans rejet warmup_ok=0 sur H4/H1/M30/M15 et sans blocage sum8 M5. Lookbacks propres à chaque TF, ATR14 sur les 15 dernières barres closes, Prev D1/W1 sur la dernière barre close antérieure, MURS HTF unique, ledger lu une fois, TXT/CSV atomiques.
Preuve : `PYTHONUTF8=1; pytest -q tests/test_v10_cockpit_pack.py` : **43 passed (0.73 s)** ; bases exclusivement tmp_path, aucun réseau réel dans les tests.
Dry-run réel : news `--sync` code 0 (13 événements au total), cockpit `--live` code 0 ; `D:/Backup_V10/export_froid/cockpit_2026-12-01.txt` contient W1/D1/H4/H1/M30/M15/M5, ATR14 numériques, aucun N/A et un seul en-tête MURS HTF. Source live jamais écrite par ce lot.
R9 SHA-256 avant/après identiques : MQ4 `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c` ; EX4 `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f` ; Bridge `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`.

### Mini-audit Cortex Live — plan proposé, aucune implémentation

- Conserver `observe_only=True` et créer la branche observation avant tout moteur décisionnel ; en observation, ne pas initialiser PaperLearningLedger, stratégies, risk sizing ni embeddings. Aujourd’hui le constructeur initialise encore ces composants malgré le garde-fou décisionnel.
- Raccorder le capteur à `_process_message` sur forming/closed (Vase 1), avec clés `(symbol, tf)` validées, horodatage UTC canonique, forces séparées et distinction forming/closed ; les dictionnaires actuels sont seulement indexés par TF.
- Produire des mesures descriptives par TF : extrêmes dynamiques sur fenêtres bornées, écarts/vélocités et séquence AUD/NZD pour le domino, distances et groupes de forces <4 pts ; aucune traduction BUY/SELL/WAIT ni score de décision.
- Joindre le `macro_tag` du Vase 2 (Tier-1 ±15 min, fenêtres Fix), via cache ledger rechargé seulement à modification ; écrire un JSONL observation versionné hors data/, distinct du CoT décisionnel, avec provenance, qualité et UTC/Paris.
- Borner TF/devises/symboles, deques, file JSONL et HWM ZMQ ; dédupliquer/throttler forming, rotation/rétention disque, compteurs de pertes, fermeture en finally. Tester replay synthétique, isolation TF/symbole et endurance mémoire, sans DB live ni réseau.

Prochaine action : implémenter et tester ce capteur dans un lot séparé explicitement autorisé ; poursuivre les confrontations Double Aveugle, sans promotion en règle binaire.


## 2026-12-01 — Vase 4 : Cortex observateur durci

Les 15 points d'audit sont traités dans Cortex Live, l'observateur et ses tests. Mode observe_only=True : aucun ledger paper, RiskShield, stratégie, recalibrage, sizing ou embedding initialisé ; aucun répertoire CoT créé ni appel au bloc décisionnel. Dépendances décisionnelles chargées à l'usage, imports package sans mutation de sys.path.

Historiques bornés et listes blanches par (symbol.upper(), tf.lower()), une seule mise à jour par barre clôturée, rejet des doublons/retours temporels ; forming ne pollue aucun historique. Forces et métriques non finies/non numériques rejetées atomiquement avec compteur d'erreurs. SUM8 conservé sans arrondi, drapeau hors [350,450] uniquement H4/H1/M30/M15, aucun filtrage SUM8 M5/M1. Les percentiles plats ne génèrent plus de faux extrêmes par égalité.

JSONL : création paresseuse, rotation combinée jour UTC/taille et reprise du dernier segment, verrou unique rotation/écriture, comptage UTF-8 et LF, trois tentatives PermissionError, retrait du fsync par ligne. Écriture observateur séquentielle hors boucle asyncio, sans file non bornée ; ZMQ RCVHWM=1000, linger=0, suivi/annulation des tâches paper et fermeture en finally.

Macro : cache dernier état valide conservé en panne, signature (mtime_ns, taille), formats liste/events, ISO naïf interprété UTC, fenêtre explicite respectée, priorité TIER1 > WMR_FIX > ROLLOVER. En l'absence de fenêtres datées valides : WMR 15:45–16:05 Europe/London et rollover 16:00–18:00 America/New_York, DST via zoneinfo. Les fenêtres explicites du ledger restent prioritaires.

Configuration : CortexConfig.output_dir / news_ledger_path, variables V10_CORTEX_OUTPUT_DIR / V10_NEWS_LEDGER_PATH, replis locaux exports/cortex_observer/ et exports/v10_news_ledger.json. V10_CORTEX_OBSERVE_ONLY=1 par défaut. Lancement package : python -m core.v10.v10_cortex_live. Aucun redémarrage du processus live effectué.

Validation avec PYTHONUTF8=1 : observateur + cockpit 106 passed ; suite élargie (ajout cortex, cortex_enrich, cpu_optimizations, bridge_v11_preopening) 136 passed (13.42 s). Endurance 5 000 barres, rotation multisegment, isolation constructeur complet, LKG/DST, NaN/Inf, concurrence/retry Windows et fermeture testés. Aucun accès aux DB live de ce lot. Adaptation du seul test historique Cortex dans tests/test_v10_bridge_v11_preopening.py expressément autorisée par l'utilisateur.

R9 SHA-256 avant/après identiques : MQ4 dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c ; EX4 80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f ; Bridge f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc.

## 2026-12-01 — Vase 4 V2 · Cortex observateur statistique

Implémentation `dac7d3c760f906caba7caf8f73a673826753edfe` sur la baseline `f0b8553`. Le Cortex reste en `observe_only=True`.

1. Géométrie du panier avec quatre contrastes ILR à échelle SDI symétrique, dispersion avec et hors USD et compression hors USD à partir de cinq devises lorsque l’USD est à l’écart. Domino utilise des rangs médians et contrôle chaque devise individuellement.
2. Références de niveau par `(symbol, tf)` et créneau de Londres corrigé du DST. Capacité proportionnelle à la cadence, créneaux de quatre heures en H4 et repli global en D1/W1. Le JSON expose aussi l’heure UTC réelle.
3. Quantiles EWMA centrés et interpolés avec contrôle de la taille effective de Kish. Vélocités calculées sur des barres adjacentes et comparées à leur créneau. Persistance par côté de queue.
4. Verrou `forming.` et détections hors échantillon avant ajout de la barre clôturée. Les historiques, compteurs de clôtures et détections sont isolés par symbole et timeframe.
5. Frontière d’Epps en M1/M5 avec des métriques limitées à GBP/USD et à leur différentiel. Configuration des timeframes normalisée et vérifiée.

JSONL à descripteur persistant et écritures déportées hors de la boucle asyncio. Ledger indexé par intervalles, rechargé par empreinte et tolérant aux erreurs. Le calendrier DST de secours de la bibliothèque standard couvre le rollover du dimanche. Tests d’intégration live regroupés dans la suite Cortex existante.

Validation sous Windows avec `PYTHONUTF8=1`. Suite ciblée `146 passed`. Suite élargie `1603 passed, 3 skipped`, sur une copie de validation avec archive V9 locale et rapport historique du dashboard. L’endurance contrôle un maximum de 105 contextes sur 5 000 barres synthétiques.

Contrôle R9 inchangé. EA MQ4 `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c`, EA EX4 `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f` et Bridge `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`.

Le Bridge conserve le PID `49052`. Aucun redémarrage live déclenché. Aucun processus Cortex Live détecté aux contrôles avant et après.

## 2026-12-01 — Veilleur Telegram Zone 1

`AlertRouter` en `observe_only=True` : quota journalier désactivé par défaut (`None`), plafond explicite conservé, fenêtre d'alerte `05:00–22:00 Europe/Paris` avec CET/CEST. Deux lignes Telegram : heures Paris/UTC/MT4, signature, différentiel G-U, mur et verdict PISTE ou VETO. Cooldowns, masques rollover/WMR, distance directionnelle M5/M1 et vetos conservés. Cortex transmet ces réglages au routeur ; aucun processus live redémarré.

Validation : `pytest tests/test_v10_oeil_db.py -q` avec `PYTHONUTF8=1` : **41 passed**. Suite complète : **1703 passed, 3 skipped, 1 failed** ; échec historique déjà documenté `test_cortex_observe_only_preserves_tf_identity` (`KeyError: 'gbp'`). SHA-256 R9 conformes : MQ4 `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c`, EX4 `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f`, Bridge `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`. Risk Shield R10 inchangé. Bridge PID `49052` et Cortex PID `30660` inchangés aux contrôles.

## 2026-12-01 — Intégration Zone 1 et Archive #06

Intégration `1ef0fe65a2716022f58f89dc71b61598d0d745b9` sur la baseline `bc16cb1`. Le registre couvre les huit devises, reclasse les événements historiques et écrit uniquement en cas d’ajout ou de correction de scope. Le cockpit affiche les périmètres CORE/BASKET sur le jour UTC.

Le digest lit le JSONL daté de l’Observateur, trie les segments, conserve la dernière occurrence par TF et heure de barre, et compte les erreurs de lecture. Les heures des événements sont en UTC. La frontière EPPS limite M5/M1 au volume, au spread, à la plage des clôtures et au macro tag. Le JSONL actuel de l’Observateur ne comporte pas de spread, affiché `N/D` en son absence.

Validation Windows avec `PYTHONUTF8=1`. Suite ciblée **169 tests passés** (cockpit, digest, Observer). Suite élargie **279 tests passés** (11 modules, dont Bridge préouverture, contrôles de santé, lecteur Fatman et spread). La recette PowerShell 5.1 avec commandes simulées couvre stderr, la continuation après échec du registre, le retour du code d’échec cockpit et l’entrée standard UTF-8.

Archive #06 au statut **PISTES**, hors compteur Double Aveugle maintenu à **1/10**. Bridge PID `49052`, démarré le 30 novembre 2026 à 18:02:57 (Paris), vérifié avant et après. Les trois SHA-256 R9 concordent avec la référence du bloc précédent.

## 2026-12-01 — Zone 1 · Durcissement du préchauffage Cortex V2

Préchauffage SQLite en lecture seule et interruptible, avec normalisation UTC et horaires broker GMT+2/GMT+3, validation avant dédoublonnage et isolation de chaque timeframe. Fenêtres M1/M5 de 10 et 20 jours. Plafond de 120 échantillons par créneau en M1 et de 300 pour les autres TF. En observabilité pure, le filtrage des messages précède leur décodage. Le heartbeat tourne dans une tâche dédiée et les contextes exposent le spread validé.

- Pytest avec Python 3.14 sous Windows avec `PYTHONUTF8=1` — `206 passed in 7.99s`. Le test M1 couvre 20 000 lignes source et contrôle un préchauffage inférieur à 2 s.
- Base réelle `data/v10_closed.db` en lecture seule — `0.364722300 s`, `{"d1": 282, "h1": 212, "h4": 294, "m1": 3730, "m15": 380, "m30": 300, "m5": 975, "w1": 200}`. `contexts_logged=0`, zéro JSONL créé. Bridge PID `49052` et Cortex PID `49712` présents avant et après le contrôle.
- SHA-256 R9 conformes aux empreintes certifiées
  - `V10_EA.mq4` — `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c`
  - `V10_EA.ex4` — `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f`
  - `v10_bridge_v11.py` — `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`
