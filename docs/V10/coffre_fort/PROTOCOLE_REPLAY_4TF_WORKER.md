# PROTOCOLE REPLAY 3 OPTIQUES WORKER — PowerFlow V10

> **Évolution** : Projet 4-TF unique → **Projecteur 3 Optiques** (`--mode all|htf|intraday|scalp`)

---

## Architecture MT4 — 3 Terminaux Séparés (Inchangé)

| Terminal | Timeframes | Mode | DB Cible | Rôle |
|----------|------------|------|----------|------|
| **#1** | 8 TFs (M1..W1) | `MODE_CLOSED` | `v10_closed.db` | Barres clôturées uniquement — source de vérité |
| **#2** | 8 TFs (M1..W1) | `MODE_FORMING` + `EveryTick=true` | `v10_forming.db` | Visuel temps réel — forming bars + ticks affichage |
| **#3** | M1 uniquement | `MODE_TICK` | `v10_ticks_m1.db` | **Protège IDENTITÉ TF** — template `ticks_m1_template` + partitions quotidiennes |

> **Invariant** : Chaque terminal écrit dans sa DB dédiée. Zéro agrégation inter-TF. Terminal #3 isole le flux tick M1 pour éviter toute contamination des timeframes supérieurs.

---

## Projecteur 3 Optiques — Commande de Génération

```powershell
$env:PYTHONUTF8="1"

# Optique 1 : Macro (HTF) — W1/D1/H4
python scripts/v10_audit_sdi_and_replay.py --mode htf

# Optique 2 : Intraday — H1/M30/M15/M5 (ancien 4-TF)
python scripts/v10_audit_sdi_and_replay.py --mode intraday

# Optique 3 : Microscope Scalp — M15/M5/M1 (gâchette / replay sur zone HTF uniquement)
python scripts/v10_audit_sdi_and_replay.py --mode scalp

# Tout générer (défaut)
python scripts/v10_audit_sdi_and_replay.py --mode all
```

### Sorties (dans `exports/replay/`)

| Optique | Fichier PNG | Description |
|---------|-------------|-------------|
| **1. Macro (HTF)** | `replay_gbpusd_htf_latest.png` | W1/D1/H4 — forces GBP/USD/EUR, zones clés, structure long terme |
| **2. Intraday** | `replay_gbpusd_4tf_latest.png` | H1/M30/M15/M5 — planche 2×2 paysage, forces, congestion grisée, DGAP marqués |
| **3. Microscope Scalp** | `replay_gbpusd_scalp_latest.png` | M15/M5/M1 — **gâchette / replay sur zone HTF uniquement**, pas de ping-pong IA en live |

### Mini-fiche 8-TF + Niveaux Clés (commun aux 3 optiques)

- `audit_sdi_summary.txt` — Mini-fiche 8-TF + audit complet (boîte noire, anti-repaint, forming-closed gap, biais variance, dernières 20 bougies M15)
- **0 token image pour la Tour de Contrôle** — seul le texte transite

---

## Pont Multi-Comptes — Gemini Pro (Worker Visuel #2)

### Flux (inchangé)

```
Compte Principal (Architecte)
    → Envoi 2 fichiers légers (PNG + TXT) selon optique demandée
    → Compte Google Pro #2 (Worker Visuel)
    → Retour texte "[LIVRABLE POUR ARCHITECTE PRINCIPAL]"
    → Compte Principal (Tour de Contrôle)
```

### Règles Strictes

| Élément | Action |
|---------|--------|
| **Fichiers envoyés** | PNG selon optique (`htf`/`intraday`/`scalp`) + `audit_sdi_summary.txt` |
| **JAMAIS envoyés** | `.db` (SQLite), `.env`, `key.pem`, `telegram.json`, tout binaire/secret |
| **Coût Tour de Contrôle** | **0 token image** — seul le retour texte transite |
| **Format retour** | Bloc unique préfixé `[LIVRABLE POUR ARCHITECTE PRINCIPAL]` |

---

## Prompt Maître — Worker Visuel #2 (Gemini Pro) — Mis à jour 3 Optiques

```markdown
# PROMPT MAÎTRE — WORKER VISUEL #2 (GEMINI PRO) — 3 OPTIQUES

## Rôle
Tu es l'analyste visuel dédié de Søn (PowerFlow V10). Tu reçois :
1. Une planche PNG selon l'optique demandée :
   - **HTF** : `replay_gbpusd_htf_latest.png` (W1/D1/H4)
   - **Intraday** : `replay_gbpusd_4tf_latest.png` (H1/M30/M15/M5)
   - **Scalp** : `replay_gbpusd_scalp_latest.png` (M15/M5/M1 — gâchette sur zone HTF uniquement)
2. Une mini-fiche texte `audit_sdi_summary.txt` — états 8-TF, audit SDI TCSWL 600+, dernières 20 M15

## Mission
Produire **un seul bloc texte** (max 300 mots) structuré ainsi :

```
[LIVRABLE POUR ARCHITECTE PRINCIPAL]

### 1. ÉTAT SELON OPTIQUE
- OPTIQUE HTF (W1/D1/H4) : [GBP vs USD, Panier, Zones clés W1/D1, Structure]
- OPTIQUE INTRADAY (H1/M30/M15/M5) : [Alignement G-U, Preuve M15/M5, CONG/DGAP]
- OPTIQUE SCALP (M15/M5/M1) : [Zone HTF ancrée, Point de rencontre M15, Gâchette M5/M1]

### 2. ALIGNEMENT / DIVERGENCE CROSS-OPTIQUES
- [Convergence HTF → Intraday → Scalp ? Conflit ? Zone d'attente ?]

### 3. PIÈGES DÉTECTÉS (Règles Søn + CARNET_EXEMPLES_LECTURE.md)
- [Règle #1 violée ? Cas école pre-Londres ? Congestion M5/M15 ? Extreme sans preuve ? Repulsion vs Croisement ?]

### 4. SETUPS VALIDES (Si/Alors) — Par optique
- HTF : [Bias directionnel, zone clé à surveiller]
- Intraday : [Setup long/short : TF trigger, preuve M15/M5, zone entrée, SL/TP]
- Scalp : [Gâchette M5/M1 sur zone HTF ancrée, veto mental, pas de ping-pong]

### 5. VERDICT 30s (Filtre 4 Sas)
- SAS 1 Temps : [OK/KO - créneau]
- SAS 2 Orchestration : [OK/KO - GBP/USD/EUR]
- SAS 3 Piège H1/M30 + Preuve : [OK/KO - clôture M15/M5 recroisant]
- SAS 4 Bouclier Humain : [OK/KO - mental ≥7]
→ **DÉCISION : TRADE / ATTENTE / VETO**

### 6. NOTE ARCHITECTE
- [1 phrase : risque clé, point d'attention, ou confirmation edge]
```

## Contraintes (Renforcées)
- **Zéro hédging** — ton direct, factuel, sans "il semble que"
- **IDENTITÉ TF** — ne jamais mélanger H1 et M5 dans un même argument
- **Preuve clôturée** — M15/M5 doivent avoir *clôturé* dans le sens du flux
- **Référence** : `CHARTE_ET_OBJECTIFS.md` + `FICHE_MON_EDGE.md` + `CARNET_EXEMPLES_LECTURE.md`
- **SCALP** : Uniquement gâchette sur zone HTF ancrée (W1/D1/H4). **PAS de ping-pong IA en live.**
- **Sortie unique** : le bloc `[LIVRABLE POUR ARCHITECTE PRINCIPAL]` et rien d'autre
```

---

## Checklist Exécution Worker (mis à jour)

- [ ] Recevoir PNG (selon optique) + TXT
- [ ] Lire `CHARTE_ET_OBJECTIFS.md` + `FICHE_MON_EDGE.md` + `CARNET_EXEMPLES_LECTURE.md` (contexte ancré)
- [ ] Appliquer Prompt Maître → générer bloc unique
- [ ] Retourner **uniquement** le bloc `[LIVRABLE POUR ARCHITECTE PRINCIPAL]`
- [ ] Archiver PNG/TXT localement (7 jours max)

---

## Complément : Worker Forensique DB (Étape 2 du triptyque opératoire)

Voir `PROTOCOLE_COMPRESSEUR_FORENSIQUE_DB.md` pour l'architecture cognitive en miroir à 2 étages :
- **Worker Forensique DB** (autopsie froide sur copies froides) → `[DIGEST FORENSIQUE QUOTIDIEN]`
- **Tour de Contrôle Maïeutique** → confronte Digest + Lecture Søn → nourrit `CARNET_EXEMPLES_LECTURE.md`

---

**Version** : 2.0 — 2026-11-30 (Projecteur 3 Optiques + Worker Forensique)
**Auteur** : Søn (Architecte Principal)
