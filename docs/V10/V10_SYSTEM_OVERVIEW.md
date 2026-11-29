# PowerFlow V10 — System Overview

> **Version**: 10.0.0 | **Date**: 2026-11-28 | **Status**: Production Ready

---

## 🎯 Vision

**PowerFlow V10** est un système cognitif financier auto-apprenant, autonome, qui observe, structure, invente, apprend, agit, explique, optimise — sans permission préalable.

**Architecture**: GBPUSD single-pair → 8 currency forces → 8 timeframes → 3 DBs → ZeroMQ stream → Cortex Live

---

## 🏗️ Architecture Globale

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         MT4 (Single Instance)                               │
│  ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐         │
│  │ M1  │ │ M5  │ │ M15 │ │ M30 │ │ H1  │ │ H4  │ │ D1  │ │ W1  │         │
│  │FORM │ │CLOS │ │CLOS │ │CLOS │ │CLOS │ │CLOS │ │CLOS │ │CLOS │         │
│  └──┬──┘ └──┬──┘ └──┬──┘ └──┬──┘ └──┬──┘ └──┬──┘ └──┬──┘ └──┬──┘         │
│     └──────┴──────┴──────┴──────┴──────┴──────┴──────┴──────┘            │
│                              │                                              │
│                    TCP JSON (port 31685)                                   │
│                              ▼                                              │
└──────────────────────────────┼──────────────────────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                        V10 BRIDGE (Python asyncio)                          │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────────┐   │
│  │ TCP Server  │──│ Fatman RT   │──│ 3 DBs       │──│ ZeroMQ PUB      │   │
│  │ Port 31685  │  │ v2.0.0      │  │ (forming/   │  │ Port 5555       │   │
│  │ 8 EAs       │  │ 8TF×8CCY    │  │  closed/    │  │ forming.*       │   │
│  └─────────────┘  └─────────────┘  │  ticks)     │  │ closed.*        │   │
│                                    └─────────────┘  │ ticks.*         │   │
│                                                     └─────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────┘
                               ▼
                    ┌───────────────────────┐
                    │ ZeroMQ SUB Consumers  │
                    │ • Cortex Live         │
                    │ • Monitor             │
                    │ • Alerting            │
                    └───────────────────────┘
```

---

## 📊 Composants

### 1. EA V10 Unique (`ea/V10_EA.mq4`)
- **Single file** déployable sur 8 charts GBPUSD
- **3 modes**: `MODE_FORMING` (M1), `MODE_CLOSED` (M5..W1), `MODE_TICK` (M1 velocity)
- **SDI TCSWL 600+** : calcule 8 forces devises (DLL), EA = transport only
- **ReplayOnInit** : 600 bars history au démarrage
- **Anti-duplicate** : signature forces + shift

### 2. Fatman Real-time Engine v2.0.0 (`core/v10/v10_fatman_realtime.py`)
- **8 CurrencyEngines** parallèles (USD, EUR, GBP, JPY, CAD, CHF, AUD, NZD)
- **Incremental**: EMA(8/34), ATR(14), PercentileRank(50), Velocity(5)
- **Warmup**: 600 bars min, progress tracking
- **Gap Detection**: SESSION, WEEKEND, NEWS, RECOVERY
- **Regime Classification**: TREND_UP, TREND_DOWN, RANGE, CHOP, UNKNOWN
- **Versioned**: `fatman_version`, `fatman_params` dans chaque snapshot

### 3. V10 Bridge (`core/v10/v10_bridge.py`)
- **Asyncio TCP Server** (port 31685) — 8 connexions EA simultanées
- **Disk Queue** persistante (survie crash/restart)
- **3 DBs atomiques** : forming (hot), closed (cold), ticks_m1 (scalping)
- **ZeroMQ PUB** (port 5555) : `forming.*`, `closed.*`, `ticks.*`
- **Stats** toutes les 30s, flush DB 100ms

### 4. Bases de Données (SQLite + WAL)

| DB | Tables | Usage | Rétention |
|----|--------|-------|-----------|
| `v10_forming.db` | 8 (M1..W1) | Hot path, forming bars | ∞ |
| `v10_closed.db` | 8 + partitions mensuelles | Cold path, backtest | ∞ |
| `v10_ticks_m1.db` | Template + daily partitions | Scalping, ML | 7 jours (TTL) |

**Schéma unifié** : PK = `(symbol, bar_time)`, `WITHOUT ROWID`, colonnes Fatman enrichies

### 5. ZeroMQ Topics
| Topic | Payload | Fréquence |
|-------|---------|-----------|
| `forming.{tf}` | ForcesSnapshot | ~5s (M5/M15/H1) |
| `closed.{tf}` | ForcesSnapshot | À la clôture |
| `ticks.m1` | Tick data + velocity | Chaque tick |

---

## 🔄 Flux de Données

```
1. MT4 Chart (GBPUSD, TF) 
   → SDI DLL calcule 8 forces
   → EA V10 package JSON
   → TCP send to Bridge:31685

2. Bridge (asyncio)
   → Parse + Validate
   → Fatman RT enrichit (warmup, gaps, velocity, regime)
   → INSERT OR REPLACE (forming) / INSERT (closed)
   → ZeroMQ PUB (topic = forming.tf / closed.tf / ticks.m1)
   → Disk Queue push (persistance crash)

3. Consumers (ZeroMQ SUB)
   → Cortex Live : décisions temps réel
   → Monitor : affichage temps réel
   → Alerting : seuils franchis
```

---

## 📁 Structure Projet

```
D:\Projet\V10\
├── core\v10\
│   ├── v10_bridge.py           # Bridge principal
│   ├── v10_fatman_realtime.py  # Fatman RT Engine v2.0.0
│   ├── v10_fatman_engine.py    # Legacy (DB reader)
│   └── v10_db_config.py        # Paths DB
├── ea\
│   └── V10_EA.mq4              # EA unique paramétrable
├── scripts\
│   ├── v10_init_dbs.py         # Création 3 DBs + schémas
│   ├── v10_backfill_clean.py   # V9→V10 déduplication
│   ├── v10_monitor.py          # Monitor ZMQ temps réel
│   ├── v10_health_check.py     # Santé complète
│   ├── v10_startup.py          # Orchestration complète
│   └── v10_backfill_v9.py      # Legacy
├── data\
│   ├── v10_forming.db          # Hot path
│   ├── v10_closed.db           # Cold path
│   └── v10_ticks_m1.db         # Scalping
└── docs\V10\
    ├── V10_SYSTEM_OVERVIEW.md
    ├── V10_DEPLOYMENT_GUIDE.md
    ├── V10_EA_CONFIG.md
    ├── V10_TROUBLESHOOTING.md
    └── CHANGELOG_V10.md
```

---

## ⚙️ Configuration Critique

### EA Parameters
```cpp
BridgePort = 31685
BridgeHost = "127.0.0.1"
IndName = "SDI TCSWL 600+"
BufIdx_AUD=0, BufIdx_GBP=1, BufIdx_JPY=2, BufIdx_USD=3
BufIdx_CAD=4, BufIdx_EUR=5, BufIdx_CHF=6, BufIdx_NZD=7
BrokerUTCOffsetHours = 3  // Vérifier DST broker !
VelocityWindowMs = 5000
MinForceDelta = 0.05
ReplayOnInit = true, ReplayBars = 600
```

### Bridge Config
```python
tcp_host = "127.0.0.1"
tcp_port = 31685
zmq_pub_port = 5555
db_forming_path = "data/v10_forming.db"
db_closed_path = "data/v10_closed.db"
db_ticks_path = "data/v10_ticks_m1.db"
queue_dir = "data/bridge_queue"
fatman_version = "v2.0.0"
```

### Fatman Params (v2.0.0)
```json
{
  "ema_fast": 8,
  "ema_slow": 34,
  "atr_period": 14,
  "percentile_window": 50,
  "velocity_smooth": 5,
  "warmup_min_bars": 600,
  "neutral_force": 50.0,
  "force_range": [0.0, 100.0]
}
```

---

## 📈 Monitoring & Alerting

### Health Check (`scripts/v10_health_check.py`)
- DBs: existence, taille, fraîcheur, compteurs
- Bridge port: TCP connect test
- ZeroMQ: connection + message test
- EA files: .mq4 + .ex4 presence

### Monitor Temps Réel (`scripts/v10_monitor.py`)
```
[15:30:45] FORMING M15 | USD=65.2 EUR=34.1 GBP=58.7 | warmup=True
[15:30:45] CLOSED  H1  | USD=62.1 EUR=35.2 GBP=55.3 | regime=TREND_UP
[15:30:45] TICKS   M1  | USD=64.8 EUR=33.9 GBP=59.1
```

### Bridge Stats (toutes les 30s)
```
STATS | Up: 3600s | Msgs: 15234 | Forming: 8921 | Closed: 432 | Ticks: 5881 | Queue: 0 | Errors: 0 | EAs: 8
```

---

## 🚀 Déploiement Production

### Checklist Pré-déploiement
- [ ] Bridge arrêté (`pkill -f v10_bridge.py`)
- [ ] EA compilé dans MetaEditor (F7, 0 erreurs)
- [ ] 8 charts GBPUSD ouverts sur 1 MT4
- [ ] Config EA correcte sur chaque chart
- [ ] Broker UTC offset vérifié
- [ ] Ancien V9 capture_server arrêté

### Démarrage
```bash
# Terminal 1 - Bridge
python core/v10/v10_bridge.py

# Terminal 2 - Monitor
python scripts/v10_monitor.py

# Validation
python scripts/v10_health_check.py
```

### Validation Post-déploiement
- [ ] 8 EAs connectés (Bridge logs "EA connec
