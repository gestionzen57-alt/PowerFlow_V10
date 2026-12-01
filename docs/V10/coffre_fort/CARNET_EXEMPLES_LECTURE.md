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

### Exemple #04 (Archive) — Séance 2026-11-25 (hors compteur Double Aveugle · V-Shape 83.3p & Domino Précurseur)

| Champ | Détail |
|-------|--------|
| **Date** | 2026-11-25 (Veille de Thanksgiving · Range 83.3p : O=1.31069 / H=1.31292 / L=1.30459 / C=1.31068 · Vol D1=137 023) |
| **Hygiène & Couverture** | Copie froide dédoublonnée GMT+2→UTC ; H4/H1/M30 complets ; **M15 matin (06h00–12h30 UTC) écarté** (`warmup_ok=0`, `sum8` jusqu'à 600) ; M15 après-midi fiable ; M5/M1 absents (fallback M15 pour MFE/MAE) ; rollover 21h–23h UTC masqué ; WMR Fix isolé. |
| **Contexte HTF** | **W1** : range `1.30109–1.31436` · **D1** : USD dominant (`73.2`) vs GBP (`35.6`), `Prev D1 High 1.31240` · **H4** : GBP `#3` (`60.2→63.5`) vs USD `#8` (`30.6→35.6→29.7`), `G-U +27/+33` (boussole haussière avec simple pliure 06h–10h UTC). |
| **Coalitions & Séparation TF <** | Matin : coalition `USD/JPY` (`85.6/85.9` M30) vs `AUD (11.4)/NZD (18.0)`. **Domino précurseur inversé (`11h30→14h30 UTC`)** : `USD` plonge (`85.6→42.2`) et `AUD` bondit (`11.4→60.9`) **2h avant GBP**, alors que le prix inscrit son plus bas du jour `1.30459` (pic volume M30 `5 141` ticks). |
| **Vélocité / Ouverture fenêtre** | Veto WMR Fix `15h45–16h05 UTC` (`16h45–17h05 Paris`) respecté (range contenu `1.30546–1.30673`). Libération violente juste après Fix (`16h30 UTC`, `+20.2p` en 15 min) suivie de la cascade de retournement. |
| **TF en avance vs TF menteur** | `H4` porte la boussole haussière ; `M30` montre la Divergence Dual-Force & le domino `AUD` dès `11h30–14h30 UTC` ; cascade stricte des croisements haussiers `G>U` : **M15 (`16h45 UTC`) → M30 (`17h30 UTC`) → H1 (`19h00 UTC`)** jusqu'au mur `Prev D1 High 1.31240` (`1.31292`). |
| **Digest Forensique (MFE/MAE base M15)** | • `09h00 UTC` (M30 SHORT `1.30650`) : `+30m (+9.0 / -2.0p)` \| `+60m (+10.4 / -8.1p)`<br>• `14h30 UTC` (M15 LONG sweep `1.30512`) : `+30m (+19.7 / -4.2p)` \| `+60m (+20.1 / -4.2p)` \| `+120m (+38.2 / -4.2p)`<br>• `16h30 UTC` (M15 LONG post-Fix `1.30870`) : `+30m (+23.8 / -1.8p)` \| `+60m (+34.6 / -1.8p)` \| `+120m (+42.1 / -1.8p)`<br>• `16h45 UTC` (M15 CROSS `1.31043`, Noeud 4) : `+30m (+17.3 / -2.4p)` \| `+120m (+24.8 / -2.4p)`<br>• `17h30 UTC` (M30 CROSS `1.31150`) : `+30m (+13.8 / -0.2p)` \| `+60m (+14.1 / -0.2p)` |
| **Ce que l'exemple affine** | **Piste (`L4 + L11 + L6`)** : quand GBP touche un extrême dynamique bas (`M30 ~13`) sur sweep de bas de jour, si USD décroche déjà et qu'une locomotive Risk-On (`AUD`) remonte fort en avance, la cascade `M15→M30→H1` vers la boussole `H4` offre une asymétrie MFE/MAE très propre post-Fix. |
| **Statut** | **Archive — Piste forte à confronter (hors Double Aveugle)** |

---

### Exemple #05 (Archive) — Séance 2026-11-26 (hors compteur Double Aveugle · US Thanksgiving 27.5p · Veto CONG H1)

| Champ | Détail |
|-------|--------|
| **Date** | 2026-11-26 (US Thanksgiving · Range comprimé 27.5p : O=1.31085 / H=1.31233 / L=1.30958 / C=1.31009 · Vol D1=82 970) |
| **Hygiène & Couverture** | Copie froide dédoublonnée GMT+2→UTC ; H4/H1/M30/M15 complets ; M5 partiel (3 trous) et M1 après-midi (`12h45–19h49 UTC`, liquidité très faible) ; rollover 21h–23h UTC masqué ; WMR Fix isolé. |
| **Contexte HTF** | **D1** : inside bar de `27.5p` · **H4** : inertie haussière (`G 61→63.4`, `U 25.5→22.7`, `G-U +35→+40`) sans suivi prix · **H1** : **CONGESTION TOTALE** toute la journée (`\|G-U\| <= 4.8` de `04h00` à `20h00 UTC`, G et U collés entre `40` et `60`). |
| **Coalitions & Séparation TF <** | `EUR` tire le panier plus fort que `GBP` aux ouvertures (`07h30 UTC` `EUR=77.9`, `EG=+15.9` ; `13h45 UTC` `EUR=65.3`, `EG=+16.3`) → fausse impulsion GBP (`L3/L7`). Effondrement total de liquidité après `17h00 UTC` (Vol M15 `463 → 169 → 50` ticks). |
| **Digest Forensique (MFE/MAE base M15)** | • `07h30 UTC` (M15 CROSS LONG `1.31128`, Open Londres) : `+30m (+0.3 / -15.9p)` \| `+60m (+0.3 / -15.9p)` (piège immédiat)<br>• `11h30 UTC` (M15 CROSS SHORT `1.31001`) : `+30m (+4.3 / -5.7p)` \| `+60m (+4.3 / -9.3p)` (cisaille)<br>• `13h45 UTC` (M15 CROSS LONG `1.31189`, Open NY sur plafond `1.31233`) : `+30m (+4.4 / -4.7p)` \| `+60m (+4.4 / -15.3p)`<br>• `15h45 UTC` (M15 CROSS SHORT `1.31092`, WMR Fix, `EG=-0.2`) : `+30m (+1.0 / -5.3p)` (range M1 `6.9p`) |
| **Ce que l'exemple affine** | **Piste (`L2 + L5 + Sas 1/2`)** : **0/4** croisement M15 exploitable quand `H1` est en `CONG` serrée (`\|G-U\| <= 5`) un jour férié US. **Veto total = victoire de discipline.** Note structurelle : le plafond `1.31233` (`14h06 UTC`) a fabriqué le mur `Prev D1 High 1.31233` des 2 Repulsions du 27/11. |
| **Statut** | **Archive — Cas d'école Veto (hors Double Aveugle)** |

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
---

### Seance [2/10] - 2026-12-01 (Cycle complet bilatéral : Asie -> Londres -> Overlap / Post-Fix)
- **Contexte du jour :** Post-Month-End sans news Tier-1 Faireconomy (hors WMR Fix 15h45-16h05 UTC / 16h45-17h05 Paris). Fond D1 vendeur (`G=34.2 / U=66.1`, `GU=-31.9`) dans le prolongement du croisement vendeur H4 de la veille (`30/11 10h00U / 12h00 MT4`, `GU=-1.27`). Cycle bilatéral complet de `81.5p` : hausse matinale de `1.3039` jusqu'au 3e rejet sur `1.30911-1.30925` (Low D1 du `27/11`), puis retournement intégral jusqu'à `Prev W1 Low (1.30109)`, touché à `0.1p`. `0` trade pris (travaux techniques prioritaires, **Score d'Exécution = 100 %**).
- **Temps 1 (Lecture à froid de Søn — horloge MT4 GMT+2) :**
  1. **Cadre H4 & Fibonacci :** Croisement antagoniste H4 la veille à midi lançant la baisse depuis le haut de vendredi (`~1.3130`) vers le bas d'hier (`~1.3016`) ; le repli d'aujourd'hui vient toucher au pip près la zone Fibonacci `~1.3092` (étiquette `38.2` inversée MT4), avec rejet marqué sur la grande barre H4 de midi où `GBP` plie et `USD` reste en contresens (« un ment, l'autre ne ment pas »).
  2. **Nœud central H1 (`03h00 MT4`) :** Après les extrêmes inverses de la veille (`USD/JPY/CAD` haut vs bloc `GBP/EUR/CHF/AUD/NZD` bas), convergence au centre suivie d'un rallye asiatique (`USD/JPY` vers extrême bas) allant chercher la liquidité d'hier.
  3. **Retournement intraday (`M30 / H1 / M15 / M5`) :** Double creux `USD` sur M30 (`07h00` & `13h00 MT4`), coalition `USD/JPY` très nette sur H1 (moins lisible sur H4), 3e rejet sur `1.3090` (bas du `27/11`) avec Doji H1 de midi, pic M15 `GBP ~86` (`12h30-12h45 MT4`) et bascule du bloc européen `GBP/CHF/EUR` (sans `AUD`) contre `JPY/USD/CAD`.
  4. **Microstructure LTF (`M5 / M1`) :** Sur M5 (`16h45 -> 17h00 MT4`), croisement `GBP > USD` suivi d'un décroisement violent lu comme prise de liquidité ; sur M1 (`17h45 -> 18h02 MT4`), montée parallèle `GBP + USD` (compression/accumulation) puis croisement libérateur exact à `18h04 MT4` déclenchant une descente directe sans retour.
  5. **Vision bilatérale :** Possibilité de lire les deux jambes de la journée en sortant sur les zones extrêmes en coïncidence avec les TF inférieurs.
- **Temps 2 (Nuances maïeutiques) :** Articulation d'un repli matinal exploitable (depuis nœud central H1) qui reste sous contrôle du cadre H4 vendeur, jusqu'à la confluence Mur HTF + Fibonacci + extrême M15 où la reprise vendeuse s'enclenche étage par étage.
- **Temps 3 (Faits du Digest Forensique — 12 Lentilles Vivantes, `live_2026-12-01.csv`) :**
  - **L1 (Provenance / Extrêmes) :** Convergence centrale H1 `01h00U` (`03h00 MT4`, `GU=+0.60`) ; double creux ascendant `USD` M30 (`14.53` à `04h30U` -> `16.97` à `10h30U`) ; pic M15 `GBP=86.91` à `10h30U` (`12h30 MT4`) puis chute à `17.72` à `15h00U`.
  - **L2 (4 Suites / Décroisement) :** `CROISEMENT TENU` en cascade (`M5 10h45U -> M15 11h45U -> M30 13h30U -> H1 16h00U`) ; `DÉCROISEMENT` violent M5 `14h45U -> 15h00U` (`16h45 -> 17h00 MT4` : `GU +0.89 -> +12.67 -> -6.09`, `-30.5p` depuis `1.30415`).
  - **L3 (Nœuds) :** Grand nœud panier H1 à `01h00U` (8 devises entre `43` et `59`) ; nœud à trois `< 2 pts` sur M5 à `10h40U` (`GBP=68.8 / EUR=68.6 / USD=67.1`).
  - **L4 (Coalitions / Relais) :** Duo `USD/JPY` collé sur H1 (`20.97 / 20.37`) le matin, puis bascule européenne `CHF/GBP/EUR` (hors `AUD/NZD` sur H1) contre `USD/JPY/CAD` l'après-midi.
  - **L5 / L12 (Compression -> Libération M5 & Microscope M1) :** Compression volume M5 pré-Open NY (`350 -> 300 -> 244` ticks) -> libération `803` ticks à `13h00U` ; compression M1 parallèle montante `GBP (46 -> 68) + USD (31 -> 60)` durant le WMR Fix (`15h54-16h02U`) -> croisement exact `16h04U` (`18h04 MT4`, `GU=+0.63`) -> libération post-Fix (`-7.2` à `-41.6`).
  - **L6 (Imbrication & Inertie H4) :** Pendant toute la hausse matinale (`H1 GU` jusqu'à `+48.1`), H4 ne recroise jamais (`GU=-16.60`). Sur la longue barre H4 de rejet `10h00U` (`58.1p`, `1.30925 -> 1.30380`), `GBP` plie aussitôt (`41.9 -> 40.0`) tandis qu'`USD` H4 porte encore l'inertie (`58.5 -> 56.3`), alors que M15/M5 ont déjà basculé.
  - **L7 / L11 (Panier & Rotation `~400`) :** Deux rotations complètes bilatérales du panier (`sum8 ~400`), zéro force fantôme.
  - **L8 / L9 / L10 (Zones HTF, Fibonacci & Murs) :** Confluence exacte au sommet `1.30925` : 3e rejet H4 sur Low D1 du `27/11` (`1.30911`) + zone **61.8 %** de retracement (`1.30890` sur `1.31348 -> 1.30150` ; `1.30929` sur `Prev W1 H/L`, affichée `38.2` en tracé MT4 inversé). Mur bas `Prev W1 Low (1.30109)` touché en climax M15 `15h00U` (`vol=2623`).
  - **MFE / MAE mesurés :** H1 nœud `01h00U` long (`@1.30461`) `+46.4p / MAE -0.5p` ; M5 cross `10h45U` short (`@1.30852`) `+14.1p/0.1p (+30m)`, `+17.6p/0.1p (+60m)`, `+74.2p max` ; Open NY `13h00U` short (`@1.30648`) `+17.0p/0.9p (+30m)`, `+30.4p/0.9p (+60m)`, `+53.8p max` ; M5 décroisement `15h00U` short (`@1.30209`) `+9.9p/2.4p (+15m)` vs entrée tardive `15h05U` (`@1.30144`) `+2.9p/16.2p (+30m)` ; M1 libération post-Fix `16h04U` short (`@1.30250`) `+11.2p/1.2p (+15m)`, `+13.6p/1.2p (+30m)`.
- **Écart œil vs données :** Fidélité exceptionnelle de l'œil sur toute la journée (`H4` -> `M1`). Trois points d'hygiène à garder actifs : (1) étiquette Fibo `38.2` MT4 = retracement réel de **61.8 %** (sens de tracé inversé) ; (2) la compression M1 `17h45-18h04 MT4` tombait dans le **WMR Fix** (`15h45-16h05 UTC`, veto Sas 1 pendant le Fix) ; (3) un décroisement M5 ne conserve un bon ratio que tant qu'il reste de la marge avant un mur HTF (`L9/L10`).
- **Pistes probabilistes (STATUT : PISTES, non figées, hors Quarantaine V8/V9) :**
  1. Après un croisement H4 directionnel tenu, si le repli du lendemain atteint `61.8 %` en confluence avec un mur HTF sans que H4 ne recroise, la probabilité de reprise dans le sens H4 est élevée dès que `GBP` plie sur H4 et que M15/M5 confirment.
  2. Nœud central H1 après extrêmes inverses de la veille -> probabilité élevée de jambe bilatérale vers la liquidité opposée si la coalition `USD/JPY` décroche ensemble.
  3. Croisement M5 suivi d'un décroisement rapide (`< 15-20 min`) dans le sens du flux HTF -> probabilité élevée de chasse à la liquidité + accélération tant que la marge avant le mur HTF (`L9/L10`) reste ouverte.
  4. Montée parallèle `GBP + USD` sur M1 dans un micro-range plat (compression bilatérale) suivie d'un croisement sec -> piste scalp à très faible MAE (hors fenêtre WMR Fix).
