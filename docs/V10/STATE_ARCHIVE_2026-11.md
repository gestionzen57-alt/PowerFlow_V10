# STATE_ARCHIVE_2026-11.md — Archives 29–30/11/2026 (PID 49052, Fatman XGBoost, IBKR, anciens logs)

> Historique de novembre extrait du STATE.md. Les entrées de décembre restent dans le fichier actif.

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

---

## Revue finale pré-ouverture — 2026-11-29T15:51:30Z

Simulation/Paper [x] · Capture live [ ] · Broker [ ].
Tests ciblés : 21 passed. Suite isolée : 1266 passed, 161 skipped, 5 warnings (20.57 s).
Isolation : MetaTrader5=None, V9_EXECUTION_ENABLED=0, TMP=TEMP=D:/v10tmp ; DB V9 absente du worktree.
R10 : paramètres et contrôles de risque inchangés ; aucun ordre réel. IDENTITÉ TF : forces, historiques et régimes Cortex séparés par TF, vérifiés H1/M1.
Contournement MT4 ce soir : `ReplayOnInit=false`. Cortex : `observe_only=True` par défaut, décisions et écritures paper bloquées dans ce mode.
SHA-256 Bridge ci-dessus calculé sur les octets du fichier après patch (convention Git LF). SHA-256 EA fourni par Søn, binaire non relu dans cette revue bornée.
L'ancien statut live ci-dessus est historique : aucune nouvelle preuve de capture réelle dans cette revue.
Prochain geste : recette réelle MT4 → Bridge → DB → Cortex après ouverture, puis health check `--require-live`.

---

## Lot CPU/IO — 2026-11-29

Bridge : flush SQLite 1000 ms, file disque désactivée par défaut, commit conditionné par `_dirty`. Cortex : réception ZMQ passive. Tests ciblés : 29 passed. SHA-256 Bridge ci-dessus calculé sur les octets locaux du lot CPU/IO.

---

## Validation finale EA / Bridge — 2026-11-30

R9 : les trois SHA-256 ci-dessus ont été recalculés sur les octets locaux. L'EX4 est daté 30 s après le MQ4. `ToISO8601UTC` formate une valeur déjà convertie ; l'offset broker est soustrait une seule fois dans les appels. `g_lastClosedBarSent` marque une barre clôturée seulement après envoi réussi.

Live : `CLOSE_WAIT=0` sur :31685 ; test ciblé `10 passed` ; health check `--require-live` : code 0 avec `PYTHONUTF8=1`. Le health check affiche encore des retards négatifs M1/M5 dans les DB ; vérifier l'EA effectivement chargé dans MT4 avant de conclure à une normalisation UTC live de bout en bout.

---

## Correctif MemoryError Bridge / Fatman — 2026-11-30

Après 6h16 de fonctionnement, un `MemoryError` a précédé un trou de capture de 17 min (1020 s) autour de 16:35 UTC. Le SHA Git Fatman est désormais mémorisé et les caches de suivi EA du Bridge sont bornés. Test ciblé : `11 passed` avec `PYTHONUTF8=1` ; `CLOSE_WAIT=0` sur :31685. Empreintes du lot : Bridge, Fatman et test ci-dessus.

---

*Fin de l'archive 2026-11. Pour l'état actuel (≥ 01/12/2026), voir `D:\Projet\V10\STATE.md`.*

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
