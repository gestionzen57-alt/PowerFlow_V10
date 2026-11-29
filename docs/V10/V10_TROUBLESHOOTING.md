# PowerFlow V10 — Troubleshooting Guide

> **Version**: 10.0.0 | **Target**: Quick Resolution for Common Issues

---

## 🚨 Critical Issues (Blockers)

### 1. Port 31685 Already in Use
**Error**: `[Errno 10048] Only one usage of each socket address`

**Cause**: Ancien V9 capture_server ou bridge V10 déjà lancé

**Fix**:
```bash
# Find process
netstat -ano | findstr 31685

# Kill process
taskkill /PID <pid> /F

# Or PowerShell
Stop-Process -Id <pid> -Force
```

### 2. EA Not Connecting to Bridge
**Symptoms**: EA logs show "connect() failed" ou pas de "EA connected" dans bridge logs

**Causes & Fixes**:
| Cause | Fix |
|-------|-----|
| Bridge pas démarré | Démarrer bridge AVANT de charger EAs |
| Mauvais port | Vérifier `BridgePort = 31685` dans EA = bridge config |
| Mauvais host | `BridgeHost = "127.0.0.1"` (localhost) |
| Firewall | Autoriser port 31685 in/out |
| MT4 "Allow DLL imports" | Cocher dans EA settings → Dependencies |

### 3. Forces = 50.0 Everywhere (Neutral)
**Symptoms**: Toutes les forces = 50.0, warmup_ok = false

**Causes & Fixes**:
| Cause | Fix |
|-------|-----|
| Warmup incomplet | Attendre 600 bars fermées (ReplayOnInit=600) |
| ReplayOnInit = false | Mettre `ReplayOnInit = true`, `ReplayBars = 600` |
| SDI pas chargé | Vérifier indicateur "SDI TCSWL 600+" sur chart |
| Buffer indices wrong | Vérifier avec `SDI_Diagnostic` |

### 4. Forces Values Wrong / Inverted
**Symptoms**: USD fort quand devrait être faible, corrélations inversées

**Fixes**:
| Issue | Fix |
|-------|-----|
| Buffer indices wrong | Vérifier `BufIdx_*` avec `SDI_Diagnostic` |
| Broker UTC offset wrong | `BrokerUTCOffsetHours` = offset broker→UTC |
| SDI version changed | Re-run `SDI_Diagnostic` après update DLL |

### 5. `NotImplementedError: add_signal_handler`
**Error**: `NotImplementedError` sur `loop.add_signal_handler`

**Fix**: Déjà corrigé dans bridge v10.0.0 (check `sys.platform != "win32"`)

### 6. `SyntaxError: \P` in docstring
**Error**: `SyntaxWarning: "\P" is an invalid escape sequence`

**Fix**: Utiliser raw strings pour chemins Windows:
```python
# Mauvais
path = "D:\Projet\V10\data\v10.db"

# Bon
path = r"D:\Projet\V10\data\v10.db"
# ou
path = "D:\Projet\V10\data\v10.db"
```

### 7. EA Compilation Errors
**Common Errors**:

| Error | Fix |
|-------|-----|
| `'ENUM_MODE' - undeclared` | Vérifier `enum ENUM_MODE` déclaré avant `input` |
| `'MakeSockAddr0' - undeclared` | Fonction définie avant utilisation |
| `'RING_SIZE' - undeclared` | `#define RING_SIZE 500` en haut du fichier |
| `'GetTickCount64Safe' - undeclared` | Fonction déclarée à la fin |

---

## 🔍 Diagnostic Procedures

### 1. Verify Bridge is Running
```bash
# Check port
netstat -ano | findstr 31685
# Should show LISTENING

# Check ZeroMQ
netstat -ano | findstr 5555
```

### 2. Test Bridge Connection
```python
import socket
s = socket.socket()
s.settimeout(2)
result = s.connect_ex(('127.0.0.1', 31685))
s.close()
print("OPEN" if result == 0 else "CLOSED")
```

### 3. Test ZeroMQ
```python
import zmq
ctx = zmq.Context()
sub = ctx.socket(zmq.SUB)
sub.setsockopt_string(zmq.SUBSCRIBE, "")
sub.connect("tcp://127.0.0.1:5555")
sub.setsockopt(zmq.RCVTIMEO, 3000)
try:
    topic, msg = sub.recv_multipart(flags=zmq.NOBLOCK)
    print(f"OK: {topic.decode()}")
except zmq.Again:
    print("Connected, no messages yet")
except Exception as e:
    print(f"ERROR: {e}")
```

### 4. Check Database Freshness
```bash
python scripts/v10_health_check.py
```

### 5. Verify SDI Buffer Order
1. Attach `SDI_Diagnostic.mq4` to chart with SDI
2. Check Experts log:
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
3. Match EA `BufIdx_*` parameters

---

## 📊 Log Analysis

### Bridge Logs
```
15:30:00 | INFO | ZeroMQ PUB bound on port 5555
15:30:00 | INFO | V10 Bridge listening on 127.0.0.1:31685
15:30:00 | INFO | Fatman: v2.0.0 | 8 TFs x 8 currencies
15:30:05 | INFO | EA connected: 127.0.0.1:54321
15:30:05 | INFO | EA connected: 127.0.0.1:54322
... (x8)
15:30:30 | STATS | Up: 30s | Msgs: 4800 | Forming: 2800 | Closed: 48 | Ticks: 1952 | Queue: 0 | Errors: 0 | EAs: 8
```

**Healthy Indicators**:
- `EAs: 8` = all connected
- `Errors: 0` = no parse/socket errors
- `Queue: 0` = disk queue draining normally
- `Msgs` increasing steadily

### EA Logs (Experts Tab)
```
[V10 EA] Init | Symbol=GBPUSD TF=M15 Mode=MODE_CLOSED Port=127.0.0.1:31685
[V10 EA REPLAY] Start | GBPUSD M15 bars=600
[V10 EA REPLAY] ... 100/600
[V10 EA REPLAY] Done | 600 snapshots sent
[V10 EA] Sent | GBPUSD M15 shift=1 bar=2026-11-28 15:30:00
```

### Monitor Output
```
[15:30:10] FORMING M15 | USD=65.2 EUR=34.1 GBP=58.7 | warmup=True
[15:30:10] CLOSED  H1  | USD=62.1 EUR=35.2 GBP=55.3 | regime=TREND_UP
[15:30:10] TICKS   M1  | USD=64.8 EUR=33.9 GBP=59.1
```

---

## 🛠️ Advanced Debugging

### 1. Enable EA Debug Print
EA Input: `DebugPrint = true`
→ Check Experts tab for detailed TCP send/receive logs

### 2. Bridge Debug Mode
```python
# In bridge config
logging.basicConfig(level=logging.DEBUG)
```
→ Shows every TCP message, DB insert, ZeroMQ publish

### 3. Database Inspection
```bash
# Count bars per TF
sqlite3 data/v10_closed.db "SELECT 'M15' as tf, COUNT(*) FROM closed_m15 UNION ALL SELECT 'H1', COUNT(*) FROM closed_h1;"

# Check last bars
sqlite3 data/v10_closed.db "SELECT MAX(bar_time), datetime(MAX(bar_time), 'unixepoch') FROM closed_m15;"

# Check gaps
sqlite3 data/v10_closed.db "
SELECT tf, COUNT(*) as gaps 
FROM (
  SELECT 'M15' as tf, bar_time - LAG(bar_time) OVER (ORDER BY bar_time) as diff
  FROM closed_m15
) WHERE diff > 900 GROUP BY tf;
"
```

### 4. ZeroMQ Message Dump
```python
import zmq, json
ctx = zmq.Context()
sub = ctx.socket(zmq.SUB)
sub.connect("tcp://127.0.0.1:5555")
sub.setsockopt_string(zmq.SUBSCRIBE, "")
while True:
    topic, msg = sub.recv_multipart()
    print(f"{topic.decode()}: {json.loads(msg.decode())}")
```

---

## 📋 Common Configuration Mistakes

| Mistake | Symptom | Fix |
|---------|---------|-----|
| `BrokerUTCOffsetHours = 0` | Forces décalées de 3h | Mettre offset broker réel (3 ou 2) |
| `Mode = MODE_CLOSED` sur M1 | Pas de forming bars | M1 = `MODE_FORMING` ou `MODE_TICK` |
| `BufIdx_*` décalés | Forces mélangées | Re-run `SDI_Diagnostic` |
| `ReplayOnInit = false` | Warmup jamais complet | `ReplayOnInit = true`, `ReplayBars = 600` |
| `IncludeOHLC = false` | DB champs OHLC = 0 | Mettre `true` |
| `BridgePort` mismatch | EA ne connecte pas | EA = Bridge config = 31685 |

---

## 📞 Escalation

### When to Rollback to V9
```bash
# 1. Stop V10 Bridge
pkill -f "v10_bridge.py"

# 2. Close V10 EAs on MT4

# 3. Restart V9 system
# - 3 MT4 terminals with V9 EAs
# - V9 capture_server on port 31685
```

### Logs to Collect for Support
```bash
# Bridge logs (last 100 lines)
tail -100 bridge.log

# EA logs (Experts tab export)
# MT4 → Experts → Right-click → Save as...

# Monitor output
# Copy terminal buffer

# Health check output
python scripts/v10_health_check.py > health_check_$(date +%Y%m%d_%H%M%S).txt
```

---

## 📚 Related Documents

- **System Overview**: `docs/V10/V10_SYSTEM_OVERVIEW.md`
- **Deployment Guide**: `docs/V10/V10_DEPLOYMENT_GUIDE.md`
- **EA Config Reference**: `docs/V10/V10_EA_CONFIG.md`
- **Architecture**: `AGENTS.md`, `SOUL.md`

---

*Troubleshooting Guide v10.0.0 — Keep this handy during deployment*
