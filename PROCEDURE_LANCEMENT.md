# PROCÉDURE DE LANCEMENT V10 — PRODUCTION RELEASE v10.3.0

> **Objectif** : Déployer V10 sur MT4 live, Bridge v11 + Cortex Live + Monitor  
> **Date cible :** 2026-11-29 22:00 UTC (ouverture marché)  
> **Architecture :** GBPUSD single-pair → 8 forces → 8 TFs → 3 DBs → ZMQ 5555 → Cortex Live

---

## 📋 PRÉREQUIS VALIDÉS (10:11 UTC)

| Composant | Status | Version |
|-----------|--------|---------|
| Bridge V10 | ✅ READY | v11.0 (corrigé) |
| Fatman Engine | ✅ READY | v2.1.0 (Kalman, QForest, HMM+PELT, XGBoost) |
| EA V10 | ✅ COMPILÉ | v10.0.0 (44.8 KB, 0E/0W) |
| DB Forming | ✅ READY | 9 tables, WAL, 1 bar test |
| DB Closed | ✅ READY | 8,233 bars GBPUSD (M1→D1) |
| DB Ticks M1 | ✅ READY | Template + partitions |
| Tests | ✅ 1403 PASS | 0 failed, 3 skipped |
| Risk Shield R10 | ✅ ACTIF | DD=0%, Kill=OFF |

---

## 🚀 DÉPLOIEMENT CE SOIR 22h — CHECKLIST ORDRE STRICT

### 1. ARRÊTER ANCIEN BRIDGE (si running)
```powershell
taskkill /f /im python.exe
# ou
pkill -f v10_bridge
```

### 2. COMPILER EA DANS METAEDITOR (F7)
- Ouvrir `ea/V10_EA.mq4` dans MetaEditor
- F7 → Build successful (0 Errors, 0 Warnings)
- Vérifier `ea/V10_EA.ex4` = 44,864 bytes

### 3. DÉPLOYER SUR 1 MT4 / 8 CHARTS GBPUSD

| Chart | Timeframe | Mode | Priorité | DB Cible | Topic ZMQ |
|-------|-----------|------|----------|----------|-----------|
| **#1** | M1 | **MODE_TICK** | CRITIQUE | `v10_ticks_m1.db` | `ticks.m1` |
| **#2** | M1 | **MODE_FORMING** | CRITIQUE | `v10_forming.db` | `forming.m1` |
| **#3** | M1 | **MODE_CLOSED** | CRITIQUE | `v10_closed.db` | `closed.m1` |
| **#4** | M5 | **MODE_CLOSED** | HAUTE | `v10_closed.db` | `closed.m5` |
| **#5** | M15 | **MODE_CLOSED** | HAUTE | `v10_closed.db` | `closed.m15` |
| **#6** | M30 | **MODE_CLOSED** | HAUTE | `v10_closed.db` | `closed.m30` |
| **#7** | H1 | **MODE_CLOSED** | HAUTE | `v10_closed.db` | `closed.h1` |
| **#8** | H4 | **MODE_CLOSED** | HAUTE | `v10_closed.db` | `closed.h4` |

**Paramètres communs EA :**
```
BridgePort = 31685
BridgeHost = "127.0.0.1"
IndName = "SDI TCSWL 600+"
IncludeOHLC = true
IncludeSpread = true
IncludeBidAsk = true
IncludeTickVolume = true
EnableAntiDuplicate = true
DebugPrint = false
BrokerUTCOffsetHours = 3
VelocityWindowMs = 5000
MinForceDelta = 0.05
ReplayOnInit = true
ReplayBars = 600
```

### 4. LANCER BRIDGE v11 (Terminal 1)
```bash
python core/v10/v10_bridge_v11.py &
```
**Attendu :**
```
10:10:55 | INFO | v10_bridge_v11 | V10 Bridge v1.1 listening on 127.0.0.1:31685
10:10:55 | INFO | v10_bridge_v11 | Fatman: v2.1.0 | 8 TFs x 8 currencies
10:10:56 | INFO | v10_bridge_v11 | EA connected: 127.0.0.1:xxxxx
10:10:56 | INFO | v10_bridge_v11 | EA disconnected: 127.0.0.1:xxxxx
```

### 5. LANCER MONITOR TEMPS RÉEL (Terminal 2)
```bash
python scripts/v10_monitor.py
```
**Attendu :** Forces, régimes, signaux qui défilent en temps réel

### 6. LANCER CORTEX LIVE (Terminal 3)
```bash
python core/v10/v10_cortex_live.py &
```
**Attendu :** Chain-of-Thought 5 étapes, décisions, positions

### 7. HEALTH CHECK T+5min
```bash
python scripts/v10_health_check.py
```
**Doit retourner :** ✅ ALL CHECKS PASSED

---

## 🔍 VALIDATION POST-DÉPLOIEMENT (T+5min)

| Critère | OK | NOK |
|---------|----|-----|
| Bridge TCP OPEN (31685) | ✅ | 🔴 Restart bridge |
| ZeroMQ CONNECTED (5555) | ✅ | 🔴 Vérifier port |
| EAs connectés = 8 | ✅ | 🔴 Vérifier MT4 charts |
| Errors = 0 | ✅ | 🔴 Vérifier logs bridge |
| Queue = 0 | ✅ | 🔴 Backpressure |
| Forming > 0 (M1) | ✅ | 🟡 Attendre 1min |
| Closed > 0 (M1) | ✅ | 🟡 Attendre clôture |
| Ticks > 0 | ✅ | 🟡 Vérifier MODE_TICK |

---

## 📊 MONITORING QUOTIDIEN

| Heure | Action | Commande |
|-------|--------|----------|
| **08:00** | Health check matin | `python scripts/v10_health_check.py` |
| **22:00** | Déploiement + validation | Checklist ci-dessus |
| **22:05** | Health check T+5min | `python scripts/v10_health_check.py` |
| **Continu** | Monitor forces/régimes | Terminal 2 : `python scripts/v10_monitor.py` |
| **Continu** | Cortex décisions | Terminal 3 : `python core/v10/v10_cortex_live.py &` |

---

## 🛡️ RISK SHIELD R10 — GARDE-FOUS ABSOLUS

```json
{
  "max_drawdown_pct": 10.0,
  "max_position_pct": 2.0,
  "max_leverage": 5.0,
  "kill_switch": {
    "auto": true,
    "manual_override": "CEO_CONFIRMED",
    "latency_ms": "< 100"
  }
}
```

**Alertes critiques :**
| Seuil | Action |
|-------|--------|
| DD > 8% | 🟡 Telegram CEO + Préparer kill |
| DD > 10% | 🔴 HALT AUTO + CEO_CONFIRMED pour restart |
| Bridge EAs < 8 > 60s | 🔴 Restart bridge + Vérifier MT4 |

**Kill Switch Manuel :**
```bash
python -c "from core.v10.v10_risk_shield import create_risk_shield; s=create_risk_shield(); s.manual_kill_switch('CEO_MANUAL')"
```

---

## 📁 FICHIERS DE RÉFÉRENCE

| Fichier | Usage |
|---------|-------|
| `STATE.md` | État complet système (lire en premier) |
| `docs/V10/DOCTRINE_PLEIN_POTENTIEL.md` | R1-R10, la loi |
| `docs/V10/V10_SYSTEM_OVERVIEW.md` | Architecture complète |
| `docs/V10/V10_TROUBLESHOOTING.md` | Diagnostic erreurs |
| `docs/V10/V10_EA_CONFIG.md` | Référence paramètres EA |
| `GPT_HANDOFF_20261129.md` | Passation GPT session |
| `GPT_CONTINUATION_PROMPT_20261129.md` | Prompt continuation GPT |

---

## 🔧 DÉPANNAGE RAPIDE

| Problème | Solution |
|----------|----------|
| Bridge "Address in use" (5555) | `taskkill /f /im python.exe` puis relancer |
| EA ne connecte pas | Vérifier `BridgePort=31685`, `BridgeHost=127.0.0.1`, MT4 autorise DLL |
| 0 trades > 2h marché ouvert | Vérifier Cortex logs, seuils signaux, overlap 12-16 UTC |
| DD > 8% | Telegram CEO + `python -c "from core.v10.v10_risk_shield import create_risk_shield; s=create_risk_shield(); s.manual_kill_switch('CEO_MANUAL')"` |
| Logs bridge spam | Déjà corrigé v11 — rate-limit 30s/IP |

---

## 📈 ROADMAP 90 JOURS (APRÈS DÉPLOIEMENT)

| Jour | Objectif | KPI |
|------|----------|-----|
| **J+0** | Déploiement + validation | EAs=8, Errors=0 |
| **J+3** | 100+ trades paper | WR>50%, DD<3% |
| **J+7** | 500+ trades + drift detect | WR>52%, DD<3%, auto-recalib |
| **J+14** | Genetic search Gen 1 | Pareto déployé |
| **J+30** | IBKR paper → 0.01 lot live | 0 breach R10 |
| **J+60** | Multi-pair (4 paires) | Portfolio DD<5% |
| **J+90** | Full autonomy | 0 human ops |

---

*PROCEDURE_LANCEMENT.md — Mis à jour 2026-11-29 10:25 UTC pour Live 22h*  
*PowerFlow V10 v10.3.0 — Bridge v11 corrigé, Production Ready*