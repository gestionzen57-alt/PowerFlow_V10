# PowerFlow V10 — EA Configuration Reference

> **Version**: 10.0.0 | **EA File**: `ea/V10_EA.mq4` | **Compiled**: `V10_EA.ex4`

---

## 📋 Complete Parameter Reference

### 🔌 Bridge Connection
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `BridgePort` | `int` | `31685` | TCP port du V10 Bridge (doit correspondre au bridge Python) |
| `BridgeHost` | `string` | `"127.0.0.1"` | IP du bridge (localhost si même machine) |

### ⏱️ Timeframe & Mode
| Parameter | Type | Default | Options | Description |
|-----------|------|---------|---------|-------------|
| `Timeframe` | `ENUM_TIMEFRAMES` | `PERIOD_M15` | `PERIOD_M1`..`PERIOD_W1` | Timeframe du chart (auto si attaché au chart) |
| `Mode` | `ENUM_MODE` | `MODE_CLOSED` | `MODE_FORMING` (0), `MODE_CLOSED` (1), `MODE_TICK` (2) | Type de capture |

**Mode Selection Guide:**
| Chart TF | Recommended Mode | Rationale |
|----------|------------------|-----------|
| M1 | `MODE_FORMING` (0) ou `MODE_TICK` (2) | Forming bar chaque tick ou velocity |
| M5, M15, M30, H1, H4, D1, W1 | `MODE_CLOSED` (1) | Barre fermée seulement |

### 📊 SDI Indicator Settings
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `IndName` | `string` | `"SDI TCSWL 600+"` | **Nom EXACT** de l'indicateur SDI chargé sur le chart |
| `RefSymbol` | `string` | `""` | Vide = symbole du chart courant (GBPUSD) |

### 🎯 Buffer Indices (SDI TCSWL 600+ Order)
> **CRITICAL** : L'ordre doit correspondre EXACTEMENT à l'indicateur SDI chargé

| Parameter | Type | Default | Currency | Buffer Position |
|-----------|------|---------|----------|-----------------|
| `BufIdx_AUD` | `int` | `0` | AUD | Buffer 0 |
| `BufIdx_GBP` | `int` | `1` | GBP | Buffer 1 |
| `BufIdx_JPY` | `int` | `2` | JPY | Buffer 2 |
| `BufIdx_USD` | `int` | `3` | USD | Buffer 3 |
| `BufIdx_CAD` | `int` | `4` | CAD | Buffer 4 |
| `BufIdx_EUR` | `int` | `5` | EUR | Buffer 5 |
| `BufIdx_CHF` | `int` | `6` | CHF | Buffer 6 |
| `BufIdx_NZD` | `int` | `7` | NZD | Buffer 7 |

> ⚠️ **Verification** : Utiliser `SDI_Diagnostic` sur un chart pour confirmer l'ordre des buffers

### 📈 Capture Options
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `IncludeOHLC` | `bool` | `true` | Inclure Open/High/Low/Close |
| `IncludeSpread` | `bool` | `true` | Inclure spread (points + price) |
| `IncludeBidAsk` | `bool` | `true` | Inclure Bid/Ask/Mid |
| `IncludeTickVolume` | `bool` | `true` | Inclure tick volume |
| `EnableAntiDuplicate` | `bool` | `true` | Anti-doublon (signature forces) |
| `DebugPrint` | `bool` | `false` | Logs détaillés dans Experts log |

### 🌍 Timezone
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `BrokerUTCOffsetHours` | `int` | `3` | **Décalage Broker → UTC** (ex: IC Markets = 3 en été, 2 en hiver) |

> ⚠️ **CRITICAL** : Doit être mis à jour à chaque changement DST (mars/novembre)

### ⚡ Tick Mode (M1 Only)
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `VelocityWindowMs` | `int` | `5000` | Fenêtre glissante pour velocity (ms) |
| `MinForceDelta` | `double` | `0.05` | Seuil min variation force pour envoyer tick |
| `ReplayOnInit` | `bool` | `true` | Rejouer historique au démarrage |
| `ReplayBars` | `int` | `600` | Nombre de bougies fermées à rejouer |

---

## 📊 Deployment Matrix (8 Charts GBPUSD — Bridge Max 8 EAs)

| Chart # | Timeframe | Mode Parameter | Use Case | DB Cible | Topic ZMQ |
|---------|-----------|----------------|----------|----------|-----------|
| **1** | **M1** | **`MODE_TICK` (2)** | **Vélocité tick-by-tick (scalping, ML)** | `v10_ticks_m1.db` | `ticks.m1` |
| **2** | **M1** | **`MODE_FORMING` (0)** | **Barres M1 forming temps réel** | `v10_forming.db` | `forming.m1` |
| **3** | **M1** | **`MODE_CLOSED` (1)** | **Barres M1 closes (backtest)** | `v10_closed.db` | `closed.m1` |
| **4** | **M5** | **`MODE_CLOSED` (1)** | Barres fermées 5min + confluence | `v10_closed.db` | `closed.m5` |
| **5** | **M15** | **`MODE_CLOSED` (1)` | **Barres fermées 15min (décision principale)** | `v10_closed.db` | `closed.m15` |
| **6** | **M30** | **`MODE_CLOSED` (1)` | Barres fermées 30min + confluence | `v10_closed.db` | `closed.m30` |
| **7** | **H1** | **`MODE_CLOSED` (1)` | **Barres fermées 1h (régime + décision)** | `v10_closed.db` | `closed.h1` |
| **8** | **H4** | **`MODE_CLOSED` (1)` | **Barres fermées 4h (structure + régime)** | `v10_closed.db` | `closed.h4` |

> **⚠️ Bridge Limit** : Max 8 EAs simultanés (`max_concurrent_eas=8` dans `v10_bridge.py`)
> 
> **Manquants (slots pleins)** : D1, W1, MODE_FORMING sur TF > M1
> 
> **Pour activer** : Augmenter `max_concurrent_eas` → relancer bridge

---

## 📝 JSON Output Format (Bridge Schema v1.0)

### Forming / Closed Bar
```json
{
  "schema_version": "1.0",
  "snapshot_id": "v10-GBPUSD-M15-1701187200-000001",
  "timestamp": "2026-11-28T15:30:00.000Z",
  "source": "MT4_SDI",
  "symbol": "GBPUSD",
  "timeframe": "M15",
  "bar_time": 1701187200,
  "bar_close_time": 1701188100,
  "server_time": 1701187205,
  "capture_time": 1701187205,
  "shift": 1,
  "is_closed_bar": true,
  "open": 1.2650,
  "high": 1.2660,
  "low": 1.2640,
  "close": 1.2655,
  "tick_volume": 1250,
  "spread_points": 10,
  "spread_price": 0.00010,
  "bid": 1.2654,
  "ask": 1.2656,
  "mid": 1.2655,
  "force_usd": 65.23,
  "force_gbp": 58.41,
  "force_eur": 34.12,
  "force_jpy": 45.67,
  "force_cad": 42.33,
  "force_chf": 28.91,
  "force_aud": 41.56,
  "force_nzd": 38.72,
  "bridge_version": "V10_EA_v10.0.0"
}
```

### Tick Mode (M1 Only)
```json
{
  "schema_version": "1.0",
  "snapshot_id": "v10-GBPUSD-M1-1701187205-000001",
  "timestamp": "2026-11-28T15:30:05.000Z",
  "source": "MT4_SDI",
  "symbol": "GBPUSD",
  "timeframe": "M1",
  "mode": "tick_velocity",
  "bar_time": 1701187200,
  "bar_close_time": 1701187260,
  "server_time": 1701187205,
  "capture_time": 1701187205,
  "shift": 0,
  "is_closed_bar": false,
  "open": 1.2650,
  "high": 1.2658,
  "low": 1.2649,
  "close": 1.2655,
  "tick_volume": 45,
  "spread_points": 10,
  "spread_price": 0.00010,
  "bid": 1.2654,
  "ask": 1.2656,
  "mid": 1.2655,
  "force_usd": 65.23,
  "force_gbp": 58.41,
  "force_eur": 34.12,
  "force_jpy": 45.67,
  "force_cad": 42.33,
  "force_chf": 28.91,
  "force_aud": 41.56,
  "force_nzd": 38.72,
  "vitesse_tick_usd": 0.012,
  "vitesse_tick_gbp": -0.008,
  "vitesse_tick_eur": 0.005,
  "vitesse_tick_jpy": -0.003,
  "vitesse_tick_cad": 0.001,
  "vitesse_tick_chf": -0.002,
  "vitesse_tick_aud": 0.007,
  "vitesse_tick_nzd": -0.004,
  "nb_ticks_fenetre": 23,
  "fenetre_ms": 5000,
  "dernier_tick_timestamp": "2026-11-28T15:30:05.000Z",
  "bridge_version": "V10_EA_v10.0.0"
}
```

---

## 🔧 Buffer Order Verification (SDI Diagnostic)

### Procedure
1. Ouvrir chart GBPUSD M15
2. Charger indicateur "SDI TCSWL 600+"
2. Ouvrir MetaEditor → New → Script → `SDI_Diagnostic.mq4`
3. Compiler (F7) + Attacher au chart
4. Lire logs Experts → Confirmer ordre

### Expected Log Output
```
[SDI Diagnostic] Buffer 0 = AUD (value: 42.3)
[SDI Diagnostic] Buffer 1 = GBP (value: 65.1)
[SDI Diagnostic] Buffer 2 = JPY (value: 38.9)
[SDI Diagnostic] Buffer 3 = USD (value: 72.4)
[SDI Diagnostic] Buffer 4 = CAD (value: 41.2)
[SDI Diagnostic] Buffer 5 = EUR (value: 35.8)
[SDI Diagnostic] Buffer 6 = CHF (value: 29.5)
[SDI Diagnostic] Buffer 7 = NZD (value: 37.1)
```

### If Order Differs
Modifier les `BufIdx_*` dans les paramètres EA pour correspondre.

---

## 📋 Per-Chart Configuration Summary

### Chart 1: M1 MODE_TICK (Vélocité)
```
Timeframe = PERIOD_M1
Mode = MODE_TICK (2)
ReplayOnInit = true
ReplayBars = 600
VelocityWindowMs = 5000
MinForceDelta = 0.05
```

### Chart 2: M1 MODE_FORMING (Barres forming)
```
Timeframe = PERIOD_M1
Mode = MODE_FORMING (0)
ReplayOnInit = true
ReplayBars = 600
```

### Chart 3: M1 MODE_CLOSED (Barres closes)
```
Timeframe = PERIOD_M1
Mode = MODE_CLOSED (1)
ReplayOnInit = true
ReplayBars = 600
```

### Chart 4: M5 MODE_CLOSED
```
Timeframe = PERIOD_M5
Mode = MODE_CLOSED (1)
ReplayOnInit = true
ReplayBars = 600
```

### Chart 5: M15 MODE_CLOSED (Décision principale Cortex)
```
Timeframe = PERIOD_M15
Mode = MODE_CLOSED (1)
ReplayOnInit = true
ReplayBars = 600
```

### Chart 6: M30 MODE_CLOSED
```
Timeframe = PERIOD_M30
Mode = MODE_CLOSED (1)
ReplayOnInit = true
ReplayBars = 600
```

### Chart 7: H1 MODE_CLOSED (Régime + Décision)
```
Timeframe = PERIOD_H1
Mode = MODE_CLOSED (1)
ReplayOnInit = true
ReplayBars = 600
```

### Chart 8: H4 MODE_CLOSED (Structure + Régime)
```
Timeframe = PERIOD_H4
Mode = MODE_CLOSED (1)
ReplayOnInit = true
ReplayBars = 600
```

### Common (All 8 Charts)
```
BridgePort = 31685
BridgeHost = "127.0.0.1"
IndName = "SDI TCSWL 600+"
BufIdx_AUD = 0, BufIdx_GBP = 1, BufIdx_JPY = 2, BufIdx_USD = 3
BufIdx_CAD = 4, BufIdx_EUR = 5, BufIdx_CHF = 6, BufIdx_NZD = 7
IncludeOHLC = true
IncludeSpread = true
IncludeBidAsk = true
IncludeTickVolume = true
EnableAntiDuplicate = true
DebugPrint = false
BrokerUTCOffsetHours = 3  // VERIFY WITH YOUR BROKER!
VelocityWindowMs = 5000
MinForceDelta = 0.05
ReplayOnInit = true
ReplayBars = 600
```

---

## ✅ Pre-Flight Checklist

- [ ] EA compilé sans erreur (F7 dans MetaEditor)
- [ ] 8 charts GBPUSD ouverts sur 1 MT4
- [ ] SDI TCSWL 600+ chargé sur chaque chart
- [ ] Buffer indices vérifiés avec SDI_Diagnostic
- [ ] BrokerUTCOffsetHours correct pour broker actuel
- [ ] Bridge V10 démarré AVANT de charger EAs
- [ ] Port
