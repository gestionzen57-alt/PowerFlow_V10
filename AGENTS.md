# AGENTS.md — PowerFlow V10 (ZCode workspace)

**Racine projet** : `D:\Projet\V10` (ne jamais confondre avec V8/V9).
**Utilisateur non-codeur** : réponses courtes, diff synthétique, zéro mur de texte.

## Fichiers vitaux (carte directe)
| Composant | Chemin |
|---|---|
| EA MT4 | `ea/V10_EA.mq4` (+ `ea/V10_EA.ex4` via MetaEditor F7) |
| Bridge TCP/ZMQ/SQLite | `core/v10/v10_bridge_v11.py` (TCP 31685, ZMQ PUB 5555) |
| Cortex Live | `core/v10/v10_cortex_live.py` (`V10_CORTEX_OBSERVE_ONLY=1`) |
| Health Check | `scripts/v10_health_check.py` |
| Bases live SQLite | `data/v10_forming.db`, `data/v10_closed.db`, `data/v10_ticks_m1.db` |
| Exports replay | `exports/replay/` |

## 6 Invariants absolus
1. **IDENTITÉ TF** : chaque timeframe (M1..W1) garde ses forces SDI TCSWL 600+ strictement isolées, zéro agrégation inter-TF.
2. **Lecture seule SQLite live** : tout script d'audit/replay DOIT ouvrir `data/*.db` via `sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)` et ne JAMAIS écrire dans `data/`.
3. **Tests isolés** : tout test pytest DOIT utiliser `tmp_path` pour ses bases SQLite (interdiction absolue d'écrire dans `D:\Projet\V10\data\`).
4. **Windows PowerShell** : toujours lancer Python/pytest avec `$env:PYTHONUTF8="1"`.
5. **Garde-fou Git** : ZCode édite et teste localement SANS JAMAIS exécuter `git commit`, `git push`, `git reset` ou `git merge` (Codex est l'unique gardien de `main`).
6. **Anti-Usine à Gaz** : modifier uniquement les fichiers listés dans la consigne, zéro dépendance lourde ajoutée.