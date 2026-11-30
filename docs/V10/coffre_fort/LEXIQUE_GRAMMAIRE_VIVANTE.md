# LEXIQUE DE GRAMMAIRE VIVANTE — 12 LENTILLES (PowerFlow V10)

> **Doctrine** : Probabilités × Contextes × Conditions — **IDENTITÉ TF stricte** — **Moratoire Anti-Codage Prématuré** (10 séances Double Aveugle). Aucune loi absolue, aucun seuil magique.

---

## Les 12 Lentilles Vivantes

| # | Lentille | Description courte |
|---|----------|-------------------|
| 1 | **Provenance, séjour, cycle d'extrême** | Atteint / Tenu / Revisite / Double · Courbure & pliure · Bosses dégressives |
| 2 | **4 suites d'un rapprochement** | Croisement tenu · Décroisement · Repulsion (frolement/rejet) · Congestion (CONG) · **Chute Differentielle** (ex. M15 30/11 14h45-15h45 MT4 : GBP -17.0 vs USD -7.9, soit variation G-U -9.1p ; deux courbes même sens peuvent avoir un différentiel de vélocité) + **piège intrabar forming vs closed** sur repulsion axe 50 |
| 3 | **Nœud à trois** | GBP / EUR / USD · Effet relais / contradiction **EUR-GBP** · **Nœuds de compression multi-devises sur heure clé** (4-5 devises < 4 pts à l'ouverture NY 15h05 MT4) |
| 4 | **Coalitions en angle** | USD/JPY/CAD · EUR/GBP · Risk-On vs refuge · **Séparation de coalition sur TF <** · **Escalier de franchissement HTF** (USD #8 → #2 sur H4) + **relais de session** (CAD rejoignant USD/JPY à NY sur H1) |
| 5 | **Vélocité & ouverture de fenêtre temporelle** | Sessions actives & nouvelles bougies structurantes · Masque 21h–23h UTC · Veto WMR Fix |
| 6 | **Imbrication temporelle** | Quel TF « ment » par inertie vs quel TF est « en avance » selon explosion/compression de volatilité — **sans jamais agréger les TFs** |
| 7 | **Inférence USD & piège panier** | Séparer duel **G-U** vs **Panier** · Anti-force fantôme |
| 8 | **3 réactions du prix sur zone HTF** | **Rejet** · **Absorption** · **Équilibre** (zones W1/D1/H4) |
| 9 | **Cascade de Potentiel (Marge de Course Inter-TF)** | Un extrême rapide (M5) est une pause/allègement tant que M15/M30/H1/H4 gardent de la marge |
| 10 | **Extrêmes Dynamiques par TF & Mur de Prix** | Bornes dynamiques par TF (30/11 17h MT4 : H1 20.1 / M30 17.4 / M15 12.9) + empilement sur mur majeur (1.3000 + creux hebdo 1.30109 → rejet 1.3006→1.3038) |
| 11 | **Divergence Dual-Force (Bilatérale) & Rotation des Extrêmes du Panier** | Creux/sommets antagonistes des 2 forces face au prix (M5 16h05→17h10* : prix plus bas, GBP 13.5→44.6 plus haut, USD 69.7→60.7 plus bas) + rotation du plafond panier ~400 (EUR/GBP → USD/JPY → CAD/JPY) |
| 12 | **Volume (Compression / Libération & Rejet) et Microscope M1 (Extrême → Extrême)** | Assèchement volume en compression parallèle M5 (330 ticks à 14h55) puis 580 à 15h05 (+76% vs 330) et 628 à 15h15 (+90% vs 330) ; M1 divergence précoce, vélocité brute (-10 pts/min), cassure plus bas du jour 1.30226 à 16h56 + traversée complète Extrême→Extrême (USD 22.8→76.2 / GBP 71.9→18.9) + climax/absorption (172/180 ticks) |

---

## Quarantaine permanente V8/V9 (ne jamais réactiver)

- Lois binaires rigides
- Signature Engine C13 (poids 30/30/20/20)
- Multiplicateurs H4↔M1
- Seuils magiques : **5.38 / 31.39 / 1.7**
- XGBoost V8 (AUC 0.548)

> Ces artefacts appartiennent à l'archive V8/V9. Ils sont **interdits** dans tout code, doc ou rituel V10.

---

## Imbrications Multi-TF & Dominos de Coalitions — Statut PISTES

> **Référence** : Lentilles L4 (Coalitions en angle), L6 (Imbrication temporelle), L11 (Divergence Dual-Force & Rotation panier).
> **Statut universel** : **PISTE / HYPOTHÈSE À CONFRONTER** — Aucune vérité absolue, aucune règle rigide. Minimum 10+ séances par piste.

| Piste | Description | Repères d'observation |
|-------|-------------|----------------------|
| **Cascade M5→M15→M30→H1 vs Pliure H4** | L'extrême M5 s'allège tant que M15/M30/H1 gardent marge (Cascade de Potentiel L9) ; la pliure H4 (ex. USD Escalier #8→#2) cadence la direction globale sans jamais agréger les forces inter-TF. | M5 pic → M15 Repulsion axe 50 → M30/H1 compression → H4 Escalier ; chaque TF lu isolément. |
| **Domino USD coupant NZD puis AUD avant GBP** | Force USD monte en coalition USD/JPY/CAD (L4) ; NZD puis AUD s'effondrent en premier (séparation de coalition sur TF <) ; GBP résiste plus longtemps par inertie (L6) avant traversée Extrême→Extrême M1 (L12). | Ordre d'effondrement : NZD → AUD → CAD/JPY → GBP ; horloge UTC/Paris/MT4 GMT+2 alignée. |
| **Addendum Archive #3 : Domino AUD/NZD/GBP → CAD/USD/JPY** | Rotation de coalitions rapportée le 27/11, au statut **PISTE** ; succession temporelle à vérifier sur copie froide. | Forces SDI TCSWL 600+ de chaque TF conservées séparément ; aucune agrégation inter-TF, aucune règle codifiée. |
| **Lisibilité M30/H1 — Climax volume sans rupture de mur** | Volume M5 : assèchement compression (330 ticks) → libération 580/628 ticks (+76%/+90%) → climax M1 172/180 ticks **sans rupture du mur majeur** (1.3000 + W1 Low 1.30109 → rejet 1.3006→1.3038). | M30/H1 forces dynamiques bornées (17.4 / 20.1) ; mur de prix tient (L10). |
| **Repère horloge UTC / Paris / MT4 GMT+2** | Tous les repères temporels (Repulsion 07h00/12h00 UTC, Noeud 15h05 NY, Repulsion 16h50, Veto WMR 16h45 Paris) sont exprimés en **triple horloge** pour lisibilité cross-session. | UTC = référence ; Paris = UTC+1 (hiver) / UTC+2 (été) ; MT4 = GMT+2 (broker). |

---

*Prochaines pistes : enrichir au fil des 10 séances Double Aveugle.*
