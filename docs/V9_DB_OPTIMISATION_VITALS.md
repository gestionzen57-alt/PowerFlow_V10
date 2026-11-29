# V9 DB Optimisation Vitals — Croissance & Stabilité Long-Terme

> Créé le 2026-08-15 par Hermes Agent
> Suite à l'audit complet de v9_forces.db (3.37 GB → 1.74 GB après purge)
> Document de référence pour V10 — comment la DB grandit et comment la contenir

---

## 1. Taille actuelle et projection SANS optimisation

### État après purge (2026-08-15)
- **Taille**: 1.74 GB
- **Période de données**: 40 jours (2026-07-05 → 2026-08-14)
- **Croissance observée**: 44.4 MB/jour (toutes tables confondues)

### Projection linéaire SANS intervention
| Horizon | Croissance | Taille totale | Transférabilité |
|---|---|---|---|
| +1 mois | +1.3 GB | 3.0 GB | Limite pour clé USB |
| +3 mois | +3.9 GB | 5.6 GB | Nécessite disque externe |
| +6 mois | +7.8 GB | 9.5 GB | Problématique |
| +1 an | +15.8 GB | 17.6 GB | Explosé — comme l'ancienne |

### Scénario catastrophe (V9 redémarre sans optimisation)
Si le pipeline V9 redémarre et remplit `contexte_complet_json` pour TOUTES les
decisions (comme avant la purge):
- decisions + contexte: 581 MB/jour
- principle_evaluations: 623k rows/jour = 282 GB/an
- **TOTAL: 223 GB/an** — c'est exactement ce qui a fait exploser l'ancienne DB

---

## 2. Pourquoi l'ancienne DB a explosé (36 GB)

### Causes racines identifiées

1. **principle_evaluations** (24.8M rows, ~32 GB)
   - Chaque forces_snapshot déclenchait ~75 evaluations de principes
   - 8,311 snapshots/jour × 75 = 623,325 evaluations/jour
   - Aucune purge automatique, aucune rotation
   - **Cette table a été droppée à la reconstruction** — ne pas recréer sans plan

2. **decisions.contexte_complet_json** (1.6 GB dans la nouvelle DB, 32 GB dans l'ancienne)
   - Chaque decision stocke un JSON zlib de ~130 KB décompressé
   - 86.6% des decisions sont "aucune_action" avec confiance=0 → contexte inutile
   - Le code `decision_logger.py:534` compresse et stocke SYSTÉMATIQUEMENT
   - Aucune condition pour skip le stockage du contexte

3. **Aucune rotation/purge automatique**
   - Aucun cron, aucun script de purge régulière
   - Les tables de logs (agent_telemetry, probe_events) grandissaient sans limite
   - Aucun mécanisme d'archive ou de partition

4. **Indexes surdimensionnés**
   - 6 indexes sur regime/zone (178 MB) dont 3 redondants
   - Indexes sur des colonnes à faible cardinalité (regime_type: 6 valeurs)

---

## 3. Optimisations VITALES (à implémenter avant redémarrage V9)

### VITAL 1 — Ne pas stocker contexte_complet_json pour les decisions inutiles
**Fichier**: `core/v9/decision_logger.py:534`
**Problème**: `_compress_json(decision["contexte_complet"])` est appelé pour TOUTES les decisions
**Impact**: 581 MB/jour → 1.5 MB/jour (économie 99.7%)
**Solution**:
```python
# Avant (ligne 534):
"contexte_complet_json": _compress_json(decision["contexte_complet"]),

# Après:
# V10 optimisation: ne stocker le contexte que pour les decisions directionnelles
_contexte = decision["contexte_complet"] if decision.get("action") != "aucune_action" else None
"contexte_complet_json": _compress_json(_contexte) if _contexte else None,
```
**Gain**: -579 MB/jour = -207 GB/an
**Risque**: AUCUN — les decisions "aucune_action" sont purgées de toute façon

### VITAL 2 — Ne JAMAIS recréer principle_evaluations
**Fichier**: `core/v9/signal_generator.py` (génère les evaluations)
**Problème**: Chaque snapshot génère ~75 evaluations stockées en DB
**Impact**: 623k rows/jour = 282 GB/an
**Solution**: Les evaluations doivent être calculées à la volée (in-memory) et
stockées UNIQUEMENT dans le `contexte_complet_json` des decisions directionnelles
(pour replay). Ne JAMAIS les insérer dans une table dédiée.
**Gain**: -282 GB/an
**Risque**: AUCUN — les evaluations sont déjà dans le contexte_complet_json

### VITAL 3 — Purge automatique des logs (rotation 30 jours)
**Tables concernées**: agent_telemetry, probe_events (déjà droppées mais à recréer proprement)
**Problème**: Les logs grandissent sans limite
**Solution**: Ajouter un cron de purge mensuelle:
```sql
DELETE FROM agent_telemetry WHERE ts < datetime('now', '-30 days');
DELETE FROM probe_events WHERE ts < datetime('now', '-30 days');
```
**Gain**: borne la taille des logs à ~30 jours de données
**Fréquence**: mensuelle

### VITAL 4 — WAL checkpoint régulier
**Problème**: En WAL mode, le fichier -wal peut grandir indéfiniment
**Solution**: Ajouter `PRAGMA wal_checkpoint(TRUNCATE)` après chaque batch d'écriture
dans le capture_server, ou via un cron hebdomadaire
**Fichier**: `core/v9/capture_server.py` — ajouter après commit:
```python
conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
```

---

## 4. Optimisations IMPORTANTES (pour stabilité long-terme)

### IMPORTANT 1 — Filtrer regime_snapshots NEUTRE (91% des rows)
**Fichier**: `core/v9/regime_db.py` (ou l'orchestrator qui appelle l'insert)
**Problème**: 777,235 / 908,224 rows = 86% sont NEUTRE (bruit sans valeur)
**Impact**: 4.69 MB/jour → 0.7 MB/jour (économie 85%)
**Solution**: Ne pas insérer de row quand `regime_type == 'NEUTRE'` ET
`cassure_type IS NULL` ET `mean_reversion_zone == 0` (NEUTRE pur sans signal)
```python
# Dans le code qui insère regime_snapshots:
if regime_type == "NEUTRE" and cassure_type is None and not mean_reversion_zone:
    return  # Skip — NEUTRE pur, pas de valeur informationnelle
```
**Gain**: -4 MB/jour = -1.4 GB/an
**Risque**: FAIBLE — NEUTRE est déjà filtré dans `REGIMES_INADEQUATS` (config.py:471)

### IMPORTANT 2 — Filtrer zone_diagnostics NEUTRAL (42% des rows)
**Fichier**: `core/v9/zone_db.py` (ou l'orchestrator)
**Problème**: 381,049 / 906,504 rows = 42% sont NEUTRAL (state==NEUTRAL ET
tension_score==0 ET absorption_factor==0)
**Impact**: 5.41 MB/jour → 3.1 MB/jour (économie 43%)
**Solution**: Ne pas insérer quand `state == 'NEUTRAL'` ET `tension_score == 0`
ET `absorption_factor == 0` (zone neutre sans tension)
**Gain**: -2.3 MB/jour = -0.8 GB/an
**Risque**: FAIBLE — les zones neutres sans tension n'ont pas de valeur prédictive

### IMPORTANT 3 — Exploitability: ne pas stocker replay_cas_compares_json
**Fichier**: `core/v9/exploitability_db.py:52`
**Problème**: `replay_cas_compares_json` stocke 50 cas comparés en JSON = ~5 KB/row
**Impact**: ~2 MB/jour → ~0.3 MB/jour
**Solution**: Mettre à NULL ou stocker seulement le count + synthese:
```python
# Ne pas stocker le détail des 50 cas, seulement la synthèse
"replay_cas_compares_json": None,  # v10 opt: trop gros, synthese suffit
```
**Gain**: -1.7 MB/jour = -0.6 GB/an
**Risque**: MOYEN — perte du détail des cas comparés pour replay debug
Mitigation: les cas sont référencés par behavior_id, retrouvables dans behaviors

### IMPORTANT 4 — Scenes: externaliser les JSON lourds
**Problème**: scenes contient 7 colonnes JSON qui font 324 MB pour 40 jours
**Impact**: 8.1 MB/jour → potentiellement 2 MB/jour
**Solution (long-terme)**: Créer des tables normalisées:
- `scene_coalitions` (scene_id, devises, intensite, leader, rotation)
- `scene_cinematique` (scene_id, angle, courbure, pente, acceleration)
- `scene_risk` (scene_id, risk_on, risk_off, blocs)

**Alternative (court-terme)**: Compresser les JSON avec zlib comme contexte_complet_json:
```python
# Dans scene_db.py:
"coalitions_json": _compress_json(coalitions),
"antagonismes_json": _compress_json(antagonismes),
```
**Gain**: -6 MB/jour = -2.2 GB/an (avec compression)
**Risque**: MODÉRÉ — nécessite décompression à la lecture

### IMPORTANT 5 — Indexes: audit régulier
**Problème**: 33 indexes = 231 MB = 13% de la DB
**Solution**: Ne créer d'indexes que sur les colonnes:
- Haute cardinalité (snapshot_id, timestamp, symbol)
- Utilisées dans des WHERE/JOIN fréquents
- Éviter les indexes sur des colonnes à <10 valeurs distinctes

**Indexes à ne PAS recréer** (déjà droppés):
- idx_regime_snapshot_currency (37.5 MB) — redondant avec composite
- idx_regime_type (13.6 MB) — 6 valeurs seulement
- idx_zone_diagnostic_currency (37.4 MB) — redondant avec composite

---

## 5. Taille cible AVEC optimisations

### Croissance optimisée par composant
| Composant | Sans opt (MB/jour) | Avec opt (MB/jour) | Économie |
|---|---|---|---|
| forces_snapshots | 2.72 | 2.72 | 0% (vital, inchangé) |
| decisions (sans contexte inutile) | 6.65 | 1.50 | 77% |
| signals | 2.20 | 2.20 | 0% (inchangé) |
| behaviors | 1.94 | 1.94 | 0% (inchangé) |
| scenes (JSON compressé) | 8.10 | 2.00 | 75% |
| windows | 0.58 | 0.58 | 0% (inchangé) |
| regime_snapshots (filtré NEUTRE) | 4.69 | 0.70 | 85% |
| zone_diagnostics (filtré NEUTRAL) | 5.41 | 3.10 | 43% |
| exploitability (sans replay_json) | 2.23 | 0.50 | 78% |
| mtf_confirmations | 0.62 | 0.62 | 0% (inchangé) |
| paper_trades | 0.01 | 0.01 | 0% |
| indexes | 5.78 | 3.50 | 40% |
| **TOTAL** | **44.4** | **20.85** | **53%** |

### Projections optimisées
| Horizon | Croissance | Taille totale | Transférabilité |
|---|---|---|---|
| +1 mois | +625 MB | 2.4 GB | OK pour clé USB |
| +3 mois | +1.9 GB | 3.6 GB | OK |
| +6 mois | +3.8 GB | 5.5 GB | OK avec compression |
| +1 an | +7.4 GB | 9.1 GB | Gérable |

### Comparaison
- Sans optimisation: 15.8 GB/an (explose comme l'ancienne)
- Avec optimisations: 7.4 GB/an (gérable, transférable)
- Scénario catastrophe (V9 + principle_eval): 223 GB/an (à BANNIR)

---

## 6. Checklist avant redémarrage V9

Si V9 doit redémarrer un jour, APPLIQUER CES PATCHS AVANT:

```
□ VITAL 1: Patcher decision_logger.py:534 — skip contexte pour aucune_action
□ VITAL 2: Désactiver l'insert dans principle_evaluations (if table recréée)
□ VITAL 3: Configurer cron purge mensuelle (agent_telemetry, probe_events)
□ VITAL 4: Ajouter wal_checkpoint(TRUNCATE) dans capture_server
□ IMPORTANT 1: Filtrer regime NEUTRE pur à l'insert
□ IMPORTANT 2: Filtrer zone NEUTRAL sans tension à l'insert
□ IMPORTANT 3: NULL replay_cas_compares_json dans exploitability
□ IMPORTANT 4: Compresser scenes JSON avec zlib
□ IMPORTANT 5: Ne pas recréer les 3 indexes redondants droppés
```

---

## 7. Surveillance (monitoring)

### Seuils d'alerte
| Seuil | Action |
|---|---|
| DB > 3 GB | Lancer VACUUM + vérifier croissance |
| DB > 5 GB | Lancer purge contexte_complet_json inutile |
| DB > 8 GB | Audit urgent — identifier la source de croissance |
| WAL > 500 MB | wal_checkpoint(TRUNCATE) immédiat |

### Commande de monitoring
```bash
# Taille DB + WAL
ls -lh data/v9_forces.db data/v9_forces.db-wal 2>/dev/null

# Top 5 tables par taille
python -c "
import sqlite3; conn=sqlite3.connect('data/v9_forces.db')
for r in conn.execute('''
  SELECT name, SUM(pgsize)/1024/1024 as mb FROM dbstat
  WHERE name IN (SELECT name FROM sqlite_master WHERE type=\"table\")
  GROUP BY name ORDER BY mb DESC LIMIT 5
'''): print(f'{r[0]:<40} {r[1]:>8.1f} MB')
"

# Croissance sur 24h (approx)
python -c "
import sqlite3; conn=sqlite3.connect('data/v9_forces.db')
r=conn.execute('SELECT COUNT(*) FROM forces_snapshots WHERE timestamp > datetime(\"now\",\"-1 day\")').fetchone()
print(f'forces_snapshots dernières 24h: {r[0]:,} rows')
"
```

### Cron recommandé (mensuel)
```bash
# Purge mensuelle des logs + VACUUM
python -c "
import sqlite3; conn=sqlite3.connect('data/v9_forces.db')
conn.execute('DELETE FROM agent_telemetry WHERE ts < datetime(\"now\",\"-30 days\")')
conn.execute('DELETE FROM probe_events WHERE ts < datetime(\"now\",\"-30 days\")')
conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
conn.commit()
"
```

---

## 8. Pour V10 spécifiquement

V10 lit la DB V9 mais n'écrit pas dedans (sauf v10_signals_clean, bayesian_priors).
Les optimisations ci-dessus concernent le pipeline V9 (capture_server + orchestrator).

### Ce que V10 doit faire:
1. **Recréer v10_signals_clean** — V10 l'utilise (13 fichiers) mais table absente
2. **Recréer bayesian_priors** — V10 l'utilise, recalculer depuis decisions résolues
3. **Créer sa propre DB** pour ses données (v10_cortex, v10_behaviors, etc.)
   au lieu de polluer v9_forces.db
4. **Lire scenes/zone/regime** (gisement inexploité — voir V9_DB_AUDIT_ZONES_INEXPLOITEES.md)

### V10 ne doit JAMAIS:
- Insérer dans forces_snapshots (table V9 read-only pour V10)
- Créer principle_evaluations (282 GB/an — banni)
- Stocker du contexte_complet_json pour des decisions inutiles

---

*Document généré par Hermes Agent — 2026-08-15*
*Basé sur: audit v9_forces.db (40 jours, 1.74 GB), analyse 519 fichiers .py V9+V10*
*Voir aussi: docs/V9_DB_AUDIT_ZONES_INEXPLOITEES.md (zones inexploitées pour V10)*