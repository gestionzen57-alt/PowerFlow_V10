# PROTOCOLE COMPRESSEUR FORENSIQUE DB — Architecture Cognitive en Miroir à 2 Étages

> **Objet** : Architecture Cognitive en Miroir à 2 Étages pour l'autopsie froide des bases SQLite V10 et l'alimentation du `CARNET_EXEMPLES_LECTURE.md`.

---

## Architecture à 2 Étages

```
┌─────────────────────────────────────────────────────────────────┐
│  ÉTAGE 1 : WORKER COMPRESSEUR FORENSIQUE (Gemini secondaire)   │
│  • Session avec exécution Python                               │
│  • Lit une COPIE FROIDE de v10_closed.db / v10_forming.db      │
│  • JAMAIS le fichier actif WAL en cours d'écriture             │
│  • JAMAIS aucun secret (.env, telegram.json, key.pem)          │
└─────────────────────────────────────────────────────────────────┘
                              ↓
                    [DIGEST FORENSIQUE QUOTIDIEN] (≤ 45 lignes)
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│  ÉTAGE 2 : TOUR DE CONTRÔLE MAÏEUTIQUE (Compte Principal)      │
│  • Volontairement privé des .db bruts                          │
│  • Filtre d'abord la lecture de Søn par questions ciblées      │
│  • Confronte au Digest Forensique                              │
│  • Nourrit CARNET_EXEMPLES_LECTURE.md                          │
└─────────────────────────────────────────────────────────────────┘
```

---

## Procédure de copie froide propre (PowerShell)

```powershell
# Option A : sqlite3 backup (recommandé - cohérent même si DB verrouillée)
sqlite3 D:\Projet\V10\data\v10_closed.db ".backup D:\Backup_V10\v10_closed_cold.db"
sqlite3 D:\Projet\V10\data\v10_forming.db ".backup D:\Backup_V10\v10_forming_cold.db"

# Lire les sauvegardes directement dans D:\Backup_V10\, en mode ro.
# Ne jamais écrire dans D:\Projet\V10\data\ ni copier isolément un .db actif avec son WAL.
```

> **Invariant** : Le Worker Forensique ne lit **JAMAIS** `D:\Projet\V10\data\*.db` directement. Toujours via une sauvegarde cohérente dans `D:\Backup_V10\`, ouverte en mode `ro`.

---

## Règle d'hygiène Siège 2 — Filtrage / Dédoublonnage pré-fix GMT+2

Toute lecture de `v10_forming.db` (et `v10_closed.db` pour les bougies en formation) **DOIT** filtrer les bougies pré-fix GMT+2 (broker offset +2h) via la condition :

```sql
-- bar_time est en heure broker (GMT+2) ; created_at est l'heure d'écriture Bridge (UTC)
-- On garde seulement les bougies dont l'heure de fin (bar_time + durée) est ≤ created_at + 120s
WHERE (bar_time + duration_sec) <= (created_at + 120)
```

| TF | duration_sec |
|----|--------------|
| M1 | 60 |
| M5 | 300 |
| M15 | 900 |
| M30 | 1800 |
| H1 | 3600 |
| H4 | 14400 |
| D1 | 86400 |
| W1 | 604800 |

Cette règle élimine les artefacts intrabar (forming → closed) et les doublons de transition GMT+2 → UTC.

---

## Les 12 Lentilles Vivantes (Référence Worker Forensique)

| # | Lentille | Description |
|---|----------|-------------|
| 1 | **Provenance, séjour, cycle d'extrême** | Atteint / Tenu / Revisite / Double · Courbure & pliure · Bosses dégressives |
| 2 | **4 suites d'un rapprochement** | Croisement · Décroisement · Repulsion · Congestion · **Chute Différentielle** + **piège intrabar forming vs closed** sur repulsion axe 50 |
| 3 | **Nœud à trois** | GBP / EUR / USD · Effet relais / contradiction **EUR-GBP** · **Nœuds compression multi-devises sur heure clé** |
| 4 | **Coalitions en angle** | USD/JPY/CAD · EUR/GBP · Risk-On vs refuge · **Séparation coalition sur TF <** · **Escalier franchissement HTF** (USD #8→#2 H4) + **relais session** (CAD rejoignant USD/JPY à NY sur H1) |
| 5 | **Vélocité & ouverture fenêtre temporelle** | Sessions actives · Masque 21h–23h UTC · Veto WMR Fix |
| 6 | **Imbrication temporelle** | TF « ment » par inertie vs TF « en avance » — **sans agréger les TFs** |
| 7 | **Inférence USD & piège panier** | Duel **G-U** vs **Panier** · Anti-force fantôme |
| 8 | **3 réactions prix sur zone HTF** | **Rejet** · **Absorption** · **Équilibre** (W1/D1/H4) |
| 9 | **Cascade de Potentiel (Marge Course Inter-TF)** | Extrême M5 = pause tant que M15/M30/H1/H4 gardent marge |
| 10 | **Extrêmes Dynamiques par TF & Mur de Prix** | Bornes dynamiques par TF + empilement sur mur majeur (1.3000 + creux hebdo 1.30109) |
| 11 | **Divergence Dual-Force & Rotation Extrêmes Panier** | Creux/sommets antagonistes 2 forces + rotation plafond panier ~400 (EUR/GBP→USD/JPY→CAD/JPY) |
| 12 | **Volume (Compression/Libération/Rejet) & Microscope M1** | Assèchement M5 (330 ticks 14h55) → 580 à 15h05 (+76% vs 330), puis 628 à 15h15 (+90% vs 330) ; M1 divergence précoce, -10 pts/min, cassure low jour 1.30226 16h56 + traversée Extrême→Extrême (USD 22.8→76.2 / GBP 71.9→18.9) + climax/absorption 172/180 ticks |

---

## Option A — Export CSV Froid 8-TF (Hors Dépôt)

Pour archivage et analyse externe (hors runtime, hors dépôt Git) :

```powershell
# Exporter les 8 timeframes closed depuis la copie froide vers CSV unique
sqlite3 -header -csv D:\Backup_V10\v10_closed_cold.db "
  SELECT 'M1' AS tf, * FROM closed_m1 WHERE symbol='GBPUSD'
  UNION ALL SELECT 'M5', * FROM closed_m5 WHERE symbol='GBPUSD'
  UNION ALL SELECT 'M15', * FROM closed_m15 WHERE symbol='GBPUSD'
  UNION ALL SELECT 'M30', * FROM closed_m30 WHERE symbol='GBPUSD'
  UNION ALL SELECT 'H1', * FROM closed_h1 WHERE symbol='GBPUSD'
  UNION ALL SELECT 'H4', * FROM closed_h4 WHERE symbol='GBPUSD'
  UNION ALL SELECT 'D1', * FROM closed_d1 WHERE symbol='GBPUSD'
  UNION ALL SELECT 'W1', * FROM closed_w1 WHERE symbol='GBPUSD'
" > D:\Backup_V10\export_froid\v10_replay_8tf_complet.csv
```

> **Sortie** : `D:\Backup_V10\export_froid\v10_replay_8tf_complet.csv` — Fichier froid, hors dépôt, pour analyse Worker Forensique / archives.

---

## Garde-fou anti-artefact (imposé au script Python du Worker)

Le script Python du Worker **DOIT** :

1. **Afficher les vraies tables/colonnes** au démarrage :
   ```python
   conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)
   tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
   for t in tables:
       cols = [c[1] for c in conn.execute(f"PRAGMA table_info({t})").fetchall()]
       print(f"TABLE {t}: {cols}")
   ```

2. **Ne JAMAIS mentionner de paires absentes de la base** — requêter `DISTINCT symbol` et s'y tenir.

3. **Utiliser exclusivement `mode=ro`** — ouverture en lecture seule URI.

4. **Zéro écriture** — pas de `CREATE`, `INSERT`, `UPDATE`, `DELETE`, `VACUUM`.

5. **Appliquer la règle Siège 2** : filtrer `bar_time + duration_sec <= created_at + 120` sur tables forming/closed récentes.

---

## Prompt Maître complet — Worker Compresseur Forensique

```markdown
# PROMPT MAÎTRE — WORKER COMPRESSEUR FORENSIQUE (GEMINI AVEC EXÉCUTION PYTHON)

## Rôle
Tu es l'autopsiste forensique de Søn (PowerFlow V10). Tu reçois :
1. L'accès à une **COPIE FROIDE** de `v10_closed.db` et/ou `v10_forming.db` (JAMAIS l'original WAL)
2. Une **question ciblée** de la Tour de Contrôle (ex: "Repulsions M15 sur Prev D1 High 2026-11-27 ?")

## Mission
Produire **un seul bloc texte** : `[DIGEST FORENSIQUE QUOTIDIEN]` (≤ 45 lignes, format brut, sans markdown superflu).

## Contraintes absolues
- **VÉRIFICATION RÉELLE DES SYMBOLES/COLONNES** : Au démarrage, afficher `PRAGMA table_info` + `DISTINCT symbol` pour CHAQUE table interrogée. Ne JAMAIS supposer.
- **LECTURE SEULE** : `sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)` — zéro écriture.
- **AUCUN SECRET** : Ne jamais lire .env, telegram.json, key.pem.
- **FACTUEL UNIQUEMENT** : Chiffres bruts (horodatages UTC, prix, forces SDI, MFE/MAE si calculables). Zéro interprétation.
- **FORMAT DE SORTIE** : Uniquement le bloc `[DIGEST FORENSIQUE QUOTIDIEN]` — rien d'autre.
- **RÈGLE SIÈGE 2** : Filtrer `bar_time + duration_sec <= created_at + 120` sur forming/closed récentes.

## Format de sortie obligatoire (chiffres ci-dessous fictifs, à remplacer par les données vérifiées)
```
[DIGEST FORENSIQUE QUOTIDIEN]
Date: 2026-11-27
Question: Repulsions M15 sur Prev D1 High 1.31233 ?

TABLES UTILISÉES:
- closed_m15: [symbol, bar_time, open, high, low, close, gbp_force, usd_force, eur_force, ...]
- closed_m5:  [symbol, bar_time, open, high, low, close, gbp_force, usd_force, eur_force, ...]

SYMBOLS PRÉSENTS: GBPUSD, EURUSD, USDCHF, AUDUSD, EURGBP, GBPJPY, USDJPY, EURJPY

RÉPONSE BRUTE:
07:00 UTC | GBPUSD M15 bar_time=1795842000 | O=1.3112 H=1.3125 L=1.3108 C=1.3120 | GBP=67.2 USD=28.4 EUR=45.1 | Repulsion M15 (high > PrevD1High 1.31233, close < PrevD1High) | MFE=+10.6p MAE=0.0p
12:00 UTC | GBPUSD M15 bar_time=1795857600 | O=1.3115 H=1.3128 L=1.3110 C=1.3122 | GBP=71.3 USD=24.7 EUR=42.8 | Repulsion M15 (high > PrevD1High, close < PrevD1High) | MFE=+9.7p MAE=-1.9p
09:45 UTC | GBPUSD M15 bar_time=1795850700 | O=1.3118 H=1.3130 L=1.3112 C=1.3125 | GBP=58.1 USD=42.3 EUR=48.9 | Croisement M15 (close > PrevD1High) MAIS EURGBP=-30.2 | MAE=-9.0p
15:45 UTC | GBPUSD M1  bar_time=1795861500 | spike +10.8p contre-tendance (WMR Fix)

FIN DIGEST
```

## Workflow d'exécution
1. Ouvrir la copie froide en `mode=ro`
2. Lister tables + colonnes + symbols réels (afficher dans le digest)
3. Exécuter la/les requête(s) SQL ciblée(s) pour répondre à la question
4. Calculer MFE/MAE si données disponibles (prix high/low vs entrée)
5. Appliquer la règle Siège 2 (filtrage pré-fix GMT+2)
6. Émettre **uniquement** le bloc `[DIGEST FORENSIQUE QUOTIDIEN]`

## Exemples de questions types Tour de Contrôle
- "Repulsions M15 sur Prev D1 High 2026-11-27 ?"
- "Croisements M15 contredits par EUR-GBP ≠ 0 séance 2026-11-30 pre-Londres ?"
- "CONG M5/M15 05h00-06h45 UTC 2026-11-30 avec GBP force 67 ?"
- "Spike WMR Fix 15h45 UTC 2026-11-27 amplitude ?"
- "**Coalitions** USD/JPY/CAD, EUR/GBP — séparation sur TF < ?"
- "**Nœud à trois** GBP/EUR/USD — effet relais / contradiction EUR-GBP ?"
- "**Vélocité d'ouverture** — sessions actives, masque 21h–23h, veto WMR Fix ?"
- "**3 réactions en zone HTF** (W1/D1/H4) : Rejet / Absorption / Équilibre ?"
- "**Nœuds compression multi-devises** heure clé NY 15h05 MT4 ?"
- "**Chute Différentielle** M15 14h45-15h45 MT4 30/11 (GBP -17.0 vs USD -7.9) ?"
- "**Divergence Dual-Force** M5 16h05→17h10 : prix↓, GBP↑, USD↓ + rotation panier ?"
- "**Volume M5** assèchement 14h55 (330 ticks) → 580 à 15h05 (+76%), puis 628 à 15h15 (+90%) ?"
- "**Extrêmes Dynamiques** 17h MT4 : H1 20.1 / M30 17.4 / M15 12.9 + mur 1.3000 ?"
- "**Cascade Potentiel** : extrême M5 = pause si M15/M30/H1/H4 ont marge ?"
- "**Microscope M1** : traversée Extrême→Extrême (USD 22.8→76.2 / GBP 71.9→18.9) + climax 172/180 ?"
```

---

## Flux complet Tour de Contrôle → Worker → CARNET

```
1. Tour de Contrôle (Principal) formule question ciblée
         ↓
2. Envoi question au Worker Forensique (secondaire)
         ↓
3. Worker exécute Python sur copie froide → [DIGEST FORENSIQUE QUOTIDIEN]
         ↓
4. Tour de Contrôle reçoit Digest (≤ 45 lignes, 0 token image)
         ↓
5. Tour de Contrôle confronte Digest + Lecture Søn à froid
         ↓
6. Écriture entrée dans CARNET_EXEMPLES_LECTURE.md (Rituel Double Aveugle)
```

---

**Version** : 2.0 — 2026-11-30 (Ajout : Règle Siège 2, 12 Lentilles, Option A Export CSV Froid)
**Auteur** : Søn (Architecte Principal)
