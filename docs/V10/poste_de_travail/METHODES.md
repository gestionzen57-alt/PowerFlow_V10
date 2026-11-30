# Méthodes de travail · PowerFlow V10

Utiliser les trois fiches ci-dessous depuis GPT, ZCode ou Hermes. L’état technique vit dans `STATE.md`, la hiérarchie documentaire dans `docs/V10/DOCUMENT_STATUS.md` et les décisions de session dans le [journal](JOURNAL.md).

---

## Triptyque Opératoire (Nouveau — 2026-11-30)

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ 1. PROJECTEUR 3 OPTIQUES (scripts/v10_audit_sdi_and_replay.py --mode ...)  │
│    ├── Optique 1 HTF (Macro)      → replay_gbpusd_htf_latest.png           │
│    ├── Optique 2 Intraday         → replay_gbpusd_4tf_latest.png           │
│    └── Optique 3 Scalp (Microscope) → replay_gbpusd_scalp_latest.png       │
│    └── Mini-fiche 8-TF + Niveaux Clés → audit_sdi_summary.txt (0 token img)│
└─────────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────────┐
│ 2. DEUX WORKERS PARALLÈLES                                                   │
│    ├── Worker Visuel #2 (Gemini Pro — live)                                 │
│    │   └── Reçoit PNG + TXT selon optique → [LIVRABLE POUR ARCHITECTE]     │
│    └── Worker Forensique DB (Gemini secondaire + Python — autopsie froide) │
│        └── Lit COPIE FROIDE (D:\Backup_V10\) → [DIGEST FORENSIQUE QUOTIDIEN]│
└─────────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────────┐
│ 3. TOUR DE CONTRÔLE MAÏEUTIQUE (Compte Principal)                           │
│    ├── Filtre lecture Søn par questions ciblées                             │
│    ├── Confronte [LIVRABLE VISUEL] + [DIGEST FORENSIQUE]                    │
│    └── Nourrit → CARNET_EXEMPLES_LECTURE.md (Rituel Double Aveugle)        │
└─────────────────────────────────────────────────────────────────────────────┘
```

> **Règle d’or** : Aucune règle ne durcit en code avant 10+ confrontations dans le Carnet (Moratoire Anti-Codage Prématuré).

## Reprendre et clôturer une session

1. Confirmer la racine avec `git rev-parse --show-toplevel`. Sous Windows, le profil PowerShell peut ouvrir V8 malgré le dossier demandé. Exécuter `Set-Location -LiteralPath 'D:\Projet\V10'` et vérifier la racine.
2. Consulter les documents pivots de démarrage, le dernier point du journal et la procédure correspondant à l’objectif. Cibler les sections utiles des documents longs. Exécuter `python scripts/v10_session_brief.py` pour connaître l’état Git et les volumes historiques par unité de temps.
3. Choisir une livraison et son critère d’acceptation. Pendant le travail, noter le chemin, la commande et le résultat réellement observé. Identifier les déclarations reprises d’un tiers et les inconnues.
4. À la clôture, actualiser l’état opérationnel si la livraison le change. Ajouter au journal une entrée datée avec contexte, décision, preuve, limite et prochaine action. Lier le commit quand il existe. Une session doit pouvoir reprendre depuis cette seule action.

## Préparer une livraison Git

1. Lire l’état local et la branche. Si une branche distante de suivi existe et que l’arbre est propre, synchroniser en avance rapide via l’opérateur Git. Si l’arbre contient le travail de ZCode, inventorier les lots et conserver ses changements.
2. Examiner le diff du lot et les fichiers nouveaux par chemin. Séparer, par exemple, un correctif de capture, un changement de risque et une passation documentaire. Vérifier l’intention derrière les suppressions.
3. Pour une première publication, contrôler aussi l’historique déjà suivi. Vérifier par nom les configs privées, clés, bases SQLite et fichiers WAL. Une entrée dans .gitignore ne retire pas un fichier déjà suivi. Arbitrer le traitement d’un historique sensible avant de choisir la branche à publier.
4. Tester sur une copie isolée lorsque la suite écrit des données. Donner la commande, la version Python, les exclusions et le résultat. Transmettre à Hermes le périmètre exact, les tests et la destination. Après publication, comparer l’identifiant du commit local à celui de la branche distante.
5. Si la destination manque, consigner la situation. Distinguer la copie sur le PC, le commit local, la copie distante et la sauvegarde des bases. Chaque élément a sa propre preuve de restauration.

## Réunir le comité

| Expertise | Question déclenchante | Preuve attendue |
|---|---|---|
| Architecture et exploitation | Quel composant a produit cet événement ? | Version du Bridge, mode de l’EA, topic et horodatage |
| Données et qualité | Peut-on reconstruire la même barre ? | Requête SQL, clé, fenêtre UTC, doublons et trous |
| Recherche quant | L’avantage persiste-t-il hors échantillon ? | Découpage chronologique, référence, coûts, taille d’échantillon |
| Exécution et risque | Le système s’arrête-t-il réellement au seuil ? | Test en simulation et trace de l’ordre refusé |
| Qualité logicielle et Git | Peut-on reproduire et restaurer la livraison ? | Diff ciblé, tests, révision et point de retour |
| Documentation et mémoire | Un autre opérateur peut-il reprendre ? | Décision, preuve, réserve, prochaine action |

Inviter les rôles pertinents. Ajouter un spécialiste si une question reste sans propriétaire. Nommer un rapporteur. Recueillir la meilleure objection et définir l’essai qui départage les avis. Enregistrer une seule décision, avec la réserve minoritaire si elle change le prochain test. Un avis externe doit porter le nom de son auteur réel.

## Confier une recherche à Gemini Deep Research

> Étudie les méthodes de validation hors échantillon pour un signal intraday GBPUSD filtré par session. Privilégie les sources primaires. Pour chaque méthode, donne la source datée, l’hypothèse qu’elle teste, le biais qu’elle laisse possible et les données nécessaires pour l’appliquer. Termine par un protocole reproductible qui intègre spread, glissement, chevauchement des observations et changement d’heure Londres/New York. Indique quelles conclusions exigent nos données locales.

Rapporter les références et le protocole. Le comité quant transforme une hypothèse en un essai local identifié. Pour évaluer l’ancien projet, utiliser la même démarche sur un seul module, avec contrat d’entrée/sortie et mesure sur le même jeu de données, avant toute fusion.

## Répartir le travail entre les outils

| Demande de Søn | Outil à privilégier | Ce qui revient dans le projet |
|---|---|---|
| « Reformule » ou « résume » | ChatGPT Instant | Texte court, décision si nécessaire |
| « Prépare la session » | GPT-6 Medium dans ChatGPT | Objectif, état lu et critère de fin |
| « Arbitre ces hypothèses » | GPT-6 High pour comparer les preuves | Décision et objection à tester |
| « Consolide ce lot sur le PC » | Codex dans Work, avec MiniPC2 si nécessaire | Diff, test et journal |
| « Implémente ce changement borné » | ZCode, avec une entrée, une sortie et un test décrits | Patch révisable |
| « Cherche les méthodes publiées » | Gemini → Deep Research avec Google AI Pro | Sources primaires datées et expérience proposée |

La disponibilité des modèles peut évoluer. Vérifier le sélecteur du compte avant de préparer une longue session. Références consultées le 29 novembre 2026 : [modèles ChatGPT](https://help.openai.com/en/articles/20001354), [usage ChatGPT et Codex](https://help.openai.com/en/articles/20001625), [Deep Research dans Gemini](https://support.google.com/gemini/answer/15719111?hl=fr).
