# Journal de reprise · PowerFlow V10

## 3 décembre 2026 — Lot ROTATION_M5_ET_ALERTES_V1

Débridage M5 8 forces (`forces_8` + `sdi_quality_8`/`sum8_8`) via `full_basket=True`, tags session DST réels. Rétrogradation `NOEUD_NAISSANCE` passif. 5 correctifs alertes Telegram : clearance affiche « Espace libre (aucun mur HTF devant) » au lieu du mur opposé, `telegram_light` ouvre 🟢 FENÊTRE OUVERTE quand `nearest_htf_dir is None` + `htf_walls_exist`, Mur collé HTF seulement, `telegram_conditions` reçoit `nearest_htf_dir` sans repli, doublon Bloc EU évité. Fusion symétrique `S9 <-> EURGBP_VETO`. Absorption V1 archivé hors dépôt (`D:\Backup_V10\labo_absorption\`). R9/R10 intacts, `observe_only=True`. **257 tests passés**.

## 3 décembre 2026 — Absorption V1, contrôle froid
Radar `observe_only=True` en statut PISTES, hors circuit Telegram. Collecte Double Aveugle sur LDN/OVERLAP jusqu’à n ≥ 30. Rejeu à la clôture exacte · 1 200 pas M5, aucun front, veto le 30/11 à 16 h 10 UTC. Les clôtures M5 des deux anciens cas étaient disponibles après l’instant évalué.

Sur la période Epps commune, M5 reste souverain sélectif hors OPEN_LDN, M1 reste Microscope W10, `NOEUD_NAISSANCE` passe en journal passif. Moratoire Double Aveugle maintenu. Exports dans `D:/Backup_V10/export_froid/`.

## 3 décembre 2026 — Ticket mobile autonome

Premier tir Telegram réel effectué avec le ticket frais du 03/12 à 06:49 Paris, 4 867 octets UTF-8. Les 38 tests ciblés Mobile Autopilot et Rotation Rangs sont verts, zéro skip. Suite complète : 1 901 réussis, 1 échec préexistant dans `test_v10_cpu_optimizations.py`, 3 skips ; pas de commit ni de push. Les quatre SHA-256 R9/R10 restent conformes ; Bridge, Cortex et Brief Flash conservent leurs PIDs. Le lanceur `D:/Backup_V10/V10_MOBILE_AUTOPILOT.bat` démarre la veille Paris.

## 3 décembre 2026 — Rotation Rangs V2.1

Le 2 décembre, D1 apparaît à 23 h 00 Paris avec le badge ROLLOVER. D1 et H4 sont en DERIVE_PARALLELE, M30 et M15 en ROTATION_COALITION. La recette couvre aussi le 27 novembre, le 1er décembre et la plage du 30 novembre au 2 décembre. La plage ne fait qu'une copie froide.

390 tests réussis, zéro skip. Le CSV léger comporte 23 colonnes. Le ticket local conserve les quatre rubriques et applique le plafond UTF-8 de 4 900 octets. Les quatre SHA-256 R9/R10 concordent. Aucun redémarrage live effectué.

## 2 décembre 2026 — Release Radar Forces Pures

Le moteur Radar lit W1/D1 → M1 en préservant l'identité de chaque TF. Les lectures W1 en chauffe restent marquées comme observations. `VOLUME_VWAP` et `ESCALIER_M5` servent au contexte ; l'armement repose sur les forces pures. Le correctif `❌ SI` place l'invalidation du bon côté du mur HTF. La lecture M30 distingue `AMORCE` et `SATURATION`, et `bloc_eu` H1 compare EUR et GBP à USD. Les exemples texte et Telegram dans `D:/Backup_V10/audit_forces_pures/` portent `VWAP_LDN 1.30211` et `VWAP_NY 1.30206`.

Douze suites ciblées : **447 tests réussis, zéro échec** sur bases SQLite temporaires. Le cas Cortex Digest préexistant a été corrigé dans son test par `warmup_ok=1` sur H1. Empreintes R9/R10 vérifiées dans `D:/Projet/V10` ; Bridge PID 27180 et Cortex PID 13344 actifs sans redémarrage. Rapports JSON et Carnet locaux exclus du commit.

## 2 décembre 2026 — Contre-audit Radar Lot 1

Correction de l'ordre désarmement/réarmement M5 et du sens INCURVATION M15. Replay sur `D:/Backup_V10/v10_closed_cold.db` en lecture seule, exporté vers `D:/Backup_V10/export_froid/radar_balises_2026-12-02.jsonl` : 16 balises ; 12:30 UTC M15 +1→-1, 12:35 UTC M5 nul→-1 jusqu'à 13:10 UTC, avec six effets d'état ultérieurs. Huit suites ciblées : 399 tests réussis, zéro échec. Modification locale des seuils de fraîcheur par TF intégrée ; routeur Telegram restauré à e89742d. Les rapports locaux et le Carnet restent hors publication.

## 2 décembre 2026 — Release Zone 1 · Balises Radar

`core/v10/v10_radar_balises.py` fonctionne avec `observe_only=True`. La veille est activée à la demande via `scripts/v10_brief_flash.py --watch --enable-balises`. La recette a utilisé `python -m core.v10.v10_radar_balises --replay 2026-12-02 --out-dir D:/Backup_V10/export_froid` sur la copie froide en lecture seule.

`pytest tests/test_v10_radar_balises.py tests/test_v10_brief_flash.py` a donné **122 tests réussis**. Le JSONL du 2 décembre contient 16 balises, zéro en Asie et les sept repères attendus. La confirmation M1 de 12 h 12 suit le réarmement M5 de 12 h 10. La réserve M15/M5 laisse une place au contact VWAP de 14 h 05. Heures de Paris.

## 2 décembre 2026 — Release Brief Flash V10

Audit Tour de Contrôle validé pour `scripts/v10_brief_flash.py`. La ligne Telegram `✘ SI` utilise une invalidation structurelle du bon côté du prix. La fiche et Telegram affichent le VWAP jour M5 ±1σ, le POC M1 et le VolZ M5. Le mode `--watch` publie la fiche atomiquement après les clôtures M15 et envoie aux créneaux Paris via `sendMessage`. Aucun appel à `getUpdates`.

Recette en observation seule. `pytest tests/test_v10_brief_flash.py` a donné **77/77 tests réussis**, dont un cycle `--watch --once` avec envoi simulé. Le dry-run a utilisé une copie froide en lecture seule. La release Git ne requiert aucune intervention sur Bridge ou Cortex.

## 2 décembre 2026, 13 h 09 Paris — Brief Flash Telegram mobile

Le dry-run a produit 8 lignes Telegram et un feu jaune pour une amorce avec M1 à contre-sens. Le WMR Fix apparaît à 16 h 45 Paris. Les 58 tests ciblés couvrent les trois feux, les seuils, l’heure d’été et le rendu de la fiche. La fiche complète compte 34 lignes et sa comparaison sur la même copie SQLite est identique octet pour octet. Les empreintes R9 et Risk Shield R10 concordent. La recette a utilisé le mode observation seule, sans envoi Telegram ni intervention sur les processus live.

## 2 décembre 2026, 11 h 54 UTC — Audit Brief Flash V10

Codex a appliqué les quatre constats dans le worktree `v10-brief-flash` sur la base `3c154ae`. Le repère intraday à 1,9 pip est resté distinct du mur HTF le plus proche à 22,7 pips. La fiche a qualifié le M30 de « CONTRE H4 (hors extrême) » et l’aperçu Telegram a affiché les écarts G-U de H4 à M5 et le statut du panier.

`pytest tests/test_v10_brief_flash.py` a donné 34 tests réussis. `python scripts/v10_brief_flash.py --dry-run` a lu la copie native de la base live ouverte en lecture seule. La clôture M1 de 11 h 54 UTC avait 0,45 minute de retard. Les empreintes des trois fichiers R9 et du Risk Shield R10 concordent avant et après.

## 2 décembre 2026 — Release Lot 1 « Vérité & Santé »

**Validation.** Suite ciblée : **284 passed**. Rejet des clôtures futures `> 120s`, TTL des vetos, tri déterministe des clôtures simultanées `H4 -> M1`, collisions UTC visibles et mode quantile `hourly_utc`/`global_fallback` dans le cockpit HTML. Health check SQLite en `mode=ro` et ledger news protégé.

**Diagnostic forming.** Dans `v10_forming.db`, le volume évolue en intra-bougie mais les huit forces SDI restent figées jusqu'à la clôture : lecture SDI strictement sur `Closed`.

**R9.** SHA-256 inchangés : `ea/V10_EA.mq4` `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c` ; `ea/V10_EA.ex4` `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f` ; `core/v10/v10_bridge_v11.py` `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`.


## 30 novembre 2026 — 21h28 UTC / 22h28 Paris

Archives #2 (23/11, fallback M30) et #3 (27/11, ELIGIBLE FULL, addendum Domino AUD/NZD/GBP → CAD/USD/JPY) consignées dans le Carnet ; compteur Double Aveugle maintenu à **1/10**. Les pistes d'imbrication multi-TF et de coalitions restent des **PISTES**, avec IDENTITÉ TF stricte et quarantaine V8/V9. Fiches HTML autonomes archivées et création de la skill `powerflow-v10-imbrication-coalitions` signalées dans la passation, mais artefacts non localisés dans `docs/V10/` ni dans les skills du dépôt lors de cette vérification. Prochaine vraie Séance #2/10 ciblée sur `2026-07-07` ; cette date précède l'entrée et demande clarification. Trois SHA-256 R9 inchangés (voir `STATE.md` du poste de travail).

## 29 novembre 2026 — Reprise de ZCode par GPT

**Objet.** Rendre la reprise possible depuis le dépôt après une interruption. Le mandat de Søn, les méthodes et les points ci-dessous restent lisibles sur Windows et dans un autre outil. [Mandat](MANDAT.md) · [Méthodes et comité](METHODES.md)

| Sujet | Observation et preuve | Décision ou question ouverte |
|---|---|---|
| Poste | Remote Desktop Commander a signalé MiniPC2 en ligne. Le shell a ouvert V8 avec son profil. Le dépôt contrôlé est bien D:\Projet\V10. | Fixer explicitement la racine avant une commande. |
| Git | Au début de la reprise, `git status --short -uall` indiquait 26 fichiers suivis modifiés, une suppression et 15 fichiers nouveaux. Branche master, commit 644aa3a, aucune destination dans `git remote`. | Préserver les lots de ZCode et vérifier leur contenu avant publication. |
| GitHub | Le connecteur a listé V6. La recherche ciblée sur PowerFlow_V10, nommé dans pyproject.toml, n’a retourné aucun dépôt accessible. `git ls-tree -r --name-only HEAD -- config/dashboard_certs/key.pem` retourne ce chemin. | Conserver V6 séparé. Déterminer la destination privée de V10 et le traitement de la clé présente dans l’historique avant le premier envoi. |
| Capture GBPUSD | Requête rejouée en lecture seule sur les tables de base closed_* avec `WHERE symbol = 'GBPUSD'`. M1 4 405, M5 1 373, M15 682, M30 564, H1 484, H4 420, D1 305, W1 0. Total 8 233. | La procédure déploie huit graphiques sur six unités de temps, dont trois graphiques M1. D1 et W1 demandent une source identifiée si leur mise à jour en direct est attendue. |
| Exécutable MT4 | ea/V10_EA.ex4 existe, 44 864 octets. La présence du fichier se vérifie indépendamment du chargement de l’EA dans le terminal. | Relever version chargée et log MetaEditor/MT4 au déploiement. |
| Réception ZeroMQ | scripts/v10_health_check.py traite l’absence de message comme un succès. Le chemin des ticks du Bridge v11 construit tick_time_ms à partir de bar_time. | À T0 UTC, relever la dernière barre. À la prochaine clôture GBPUSD, conserver le message closed.m1, retrouver la même clé et le même prix en base, puis retrouver l’événement côté Cortex. Vérifier séparément forming.m1 et deux ticks distincts de la même minute. |
| Recherche quant | scripts/v10_shadow_edge_overlap.py cible EURUSD, USDCHF et AUDUSD avec un seuil actuel de 25. La doctrine cite 382 trades, 58,1 % et +298 pips avec un seuil de 15. | Identifier l’ancienne révision, la période et son registre de trades. Pour GBPUSD, réaliser un test chronologique réservé après spread et glissement. |
| Calendrier | PROCEDURE_LANCEMENT.md annonce le dimanche 29 novembre à 22 h UTC (23 h à Paris). L’en-tête de STATE.md vise le lundi 30 novembre à 08 h UTC (09 h à Paris). | Horodater séparément la capture de dimanche et la recette de lundi. Aucun déploiement ni ordre déclenché dans cette session documentaire. |

**Conservation.** Lancer `python scripts/v10_session_checkpoint.py` après une livraison locale. Il écrit une archive datée dans `reports/passations/`. Elle contient les fichiers de code, EA, tests et documentation modifiés dans son périmètre, un manifeste SHA-256, les suppressions et la révision de départ. Pour restaurer, repartir d’une copie du commit indiqué, y reporter le contenu de `files/`, vérifier les empreintes et appliquer la liste `deleted` dans cette copie. Les bases, configurations privées et données runtime ont leur propre cycle de sauvegarde. Cette archive réside sur le même PC.

**Prochaine action.** Sur le lot capture de ZCode, reproduire un message GBPUSD de bout en bout dans un environnement de test avec le Bridge v11. À l’ouverture du marché, refaire cette recette avec une vraie clôture M1, conserver les deux preuves et actualiser STATE.md. Le passage du paper au micro-lot relève d’un jalon distinct avec R10 et un résultat GBPUSD mesuré.

**Format de la prochaine entrée.** Date UTC, objectif, décision, preuve reproductible, limite, prochaine action et révision si disponible.

### Recette réalisée sur le poste

- **Suite du projet.** 1 403 tests réussis, 3 ignorés, 6 avertissements, 45,58 s. Les trois tests ignorés concernent ib_insync absent et deux scénarios sans signal directionnel. Des avertissements portent sur le décodage de sorties de sous-processus Windows.
- **Périmètre.** Copie du code local et snapshots des neuf bases SQLite dans un dossier de test dédié sur D:. Configurations privées exclues. Python 3.14, pytest 9.0.3, V9_EXECUTION_ENABLED=0. Module MetaTrader5 rendu indisponible dans le processus de test. La suite utilise ses chemins simulés et de repli. Pour rejouer dans cette copie : `python -c "import sys,pytest; sys.modules['MetaTrader5']=None; sys.exit(pytest.main(['tests/','-q','-m','not v10_live','--tb=short','--color=no']))"`. Définir TMP et TEMP dans un répertoire de test simple sur D:. Le premier essai dans un dossier temporaire contenant # produisait des erreurs SQLite ; il a été interrompu et remplacé par l’exécution ci-dessus.
- **Trace locale de cette exécution.** `reports/passations/pytest-20261129-reprise.txt`. Le résultat concerne la copie de travail incluant les changements ZCode.
- **Contrôle des outils de session.** Un dépôt témoin a servi à vérifier la lecture seule si la base manque, le filtrage GBPUSD, un lancement depuis un autre dossier et la restitution octet pour octet d’une modification et d’un ajout avec une suppression consignée.
- **Compétences.** Les trois procédures de reprise, Git et comité sont accessibles à tout agent par AGENTS.md. L’installation personnelle dans l’application GPT reste en attente, son service étant inaccessible depuis la session.

## Connexion GitHub privee — 29 novembre 2026
Depot PowerFlow_V10 configure sur origin. Premiere publication sur main depuis le code courant, avec historique anterieur conserve localement sur archive/pre-github-20261129. Bases, fichiers runtime et configuration privee exclus. GPT est mandate pour les commits cibles et les publications apres verification. scripts/v10_git_push.ps1 publie la branche courante et compare le commit distant. Ce fonctionnement intervient pendant les sessions, sans tache horaire autonome. Les bases necessitent une sauvegarde distincte.


## 29 novembre 2026 — Collaboration

Circuit partagé documenté pour ZCode, Gemini et Codex. Prochaine action : ouvrir le premier lot dans un dossier dédié.


## 2026-11-29T15:20:19+00:00 — Codex : recette isolée et lot réservé ZCode

**Objectif.** Pré-ouverture GBPUSD sur Bridge v11, avant gel du 29 novembre à 21:00 UTC / 22:00 Paris. Base origin/main `2f3d2994c1eb4e8ca9453454ca869c3af2fcf3eb`, racine vérifiée D:/Projet/V10. Branche `codex/v10-preouverture-zcode-20261129`, dossier `C:/Users/User/.codex/worktrees/v10-preouverture-zcode/V10`. Le journal de main reste inchangé ; cette réservation est portée par la branche dédiée.

**Preuve.** [Passation et périmètre exact](../preouverture/20261129/PASSATION_ZCODE.md), [console brute UTC](../preouverture/20261129/console-02.txt), [commandes](../preouverture/20261129/COMMANDES.ps1). À 15:16:51 UTC, reproduction réussie sur copies exactes de code et bases vides construites à partir des schémas lus en mode ro. Closed et forming reçus par TCP et publiés ; deux ticks distincts de la même minute s'écrasent : une seule ligne finale. Check ZeroMQ silencieux et sans publisher : True ; main du health check : retour 0, ALL CHECKS PASSED. Harnais final rejoué à 15:19:11 UTC, assertions de reproduction PASS. Ce PASS confirme les défauts, il ne valide pas de correctif. Aucun test de non-régression produit annoncé vert ; aucun changement produit réalisé.

**Décision.** Préparer le lot, sans déployer ni fusionner main. ZCode est autorisé à corriger seulement core/v10/v10_bridge_v11.py, scripts/v10_health_check.py, STATE.md, et créer tests/test_v10_bridge_v11_preopening.py et tests/test_v10_health_check_zmq.py ; compléter ce journal à la livraison. Le dossier de preuves reste la référence. Aucun travail ZCode lancé par cette session.

**Limites.** Prix à zéro en base et payloads closed/forming sérialisés en chaînes constatés dans cette recette, hors correctif borné. Cortex, MT4 et exécution broker non démarrés ; V9_EXECUTION_ENABLED=0. Les empreintes R9 de référence sont consignées avec les conventions LF/CRLF et SHA-1 Git / SHA-256 du texte HEAD. STATE reste à corriger sur cette branche par ZCode. Les anciennes métriques de suite complète ne constituent pas une validation de ce lot. DECISIONS_LOG.md au chemin historique est absent ; ce journal porte la passation conformément aux méthodes actuelles.

**Prochain geste.** ZCode implémente les deux corrections et les références/empreintes STATE, retourne le diff limité et les tests verts. Codex revoit avant intégration. Une validation réelle MT4 → Bridge → consommateur reste nécessaire après correction ; aucun ordre broker n'a été exécuté par cette recette.


## 2026-11-29T15:53:00Z — Codex : revue finale pre-ouverture

**Objectif.** Revoir le lot ZCode, verifier R10 et IDENTITE TF, tester avant integration main.
**Corrections.** Cortex : anciennes references latest_forces remplacees par un acces TF explicite ; historiques et regimes separes ; garde observe_only aux entrees decision/paper. Deux tests ajoutes : chemin _process_message (forming/closed/ticks et doublons), separation H1/M1 sans decision ni paper.
**Preuve.** Tests cibles : 21 passed en 5.86 s. Suite isolee : 1266 passed, 161 skipped, 5 warnings en 20.57 s ; MetaTrader5=None, V9_EXECUTION_ENABLED=0, TMP=TEMP=D:/v10tmp. 161 tests ignores : 160 faute de v9_forces.db dans le worktree et 1 faute du module ib_insync. R10 inchange.
**R9.** ea/V10_EA.ex4 : 2ffab2884a9b235eb4e4cd07caf3fb27ca54a3a7cb0d304e8bdb88df55dc8f2a (empreinte fournie). core/v10/v10_bridge_v11.py : 80413a930df5ec8ecde0dc26ad1d998188bd09c3d23fcc6f1f0f9ea6ffc473df (octets LF apres patch). HEAD final se resout par git rev-parse HEAD apres publication ; auto-reference SHA litterale impossible dans son propre commit.
**Recette.** Simulation/Paper [x] · Capture live [ ] · Broker [ ]. Aucun deploiement ni ordre reel. Ce soir : ReplayOnInit=false ; Cortex observe_only=True.
**Perimetre.** scripts/v10_init_dbs.py contient un correctif additionnel _migrate_ticks necessaire aux nouveaux tests ; inclusion autorisee par Son avec les preuves du commit 62a540d. Le commit anterieur 62a540d porte les preuves de preouverture hors liste produit.
**Prochain geste.** Apres resolution du perimetre, commit cible, integration main, publication par scripts/v10_git_push.ps1 et comparaison HEAD/origin/main ; ensuite recette live a l'ouverture.


## 30 novembre 2026 (12:17 UTC / 13:17 Paris) — Lot Documentaire Complet + Coffre-Fort + Fix Colonne Gap

**Objectif.** Finaliser la documentation de référence (coffre-fort), corriger l'ambiguïté colonne Gap, figer l'architecture 3 terminaux MT4, valider l'Étape 0 SDI.

**Preuve.**
- `scripts/v10_audit_sdi_and_replay.py` : colonne `Gap` remplacée par `G-U` (f_gbp - f_usd, signe conservé) + `Panier` (fatman_gap Max-Min) — lecture seule `mode=ro` respectée, IDENTITÉ TF stricte (`closed_h1`, `closed_m30`, `closed_m15`, `closed_m5` séparés).
- `docs/V10/coffre_fort/CHARTE_ET_OBJECTIFS.md` — Identité Søn, engrenage psychologique, 5 lois, 4 sas, 5 mots-clés, plan 3 phases.
- `docs/V10/coffre_fort/FICHE_MON_EDGE.md` — Comparaison backup/live M1/M5/M15 (maxΔ=0.00), repères affichés 30/50/70, effet session à confirmer, 3 piliers, 5 mécaniques, 5 pièges.
- `docs/V10/coffre_fort/PROTOCOLE_REPLAY_4TF_WORKER.md` — Architecture 3 terminaux MT4, commande génération, pont Gemini Pro Worker #2, prompt maître complet.
- `STATE.md` — Horodatage 2026-11-30 12:17 UTC / 13:17 Paris, architecture cible 3 terminaux, Projecteur 4-TF + Worker #2, SHA-256 réels inchangés ; `e9a2f743` est une référence antérieure.

**Décision.** Documentation de référence dans le coffre-fort. Architecture 3 terminaux à valider lors de la recette live.

**Limite.** Recette réelle MT4 → Bridge → DB → Cortex requise à l'ouverture avant confirmation UTC live de bout en bout.

**Prochaine action.** Déploiement Lundi 08:00 UTC — 3 terminaux MT4, Bridge v11, Cortex observe_only, Health check T+5min.


## 30 novembre 2026 (13:26 UTC / 14:26 Paris) — Comité d'Experts : Moratoire Anti-Codage + Doctrine Probabiliste + Architecture Miroir

**Rapporteur.** Siège 7.
**Objection.** Siège 3 — Prématurité du codage de règles empiriques sans confrontation statistiquement significative.
**Test départageant.** 10 séances Double Aveugle (Rituel Double Aveugle documenté dans `CARNET_EXEMPLES_LECTURE.md`).

**Délibération.**
- Les "Règles Empiriques" de `FICHE_MON_EDGE.md` sont **rétrogradées** en **"Hypothèses & Pistes Contextuelles en cours de calibration"** — aucune loi absolue, probabilités conditionnées au contexte.
- 3 briques de grammaire formalisées : (1) Provenance force (>70/<30/30-70), (2) Croisement vs Repulsion/Rejet (point rencontre M15), (3) Ancrage zones HTF (W1/D1/H4 + cohérence panier).
- Création `CARNET_EXEMPLES_LECTURE.md` — journal vivant au format Rituel Double Aveugle (Date | Contexte HTF | Lecture Søn à froid | Digest Forensique MFE/MAE | Ce que l'exemple affine). Initialisé avec 2 exemples réels (27/11 et 30/11 matin).
- Création `PROTOCOLE_COMPRESSEUR_FORENSIQUE_DB.md` — Architecture Cognitive en Miroir à 2 étages :
  - Étage 1 : Worker Compresseur Forensique (Gemini secondaire + exécution Python sur **COPIE FROIDE** `v10_closed.db`/`v10_forming.db` via `D:\Backup_V10\`, JAMAIS WAL actif, JAMAIS secrets).
  - Étage 2 : Tour de Contrôle Maïeutique (compte principal, privé des .db bruts) → filtre lecture Søn par questions ciblées → confronte `[DIGEST FORENSIQUE QUOTIDIEN]` (≤45 lignes) → nourrit Carnet.
- Mise à jour `PROTOCOLE_REPLAY_4TF_WORKER.md` → **Projecteur 3 Optiques** (`--mode all|htf|intraday|scalp`) : Optique 1 Macro (W1/D1/H4), Optique 2 Intraday (H1/M30/M15/M5), Optique 3 Microscope Scalp (M15/M5/M1 — gâchette sur zone HTF uniquement, PAS de ping-pong IA en live) + Mini-fiche 8-TF (0 token image).
- SHA-256 verrouillés dans `STATE.md` (EA.mq4, EA.ex4, bridge_v11.py).

**Décision.** **Moratoire Anti-Codage Prématuré / Doctrine Probabiliste** actée. Aucune règle ne durcit en code avant 10+ confrontations dans le Carnet. Flux opératoire : Projecteur 3 Optiques → Worker Visuel #2 (live) + Worker Forensique DB (autopsie froide) → Tour de Contrôle Maïeutique → `CARNET_EXEMPLES_LECTURE.md`.

**Réserve.** Siège 2 — Vigilance sur sur-interprétation microstructure / bruit M1.

**Prochaine action.** Alimenter Carnet sur 10+ séances (Double Aveugle) avant toute promotion en règle codifiée. Déploiement Lundi 08:00 UTC inchangé.

## 2026-11-29T17:09:17Z — Correctif monitor v11
Correctif du busy-wait 100% CPU dans scripts/v10_monitor.py : recv_multipart() attend RCVTIMEO=1000 ; bloc duplique supprime. Validation ciblee : 23 passed (tests/test_v10_monitor_v11.py, PYTHONUTF8=1). Aucun ordre broker ni recette d'ouverture.

## 2026-11-29T22:03:00Z — Lot CPU/IO Bridge v11 et Cortex Live

Flush SQLite 1000 ms ; `disk_queue_enabled=False` ; commit seulement si `_dirty` (forcé à l'arrêt) ; Cortex ZMQ en réception passive. Tests ciblés : 29 passed. SHA-256 Bridge : 7b03b850dc945f20e6c9532566ce4c8976df2fcd903063b8af644f569bc86304. Prochain geste : recette de capture live en lecture seule.

## 2026-11-29T22:14:26Z — Recette témoin live GBPUSD

Capture live [x] | Simulation/Paper [ ] | Execution Broker [ ]. Health check `--require-live` : code 0, ALL CHECKS PASSED ; Bridge TCP ouvert. SQLite en mode `ro` : `closed_m1` GBPUSD `(1795997460, 1.30987, 1.3101, 1.30987, 1.31006, 65.3368, 6.367, 80.2525, 26.540682310532144)` ; `closed_m5` `(1795997100, 1.31004)` ; `forming_m1` `(1795997520, 1.3101, 1.3101, 1.31005, 1.31005)`. Deux ticks distincts après le seuil : `(1795990368131, 1.3101, 1.31116, 1.31063, 106, 59.7408)` et `(1795990287635, 1.30987, 1.31138, 1.31062, 151, 65.1247)`, horodatages monotones en ordre décroissant. Log `[CORTEX_RX]` : `closed.m1 bar_time=1795997460 close=1.31006` et `closed.m5 bar_time=1795997100 close=1.31004`, concordants avec SQLite. `bar_time` est en heure serveur broker GMT+2, soit +7200 s par rapport à UTC ; les retards négatifs du health check M1/M5 viennent de cet écart. Verdict : GO capture live ; aucune exécution broker.

## 2026-11-30T07:58:11Z — Validation finale EA / Bridge sur main

**Décision.** Verrouiller les sources EA et Bridge avec le binaire EA recompilé ; `MODE_CLOSED` est limité à un envoi réussi par barre clôturée et `ToISO8601UTC` ne retranche plus l'offset déjà appliqué par les appelants.
**Preuve.** Racine `D:/Projet/V10`, branche `main` ; EX4 du 30/11/2026 07:50:29 UTC, MQ4 du 30/11/2026 07:49:59 UTC. `CLOSE_WAIT=0` sur :31685 ; `pytest -q tests/test_v10_bridge_v11_preopening.py` : 10 passed ; health check `--require-live` : code 0 avec `PYTHONUTF8=1`. SHA-256 locaux : MQ4 `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c`, EX4 `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f`, Bridge `81edc0cc516207ec57854c32e23bf378d3c51fefdcd98ea042d53f9eb03fbbb4`.
**Limite et prochain geste.** Le health check montre encore des barres M1/M5 futures ; vérifier la version EA effectivement chargée dans MT4 et la normalisation UTC des nouvelles barres. Publication ciblée sur main après cette entrée ; révision à relever par `git rev-parse HEAD`.

## 2026-11-30T14:36:00Z (15h36 Paris) — Lot Lexique Grammaire Vivante + Maj Coffre-Fort

**Objectif.** Créer `LEXIQUE_GRAMMAIRE_VIVANTE.md` (8 lentilles issues audit V8/V9 + Søn + Deep Research Fatman/Fatboy) et mettre à jour le coffre-fort (4 fichiers) + traces système.

**Preuve.**
- Créé : `docs/V10/coffre_fort/LEXIQUE_GRAMMAIRE_VIVANTE.md` (Doctrine probabiliste, IDENTITÉ TF stricte, Moratoire 10 séances Double Aveugle, 8 lentilles, quarantaine V8/V9)
- Maj `FICHE_MON_EDGE.md` : lien lexique + référence 8 lentilles (statut pistes/vocabulaire vivant)
- Maj `CARNET_EXEMPLES_LECTURE.md` : modèle entrée Double Aveugle enrichi (3 champs : Coalitions & séparation TF <, Vélocité/Ouverture fenêtre, TF en avance vs TF menteur)
- Maj `PROTOCOLE_COMPRESSEUR_FORENSIQUE_DB.md` : Prompt Maître Worker Forensique étendu (coalitions USD/JPY/CAD + EUR/GBP, nœud à 3 GBP/EUR/USD, vélocité ouverture, 3 réactions zone HTF)
- Maj `STATE.md`, `docs/V10/poste_de_travail/JOURNAL.md`, `docs/V10/DOCUMENT_STATUS.md` : trace 30/11 baseline `eabf0760`, audit V8/V9 + création lexique + Google Doc miroir

**Décision.** Coffre-fort documentaire complet. Architecture Miroir 2 étages + Projecteur 3 Optiques + Lexique 8 lentilles = triptyque opératoire verrouillé.

**Prochaine action.** Déploiement Lundi 08:00 UTC — 3 terminaux MT4, Bridge v11, Cortex observe_only, Health check T+5min. Alimenter Carnet sur 10+ séances Double Aveugle avant toute promotion en règle codifiée.

## 2026-11-30 — Correctif MemoryError Bridge / Fatman

`MemoryError` après 6h16 ; trou de capture de 17 min (1020 s) autour de 16:35 UTC. SHA Git Fatman mis en cache ; suivi EA Bridge borné. Revue ciblée : 11 tests passés, `CLOSE_WAIT=0` sur :31685. SHA-256 du code et du test consignés dans `STATE.md`.

## 30 novembre 2026 (16:49 UTC / 17:49 Paris) — Comité d'Experts : Validation Séance #1/10 + Passage 8→12 Lentilles

**Rapporteur.** Siège 7.
**Objection.** Siège 3 — Test départageant < 5s (seuil de validation).
**Test départageant.** 9 séances suivantes documentées en 3-5 lignes à froid (Rituel Double Aveugle).

**Délibération.**
- **Séance #1/10 Double Aveugle** : VALIDÉE par le Comité (période 27 → 30 novembre 2026 ; chiffres consignés dans les notes de séance, DB non contre-vérifiées dans ce lot documentaire).
- **Passage 8 → 12 Lentilles Vivantes** : L9 Cascade Potentiel, L10 Extrêmes Dynamiques & Mur Prix, L11 Divergence Dual-Force & Rotation Panier, L12 Volume M5/M1 & Microscope Extrême→Extrême — documentées sur la séance 30/11, au statut PISTES probabilistes.
- **Objection Siège 3** : Test départageant insuffisant (< 5s). Décision : exiger 9 séances supplémentaires documentées à froid (3-5 lignes chacune) avant relèvement objection.
- **Moratoire Anti-Codage** : MAINTENU — aucune règle ne durcit en code avant 10+ confrontations dans le Carnet (1/10 validée).
- **Réserve Siège 2** : Vigilance sur dédoublonnage pré-fix GMT+2 en lecture (règle d'hygiène ajoutée dans `PROTOCOLE_COMPRESSEUR_FORENSIQUE_DB.md` : `bar_time + durée ≤ created_at + 120s`).

**Décision.** Séance #1/10 validée. 12 Lentilles actées comme pistes. Moratoire maintenu. Prochaines 9 séances en Double Aveugle à documenter à froid. Synchronisation du Google Doc miroir déclarée par le Comité Experts.

**Prochaine action.** Alimenter Carnet sur 9 séances suivantes (Double Aveugle) avant toute promotion en règle codifiée. Déploiement Lundi 08:00 UTC inchangé.


## 2026-12-01 — Zone 1 : Vases 2+3 intégrés, Frontière d’Or maintenue

Lot local : `scripts/v10_news_ledger.py`, `scripts/v10_cockpit_pack.py`, `scripts/v10_tour_de_controle.ps1`, `tests/test_v10_cockpit_pack.py`.
Visibilité et mémoire pure : aucune règle binaire de trading, aucun ordre broker, R10 et Cortex inchangés. IDENTITÉ TF stricte ; source live ouverte uniquement en URI `mode=ro`, timeout 20 s ; analyses sur copie froide.
Ledger : schéma Faireconomy réel, offsets ISO préservés vers UTC, Europe/Paris avec fallback DST européen, conservation en panne réseau, publication atomique fsync + replace.
Cockpit Live/Replay unifié : normalisation GMT+2 selon marqueur non-NULL ou cohérence created_at, dédoublonnage par TF/UTC (UTC natif prioritaire puis created_at récent), sum8 350–450 sans rejet warmup_ok=0 sur H4/H1/M30/M15 et sans blocage sum8 M5. Lookbacks propres à chaque TF, ATR14 sur les 15 dernières barres closes, Prev D1/W1 sur la dernière barre close antérieure, MURS HTF unique, ledger lu une fois, TXT/CSV atomiques.
Preuve : `PYTHONUTF8=1; pytest -q tests/test_v10_cockpit_pack.py` : **43 passed (0.73 s)** ; bases exclusivement tmp_path, aucun réseau réel dans les tests.
Dry-run réel : news `--sync` code 0 (13 événements au total), cockpit `--live` code 0 ; `D:/Backup_V10/export_froid/cockpit_2026-12-01.txt` contient W1/D1/H4/H1/M30/M15/M5, ATR14 numériques, aucun N/A et un seul en-tête MURS HTF. Source live jamais écrite par ce lot.
R9 SHA-256 avant/après identiques : MQ4 `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c` ; EX4 `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f` ; Bridge `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`.

### Mini-audit Cortex Live — plan proposé, aucune implémentation

- Conserver `observe_only=True` et créer la branche observation avant tout moteur décisionnel ; en observation, ne pas initialiser PaperLearningLedger, stratégies, risk sizing ni embeddings. Aujourd’hui le constructeur initialise encore ces composants malgré le garde-fou décisionnel.
- Raccorder le capteur à `_process_message` sur forming/closed (Vase 1), avec clés `(symbol, tf)` validées, horodatage UTC canonique, forces séparées et distinction forming/closed ; les dictionnaires actuels sont seulement indexés par TF.
- Produire des mesures descriptives par TF : extrêmes dynamiques sur fenêtres bornées, écarts/vélocités et séquence AUD/NZD pour le domino, distances et groupes de forces <4 pts ; aucune traduction BUY/SELL/WAIT ni score de décision.
- Joindre le `macro_tag` du Vase 2 (Tier-1 ±15 min, fenêtres Fix), via cache ledger rechargé seulement à modification ; écrire un JSONL observation versionné hors data/, distinct du CoT décisionnel, avec provenance, qualité et UTC/Paris.
- Borner TF/devises/symboles, deques, file JSONL et HWM ZMQ ; dédupliquer/throttler forming, rotation/rétention disque, compteurs de pertes, fermeture en finally. Tester replay synthétique, isolation TF/symbole et endurance mémoire, sans DB live ni réseau.

Prochaine action : implémenter et tester ce capteur dans un lot séparé explicitement autorisé ; poursuivre les confrontations Double Aveugle, sans promotion en règle binaire.


## 2026-12-01 — Vase 4 : Cortex observateur durci

Les 15 points d'audit sont traités dans Cortex Live, l'observateur et ses tests. Mode observe_only=True : aucun ledger paper, RiskShield, stratégie, recalibrage, sizing ou embedding initialisé ; aucun répertoire CoT créé ni appel au bloc décisionnel. Dépendances décisionnelles chargées à l'usage, imports package sans mutation de sys.path.

Historiques bornés et listes blanches par (symbol.upper(), tf.lower()), une seule mise à jour par barre clôturée, rejet des doublons/retours temporels ; forming ne pollue aucun historique. Forces et métriques non finies/non numériques rejetées atomiquement avec compteur d'erreurs. SUM8 conservé sans arrondi, drapeau hors [350,450] uniquement H4/H1/M30/M15, aucun filtrage SUM8 M5/M1. Les percentiles plats ne génèrent plus de faux extrêmes par égalité.

JSONL : création paresseuse, rotation combinée jour UTC/taille et reprise du dernier segment, verrou unique rotation/écriture, comptage UTF-8 et LF, trois tentatives PermissionError, retrait du fsync par ligne. Écriture observateur séquentielle hors boucle asyncio, sans file non bornée ; ZMQ RCVHWM=1000, linger=0, suivi/annulation des tâches paper et fermeture en finally.

Macro : cache dernier état valide conservé en panne, signature (mtime_ns, taille), formats liste/events, ISO naïf interprété UTC, fenêtre explicite respectée, priorité TIER1 > WMR_FIX > ROLLOVER. En l'absence de fenêtres datées valides : WMR 15:45–16:05 Europe/London et rollover 16:00–18:00 America/New_York, DST via zoneinfo. Les fenêtres explicites du ledger restent prioritaires.

Configuration : CortexConfig.output_dir / news_ledger_path, variables V10_CORTEX_OUTPUT_DIR / V10_NEWS_LEDGER_PATH, replis locaux exports/cortex_observer/ et exports/v10_news_ledger.json. V10_CORTEX_OBSERVE_ONLY=1 par défaut. Lancement package : python -m core.v10.v10_cortex_live. Aucun redémarrage du processus live effectué.

Validation avec PYTHONUTF8=1 : observateur + cockpit 106 passed ; suite élargie (ajout cortex, cortex_enrich, cpu_optimizations, bridge_v11_preopening) 136 passed (13.42 s). Endurance 5 000 barres, rotation multisegment, isolation constructeur complet, LKG/DST, NaN/Inf, concurrence/retry Windows et fermeture testés. Aucun accès aux DB live de ce lot. Adaptation du seul test historique Cortex dans tests/test_v10_bridge_v11_preopening.py expressément autorisée par l'utilisateur.

R9 SHA-256 avant/après identiques : MQ4 dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c ; EX4 80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f ; Bridge f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc.

## 2026-12-01 — Vase 4 V2 · Cortex observateur statistique

Implémentation `dac7d3c760f906caba7caf8f73a673826753edfe` sur la baseline `f0b8553`. Le Cortex reste en `observe_only=True`.

1. Géométrie du panier avec quatre contrastes ILR à échelle SDI symétrique, dispersion avec et hors USD et compression hors USD à partir de cinq devises lorsque l’USD est à l’écart. Domino utilise des rangs médians et contrôle chaque devise individuellement.
2. Références de niveau par `(symbol, tf)` et créneau de Londres corrigé du DST. Capacité proportionnelle à la cadence, créneaux de quatre heures en H4 et repli global en D1/W1. Le JSON expose aussi l’heure UTC réelle.
3. Quantiles EWMA centrés et interpolés avec contrôle de la taille effective de Kish. Vélocités calculées sur des barres adjacentes et comparées à leur créneau. Persistance par côté de queue.
4. Verrou `forming.` et détections hors échantillon avant ajout de la barre clôturée. Les historiques, compteurs de clôtures et détections sont isolés par symbole et timeframe.
5. Frontière d’Epps en M1/M5 avec des métriques limitées à GBP/USD et à leur différentiel. Configuration des timeframes normalisée et vérifiée.

JSONL à descripteur persistant et écritures déportées hors de la boucle asyncio. Ledger indexé par intervalles, rechargé par empreinte et tolérant aux erreurs. Le calendrier DST de secours de la bibliothèque standard couvre le rollover du dimanche. Tests d’intégration live regroupés dans la suite Cortex existante.

Validation sous Windows avec `PYTHONUTF8=1`. Suite ciblée `146 passed`. Suite élargie `1603 passed, 3 skipped`, sur une copie de validation avec archive V9 locale et rapport historique du dashboard. L’endurance contrôle un maximum de 105 contextes sur 5 000 barres synthétiques.

Contrôle R9 inchangé. EA MQ4 `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c`, EA EX4 `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f` et Bridge `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`.

Le Bridge conserve le PID `49052`. Aucun redémarrage live déclenché. Aucun processus Cortex Live détecté aux contrôles avant et après.

## 2026-12-01 — Veilleur Telegram Zone 1

Routeur sans quota par défaut, plafond explicite rétrocompatible, alerte limitée à 05h00–22h00 Paris en CET et CEST. Message UTF-8 sur deux lignes avec horloges Paris/UTC/MT4, G-U, mur nommé et verdict clair. Cortex transmet les paramètres en `observe_only=True` ; les protections et cooldowns restent en place.

Tests ciblés : **41 passed**. Suite complète : **1703 passed, 3 skipped, 1 failed** (`test_cortex_observe_only_preserves_tf_identity`, `KeyError: 'gbp'`, échec historique préexistant). Trois SHA-256 R9 conformes à `STATE.md`, Risk Shield R10 inchangé. Bridge PID `49052`, Cortex PID `30660`, aucun redémarrage déclenché.

## 2026-12-01 — Intégration Zone 1 et Archive #06

Intégration `1ef0fe65a2716022f58f89dc71b61598d0d745b9` sur la baseline `bc16cb1`. Le registre couvre les huit devises, reclasse les événements historiques et écrit uniquement en cas d’ajout ou de correction de scope. Le cockpit affiche les périmètres CORE/BASKET sur le jour UTC.

Le digest lit le JSONL daté de l’Observateur, trie les segments, conserve la dernière occurrence par TF et heure de barre, et compte les erreurs de lecture. Les heures des événements sont en UTC. La frontière EPPS limite M5/M1 au volume, au spread, à la plage des clôtures et au macro tag. Le JSONL actuel de l’Observateur ne comporte pas de spread, affiché `N/D` en son absence.

Validation Windows avec `PYTHONUTF8=1`. Suite ciblée **169 tests passés** (cockpit, digest, Observer). Suite élargie **279 tests passés** (11 modules, dont Bridge préouverture, contrôles de santé, lecteur Fatman et spread). La recette PowerShell 5.1 avec commandes simulées couvre stderr, la continuation après échec du registre, le retour du code d’échec cockpit et l’entrée standard UTF-8.

Archive #06 au statut **PISTES**, hors compteur Double Aveugle maintenu à **1/10**. Bridge PID `49052`, démarré le 30 novembre 2026 à 18:02:57 (Paris), vérifié avant et après. Les trois SHA-256 R9 concordent avec la référence du bloc précédent.

## 2026-12-01 — Zone 1 · Durcissement du préchauffage Cortex V2

Préchauffage SQLite en lecture seule et interruptible, avec normalisation UTC et horaires broker GMT+2/GMT+3, validation avant dédoublonnage et isolation de chaque timeframe. Fenêtres M1/M5 de 10 et 20 jours. Plafond de 120 échantillons par créneau en M1 et de 300 pour les autres TF. En observabilité pure, le filtrage des messages précède leur décodage. Le heartbeat tourne dans une tâche dédiée et les contextes exposent le spread validé.

- Pytest avec Python 3.14 sous Windows avec `PYTHONUTF8=1` — `206 passed in 7.99s`. Le test M1 couvre 20 000 lignes source et contrôle un préchauffage inférieur à 2 s.
- Base réelle `data/v10_closed.db` en lecture seule — `0.364722300 s`, `{"d1": 282, "h1": 212, "h4": 294, "m1": 3730, "m15": 380, "m30": 300, "m5": 975, "w1": 200}`. `contexts_logged=0`, zéro JSONL créé. Bridge PID `49052` et Cortex PID `49712` présents avant et après le contrôle.
- SHA-256 R9 conformes aux empreintes certifiées
  - `V10_EA.mq4` — `dbe20a25f7b6f4b29a64ca47501870aef2d8125028f13d5eb47fa803a365a60c`
  - `V10_EA.ex4` — `80ae5c4c266ee70c3eb44b5f223a6f14867aa49db802b0ab614699035fb0776f`
  - `v10_bridge_v11.py` — `f9e72669e3364f7379464cff57ebed6b2a65a73c0acbd3758943782c2f902ddc`

## 2026-12-01 — Zone 1 · Mon Œil à Travers la DB

Le lot est limité à la lecture des clôtures, aux diagnostics par unité de temps et au veilleur en `observe_only=True`. Les fichiers R9/R10 et les processus live sont préservés. L'audit du Compte B sert de recette sur la copie froide certifiée.

La recette du 1er décembre donne 27 pins. Ouverture → clôture UTC pour les exemples calibrés. S1 H4 10h00 → 14h00, S4 M15 10h30 → 10h45, S5 M5 15h05 → 15h10, S6 M1 16h04 → 16h05 et S8 M5 10h45 → 10h50. S2 H1 et S3 M30 figurent aussi dans l'export. Le 30 novembre, la Chute Différentielle autonome ressort à la clôture M15 de 13h15 UTC.

La suite complète sous Windows avec `PYTHONUTF8=1` donne 1 539 réussites, 162 ignorés et l'échec préexistant du test historique du Bridge (`KeyError: 'gbp'`, référence `3655303`). Les 36 tests du lot passent, dont les tests DST, le préchauffage v2.0.0/W1, la reprise sur `PermissionError` et le worker Telegram simulé.

Reprise depuis `D:/Projet/V10/scripts/v10_ouvrir_oeil_db.bat` ou l'export froid daté. Conserver les exemples confirmés comme pistes et rouvrir séparément le test historique du Bridge si son contrat doit évoluer.
