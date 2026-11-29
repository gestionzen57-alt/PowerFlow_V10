# Journal de reprise · PowerFlow V10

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
