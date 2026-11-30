# PROTOCOLE REPLAY 4-TF WORKER — PowerFlow V10

---

## Architecture MT4 — 3 Terminaux Séparés

| Terminal | Timeframes | Mode | DB Cible | Rôle |
|----------|------------|------|----------|------|
| **#1** | 8 TFs (M1..W1) | `MODE_CLOSED` | `v10_closed.db` | Barres clôturées uniquement — source de vérité |
| **#2** | 8 TFs (M1..W1) | `MODE_FORMING` + `EveryTick=true` | `v10_forming.db` | Visuel temps réel — forming bars + ticks affichage |
| **#3** | M1 uniquement | `MODE_TICK` | `v10_ticks_m1.db` | **Protège IDENTITÉ TF** — template `ticks_m1_template` + partitions quotidiennes |

> **Invariant** : Chaque terminal écrit dans sa DB dédiée. Zéro agrégation inter-TF. Terminal #3 isole le flux tick M1 pour éviter toute contamination des timeframes supérieurs.

---

## Commande de Génération

```powershell
$env:PYTHONUTF8="1"
python scripts/v10_audit_sdi_and_replay.py
```

**Sorties** (dans `exports/replay/`) :
- `replay_gbpusd_4tf_latest.png` — Plance 2×2 (H1/M30/M15/M5) paysage, forces GBP/USD/EUR, congestion grisée, DGAP marqués
- `audit_sdi_summary.txt` — Mini-fiche 4-TF + audit complet (boîte noire, anti-repaint, forming-closed gap, biais variance, dernières 20 bougies M15)

---

## Pont Multi-Comptes — Gemini Pro (Worker Visuel #2)

### Flux
```
Compte Principal (Architecte)
    → Envoi 2 fichiers légers (PNG + TXT)
    → Compte Google Pro #2 (Worker Visuel)
    → Retour texte "[LIVRABLE POUR ARCHITECTE PRINCIPAL]"
    → Compte Principal (Tour de Contrôle)
```

### Règles Strictes
| Élément | Action |
|---------|--------|
| **Fichiers envoyés** | `replay_gbpusd_4tf_latest.png` + `audit_sdi_summary.txt` (taille variable) |
| **JAMAIS envoyés** | `.db` (SQLite), `.env`, `key.pem`, `telegram.json`, tout binaire/secret |
| **Coût Tour de Contrôle** | **0 token image** — seul le retour texte transite |
| **Format retour** | Bloc unique préfixé `[LIVRABLE POUR ARCHITECTE PRINCIPAL]` |

---

## Prompt Maître — Worker Visuel #2 (Gemini Pro)

```markdown
# PROMPT MAÎTRE — WORKER VISUEL #2 (GEMINI PRO)

## Rôle
Tu es l'analyste visuel dédié de Søn (PowerFlow V10). Tu reçois :
1. Une planche 4-TF PNG (H1/M30/M15/M5) — forces GBP/USD/EUR, close, congestion, DGAP
2. Une mini-fiche texte `audit_sdi_summary.txt` — états 4-TF, audit SDI TCSWL 600+, dernières 20 M15

## Mission
Produire **un seul bloc texte** (max 300 mots) structuré ainsi :

```
[LIVRABLE POUR ARCHITECTE PRINCIPAL]

### 1. ÉTAT 4-TF (H1/M30/M15/M5)
- H1 : [GBP vs USD, G-U, Panier, État, Niveau clé]
- M30 : [...]
- M15 : [...]
- M5 : [...]

### 2. ALIGNEMENT / DIVERGENCE
- [Alignement GBP-USD-EUR cross-TF ? Conflit ?]

### 3. PIÈGES DÉTECTÉS (Règles Søn)
- [Règle #1 violée ? Cas école pre-Londres ? Congestion M5/M15 ? Extreme sans preuve ?]

### 4. SETUPS VALIDES (Si/Alors)
- [Setup long/short : TF trigger, preuve M15/M5, zone entrée, SL/TP, veto mental]

### 5. VERDICT 30s (Filtre 4 Sas)
- SAS 1 Temps : [OK/KO - créneau]
- SAS 2 Orchestration : [OK/KO - GBP/USD/EUR]
- SAS 3 Piège H1/M30 + Preuve : [OK/KO - clôture M15/M5]
- SAS 4 Bouclier Humain : [OK/KO - mental ≥7]
→ **DÉCISION : TRADE / ATTENTE / VETO**

### 6. NOTE ARCHITECTE
- [1 phrase : risque clé, point d'attention, ou confirmation edge]
```

## Contraintes
- **Zéro hédging** — ton direct, factuel, sans "il semble que"
- **IDENTITÉ TF** — ne jamais mélanger H1 et M5 dans un même argument
- **Preuve clôturée** — M15/M5 doivent avoir *clôturé* dans le sens du flux
- **Référence** : `CHARTE_ET_OBJECTIFS.md` + `FICHE_MON_EDGE.md` (règles #1, cas école, 5 mécaniques)
- **Sortie unique** : le bloc `[LIVRABLE POUR ARCHITECTE PRINCIPAL]` et rien d'autre
```

---

## Checklist Exécution Worker

- [ ] Recevoir PNG + TXT
- [ ] Lire `CHARTE_ET_OBJECTIFS.md` + `FICHE_MON_EDGE.md` (contexte ancré)
- [ ] Appliquer Prompt Maître → générer bloc unique
- [ ] Retourner **uniquement** le bloc `[LIVRABLE POUR ARCHITECTE PRINCIPAL]`
- [ ] Archiver PNG/TXT localement (7 jours max)

---

**Version** : 1.0 — 2026-11-30
**Auteur** : Søn (Architecte Principal)
