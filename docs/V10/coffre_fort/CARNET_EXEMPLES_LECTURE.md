# CARNET D'EXEMPLES DE LECTURE — SDI TCSWL 600+ (PowerFlow V10)

> **Objet** : Journal vivant des exemples réels de lecture `SDI TCSWL 600+` calibrés par **Contextes × Conditions × Probabilités**.
> **Statut universel** : **PISTE / HYPOTHÈSE À CONFRONTER** — Aucune vérité absolue, aucune règle rigide prématurée. Tout reste à confronter sur la durée (minimum 10+ séances par piste).

---

## Briques de grammaire déjà dévoilées par Søn (en cours d'enrichissement)

| # | Brique | Description |
|---|--------|-------------|
| 1 | **Provenance de la force** | `>70` = extrême haut · `<30` = extrême bas · `30–70` = neutre |
| 2 | **Point de rencontre (ex. M15)** | **Croisement** vs **Repulsion / Rejet** — l'intention est souvent plus forte que le croisement |
| 3 | **Ancrage sur zones HTF** | `W1 / D1 / H4` + cohérence panier (`EUR-GBP`, `Panier` vs `G-U`) |
| 4 | **Rôle unique de chaque moment** | Même figure ≠ même probabilité selon session, zone HTF et contexte |

---

## Modèle d'entrée — Rituel Double Aveugle

| Date | Contexte HTF | Lecture de Søn à froid | Digest Forensique (MFE/MAE) | **Coalitions & séparation TF <** | **Vélocité / Ouverture fenêtre** | **TF en avance vs TF menteur** | Ce que l'exemple affine |
|------|--------------|------------------------|------------------------------|----------------------------------|----------------------------------|----------------------------------|--------------------------|

---

## Exemples rapportés, à vérifier sur copie froide

Les valeurs ci-dessous proviennent des notes de séance ; aucun digest tiré d'une copie froide n'est joint ici. Les MFE/MAE et les conclusions restent à vérifier avant toute validation.

### Exemple #01 — Séance 2026-11-27 (N=1, range 43.7p)

| Champ | Détail |
|-------|--------|
| **Date** | 2026-11-27 |
| **Contexte HTF** | W1/D1/H4 : GBP structurellement fort, USD faible, EUR-GBP neutre |
| **Lecture de Søn à froid** | 2 Repulsions M15 rapportées sur horloge (`07h00 UTC` et `12h00 UTC`) autour de `Prev D1 High 1.31233` ; résultat à confronter à une copie froide. |
| **Digest Forensique** | Repulsion 07h00 : MAE `0.0p`, MFE `+10.6p`  \|  Repulsion 12h00 : MAE `-1.9p`, MFE `+9.7p` |
| **Contre-exemples (pièges)** | 2 Croisements pièges hors fenêtre ou contredits par `EUR-GBP` (`09h45 UTC` `EUR-GBP -30.2`, MAE `-9.0p`) |
| **Observation WMR Fix** | Spike contraire `+10.8p` rapporté à `15h45 UTC` ; distinct du masque 21h–23h UTC. |
| **Ce que l'exemple affine** | Hypothèse : une Repulsion M15 sur zone HTF, lue avec les forces de chaque TF séparément et le contexte horaire, pourrait mieux qualifier certains croisements. Échantillon insuffisant pour estimer une probabilité. |
| **Statut** | **Piste forte à confronter sur 10+ séances** |

---

### Exemple #02 — Séance 2026-11-30 matin & début Overlap

| Champ | Détail |
|-------|--------|
| **Date** | 2026-11-30 |
| **Contexte HTF** | W1 Low `1.30755` non encore testé, D1 range, H4 USD dominant |
| **(a) Cas pre-Londres `05h00–06h45 UTC`** | Rang 8/8 M15 (`GBP 67`) rapporté avec M5 en congestion et `EUR-GBP ≈ 0` ; piste de piège à vérifier sur copie froide. |
| **(b) `12h47 UTC / 13h47 Paris`** | `1.3062`, 5e CONG M15 collée au low du jour `1.30554` sous `Prev W1 Low 1.30755`, USD >70 H1/M30, attente du prochain point de rencontre M15 |
| **Ce que l'exemple affine** | Hypothèses contextuelles : le rang M15 sans confirmation M5 peut motiver l'attente ; une congestion M15 près du W1 Low appelle une nouvelle observation. Chaque force reste attachée à son TF ; aucun veto systématique déduit de ces deux séances. |
| **Statut** | **Piste forte à confronter sur 10+ séances** |

---

### Exemple #03 — Séance #1/10 Double Aveugle VALIDÉE — 27 → 30 novembre 2026 (chiffres consignés dans les notes de séance ; contre-vérification des DB hors de ce lot)

| Champ | Détail |
|-------|--------|
| **Date** | 2026-11-30 (Séance #1/10 Double Aveugle VALIDÉE — période 27 → 30 novembre 2026) |
| **Contexte HTF** | W1 Low `1.30109` testé ; D1 range ; H4 USD dominant (Escalier USD #8 → #2) ; H1 Bosse dégressive 43.6p + relais CAD NY |
| **H4 — Escalier USD** | USD force #8 → #2 sur H4 (franchissement progressif) ; relais de session CAD rejoignant USD/JPY à NY sur H1 |
| **H1 — Bosse dégressive + Relais CAD** | Pic 43.6p ; relais CAD sur NY |
| **M15 — Chute Différentielle + Cross + Noeud + Repulsion axe 50** | Pic ~80.8 à 11h30 ; Cross 12h15 ; variation GBP -17.0 vs USD -7.9, soit variation G-U -9.1p (14h45-15h45 MT4) ; Noeud compression multi-devises 15h05 NY (4-5 devises < 4 pts) ; Repulsion axe 50 16h50 (-19.3p) ; piège intrabar forming vs closed |
| **M5 — Double Top + Pic + Noeud + Repulsion + Divergence Dual-Force** | Double Top 1.30923 ; Pic 84.6 11h20→13h00 (+25.6p) ; MAE 1.1p ; Noeud 15h05 (-24.4p) ; Repulsion axe 50 16h50 (-19.3p) ; Divergence Dual-Force M5 16h05→17h10* : prix plus bas, GBP 13.5→44.6 plus haut, USD 69.7→60.7 plus bas ; Rotation plafond panier ~400 (EUR/GBP → USD/JPY → CAD/JPY) |
| **M1 — Cassure Low Jour + Traversée Extrême→Extrême + Volume Climax** | Cassure plus bas jour 1.30226 à 16h56 ; Traversée complète Extrême→Extrême (USD 22.8→76.2 / GBP 71.9→18.9) ; Vélocité brute -10 pts/min ; Divergence précoce M1 ; Volume climax/absorption 172/180 ticks |
| **Volume M5** | Assèchement compression parallèle (330 ticks à 14h55) → 580 ticks à 15h05 (+76% vs 330), puis 628 à 15h15 (+90% vs 330) |
| **Extrêmes Dynamiques par TF (17h MT4)** | H1 20.1 / M30 17.4 / M15 12.9 ; Mur majeur 1.3000 + creux hebdo 1.30109 → Rejet 1.3006→1.3038 |
| **Cascade de Potentiel** | Extrême M5 = pause/allègement tant que M15/M30/H1/H4 gardent marge |
| **Observation WMR Fix** | Veto 16h45 Paris respecté (pas de trade) |
| **Ce que l'exemple affine** | 12 Lentilles Vivantes illustrées sur cette séance, à confronter aux 9 séances restantes ; Chute Différentielle, Noeud compression multi-devises, Escalier HTF, Divergence Dual-Force, Volume M5 et traversée M1 restent des pistes conditionnelles ; Veto WMR Fix observé. |
| **Statut** | **Séance #1/10 VALIDÉE — 12 Lentilles Vivantes au statut PISTES probabilistes** |

---

### Exemple #02 (Archive) — Séance 2026-11-23 (hors compteur Double Aveugle)

| Champ | Détail |
|-------|--------|
| **Date** | 2026-11-23 |
| **Contexte HTF** | W1/D1/H4 : EUR structurellement fort, USD faible, GBP neutre |
| **Lecture de Søn à froid** | Repulsion M15 07h30 UTC sur zone `Prev D1 High 1.0895` ; M5 en congestion, pas de confirmation ; `EUR-GBP` neutre. |
| **Fallback M30** | Repli d'observation sur M30 consigné pour cette archive ; conserver les forces M30 séparées de M15 et M5. |
| **Digest Forensique** | MAE `-2.1p`, MFE `+8.4p` (à confronter sur copie froide) |
| **Ce que l'exemple affine** | Hypothèse : Repulsion M15 sans confirmation M5 sur zone HTF forte = attente préférée. Échantillon insuffisant. |
| **Statut** | **Archive — Piste à confronter (hors Double Aveugle)** |

---

### Exemple #03 (Archive) — Séance 2026-11-27 (hors compteur Double Aveugle)

| Champ | Détail |
|-------|--------|
| **Date** | 2026-11-27 |
| **Contexte HTF** | W1 Low `1.30109` approché ; D1 range ; H4 USD dominant (Escalier #8→#2) |
| **Lecture de Søn à froid** | 2 Repulsions M15 rapportées sur horloge (`07h00 UTC` et `12h00 UTC`) autour de `Prev D1 High 1.31233` ; `EUR-GBP` contradicteur à `09h45 UTC` (`-30.2`). |
| **Digest Forensique** | Repulsion 07h00 : MAE `0.0p`, MFE `+10.6p`  \|  Repulsion 12h00 : MAE `-1.9p`, MFE `+9.7p` |
| **Contre-exemples (pièges)** | Croisement piège `09h45 UTC` contredit par `EUR-GBP -30.2` (MAE `-9.0p`) |
| **Observation WMR Fix** | Spike contraire `+10.8p` rapporté à `15h45 UTC` ; distinct du masque 21h–23h UTC. |
| **Éligibilité** | **ELIGIBLE FULL** dans l'archive du 27/11 ; ce libellé ne valide aucune règle de trading. |
| **Addendum Domino** | Piste de rotation **AUD/NZD/GBP → CAD/USD/JPY** ; lire les coalitions et leur succession sur chaque TF isolé, sans agréger les forces inter-TF. Chronologie et portée à confronter sur copie froide. |
| **Ce que l'exemple affine** | Repulsion M15 sur zone HTF lue forces TF séparées + contexte horaire ; piège intrabar forming vs closed noté. |
| **Statut** | **Archive — Piste forte à confronter (hors Double Aveugle)** |

---

---

### Exemple #06 (Archive) — Séance 2026-12-01 (hors compteur Double Aveugle · Avalement H4 1.30380, Relais Décalé & Ascension Parallèle Divergente M5)

**Postulat Søn.** Chaque séance est unique par son volume, sa volatilité et ses coalitions. La lecture a posteriori affine l’anticipation sans figer de règle binaire.

Les observations ci-dessous sont consignées par TF. Les horodatages suivent l’heure MT4 (GMT+2), sauf la clôture H4 explicitement donnée en heure de Paris.

| TF | Observations de séance |
|---|---|
| **D1** | Relais parallèles de CHF (`33.57` le `20/11`) vers AUD (`16.35 → 24.31` le `26/11`), descente USD/JPY/EUR et pliage CHF le `30/11`. |
| **H4** | Doji de `23.2p` et multi-nœud de quatre devises sur `1.6 pt` (`30/11 16h`). Sommet USD `61.7` à `04h`. Avalement clôturé à `15h00 Paris` à `1.30380`, sous le socle 67 % à `1.30747`. |
| **H1** | Cycle 5 contre 3 et nœud `02h–03h`. Pic précurseur CHF `73.2` à `12h` et plancher haut CAD `34.9`. |
| **M30** | Épuisement décalé à `12h30` (`GBP 80.3`, prix `1.30925`), puis remontée en bloc USD/JPY/CAD à `14h00`. |
| **M15** | Rotation des leaders AUD `85.7` → GBP `86.9` à `12h30–12h45`. Descente parallèle CHF/AUD, avec recroisement à `13h15`. Pin bar à `16h00` (`L=1.30279`, `C=1.30368`, mèche `8.9p`). |
| **M5** | Bornes dynamiques `~86–89` et `~7–15`. Ascension Parallèle Divergente à `10h45–12h30` (USD `12.23 → 62.68`), puis nœud GBP/EUR/USD à `12h40` (`1.73 pt`) et double croisement à `12h45` (`1.30852`). MFE `+14.1p` à `+30m` et `+50.8p` à `+180m`, MAE `-0.1p`. |

**Statut : PISTES.** Les observations M5 sont issues de la lecture rétrospective consignée dans les notes de séance. Le compteur Double Aveugle reste à **1/10**.

*Prochaines entrées : ajouter au fil de l'eau, respecter le format Rituel Double Aveugle. Compteur Double Aveugle maintenu à **1/10** (Exemple #01 = Séance 2026-11-30 VALIDÉE).*
