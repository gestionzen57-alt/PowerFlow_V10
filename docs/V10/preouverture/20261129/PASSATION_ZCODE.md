# Lot pré-ouverture GBPUSD — 29 novembre 2026

Recette terminée le 2026-11-29 à 15:16:51 UTC (16:16:51 Paris), avant le gel demandé de 21:00 UTC / 22:00 Paris. **Deux anomalies confirmées. Le flux complet n'est pas déclaré conforme.** Aucun ordre broker, aucun Cortex ni terminal MT4 lancé par cette recette.

## Base et dossier réservé

- Racine contrôlée : `D:/Projet/V10`, commande `git rev-parse --show-toplevel`.
- Base `origin/main`, fetch effectué : `2f3d2994c1eb4e8ca9453454ca869c3af2fcf3eb`.
- Dossier ZCode : `C:/Users/User/.codex/worktrees/v10-preouverture-zcode/V10`.
- Branche réservée : `codex/v10-preouverture-zcode-20261129`.
- La racine principale demeure sur `main`. Aucun changement de code, STATE ou journal dans cette racine. Les preuves locales sont dans son dossier ignoré `reports/preouverture-20261129/`.

## Preuves et reproduction

Le script `reproduce.py` et les commandes `COMMANDES.ps1` accompagnent ce dossier. Le journal brut intégral est `console-02.txt` ; `input.json` contient les quatre messages, `hashes.json` les empreintes, `summary.json` le résultat. Les schémas copiés sont dans `schemas/`. Les bases de test et les copies de code restent localement dans `D:/Projet/V10/reports/preouverture-20261129/run-02/`.

Python 3.14.5. Le script compare les sources avec le worktree, puis copie les octets exacts des fichiers de la racine dans un dossier de test. Les trois DB de production sont ouvertes uniquement avec `mode=ro` et `PRAGMA query_only=ON` pour lire `sqlite_master`. Les DB de test sont vides, recréées à partir de ces schémas ; aucune donnée de production n'est copiée. Les requêtes de preuve utilisent aussi `mode=ro`.

Vrais sockets TCP et PUB/SUB ZeroMQ sur loopback, ports alloués par l'OS : TCP 53901, PUB 53898 lors de cette exécution. Le harnais utilise les méthodes réelles `_handle_ea_connection`, `_process_message`, Fatman, DBManager, `_zmq_publish` et `_flush_loop`. Il installe lui-même les sockets pour éviter les ports et services de production. SHM, hot reload et OTEL désactivés, queue dans le dossier de test. Aucun test du démarrage CLI ou de Cortex dans cette recette. `V9_EXECUTION_ENABLED=0`, imports MetaTrader5/ib_insync/ibapi bloqués.

Première tentative `console-01.txt` arrêtée avant import du Bridge et avant accès DB : le checkout Git convertit LF en CRLF. La comparaison initiale octet à octet a correctement détecté cette différence. La seconde recette vérifie l'équivalence des sources après normalisation des fins de ligne et teste une copie strictement identique aux octets de la racine. Le SHA-256 du worktree CRLF avant correction vaut `91729e03c3461471be3961df692346db99d84d4b42d3c1b35b42b72d5d064a2b` ; ne pas le confondre avec celui du fichier effectivement testé.

## Anomalie 1 — écrasement des ticks

Quatre entrées : une closed M1, une forming M1, deux messages `mode=tick_velocity` distincts, `snapshot_id=audit-tick1/audit-tick2`, heures de capture 15:16:10 et 15:16:20 UTC, même `bar_time=1795965360` (15:16:00 UTC). Les deux ticks sont effectivement reçus durant la même minute UTC. Les deux identifiants de capture et valeurs de forces sont conservés dans la fixture d'entrée.

Le Bridge traite aussi le message forming M1 comme un tick. Il émet donc `closed.m1` une fois, `forming.m1` trois fois et `ticks.m1` trois fois. Les compteurs indiquent quatre messages reçus, trois ticks écrits, zéro erreur. **SQL ne retrouve qu'une ligne finale.**

Cause confirmée : `_build_tick_data` utilise `bar.bar_time * 1000` (ligne 922 de la version auditée) ; la PK de production est `tick_time_ms` ; `write_tick` utilise `INSERT OR REPLACE` (ligne 595). `capture_time`, `server_time` et `snapshot_id` ne départagent pas les ticks.

Requête exacte, exécutée après chaque message :

```sql
SELECT tick_time_ms,spread_points,f_gbp FROM ticks_m1_template ORDER BY tick_time_ms
```

Sorties brutes UTC :

```text
[2026-11-29T15:16:49.723+00:00] ROWS: []
[2026-11-29T15:16:50.145+00:00] ROWS: [[1795965360000, 10, 42.0]]
[2026-11-29T15:16:50.558+00:00] ROWS: [[1795965360000, 11, 61.0]]
[2026-11-29T15:16:50.969+00:00] ROWS: [[1795965360000, 22, 72.0]]
[2026-11-29T15:16:50.972+00:00] SQL: SELECT COUNT(*) AS row_count,COUNT(DISTINCT tick_time_ms) AS distinct_keys,MIN(spread_points),MAX(spread_points) FROM ticks_m1_template
[2026-11-29T15:16:50.972+00:00] ROWS: [[1, 1, 22, 22]]
```

## Anomalie 2 — faux positif ZeroMQ

`check_zmq` appelle `connect` (asynchrone), configure `RCVTIMEO=3000`, puis `recv_multipart(flags=zmq.NOBLOCK)` : le drapeau non bloquant contourne l'attente de trois secondes. `zmq.Again` renvoie `True`, même si aucun publisher n'écoute.

Deux vrais scénarios, sans mock de cette fonction : un PUB local silencieux ; un port TCP réservé mais non écouté, donc sans publisher. Puis exécution du vrai `main()` de health_check, avec toutes ses ressources redirigées vers les chemins/ports de test.

```text
[2026-11-29T15:16:51.004+00:00] HEALTH idle PUB result: (True, '✅ ZeroMQ: CONNECTED | No messages yet (normal if no EAs)')
[2026-11-29T15:16:51.004+00:00] HEALTH idle PUB elapsed_ms: 24.207
[2026-11-29T15:16:51.005+00:00] HEALTH endpoint: 127.0.0.1:53927, reserved TCP port, NOT listening, no ZMQ publisher
[2026-11-29T15:16:51.010+00:00] HEALTH absent PUB result: (True, '✅ ZeroMQ: CONNECTED | No messages yet (normal if no EAs)')
[2026-11-29T15:16:51.010+00:00] HEALTH absent PUB elapsed_ms: 5.019
  ✅ ALL CHECKS PASSED — V10 READY FOR DEPLOYMENT
[2026-11-29T15:16:51.019+00:00] HEALTH main RETURN_CODE: 0
```

## Empreintes R9 — version de référence testée

`git rev-parse --show-object-format` retourne `sha1`. L'identifiant natif du commit est **`2f3d2994c1eb4e8ca9453454ca869c3af2fcf3eb`**, et non un SHA-256. Pour satisfaire la demande de trois SHA-256 sans changer le sens de Git, le premier ci-dessous est le SHA-256 du texte ASCII de cet identifiant, **sans CR/LF**, obtenu avec `hashlib.sha256(head.encode('ascii'))` après `.strip()`.

| Objet | SHA-256 |
|---|---|
| Texte canonique de `git rev-parse HEAD`, ASCII sans CR/LF | `5d4c35901f48e6556a4ea880b7c89383c93a0869ff555d28846f04d72a6dde4c` |
| Octets de `D:/Projet/V10/ea/V10_EA.ex4` | `2ffab2884a9b235eb4e4cd07caf3fb27ca54a3a7cb0d304e8bdb88df55dc8f2a` |
| Octets de `D:/Projet/V10/core/v10/v10_bridge_v11.py` | `62cc83e8fcb1757e1ed55bb869a897ffb96ea502078e30aced7333ca8882a74a` |

Ces empreintes identifient la référence AVANT correctif. ZCode doit recalculer le hash du Bridge après son patch. Dans STATE, nommer explicitement le commit de référence audité, sans prétendre que le commit qui contient STATE peut contenir son propre hash final.

## Périmètre exact confié à ZCode

1. `core/v10/v10_bridge_v11.py` : corriger uniquement la conservation de ticks distincts dans une même minute, avec une identité temporelle qui ne soit pas simplement celle de la bougie. Compatibilité avec la PK de production et test de collisions ; aucune écriture sur une DB de production.
2. `scripts/v10_health_check.py` : attente bornée réelle d'un message ZeroMQ ; absence de message = réception non validée et statut global non vert, même si le socket est configuré. Nettoyage des sockets/contextes. Le succès exige un message reçu ; le silence du marché ne prouve pas une panne, mais ne prouve pas non plus la réception.
3. `STATE.md` : remplacer les quatre références `v10_bridge.py` par `v10_bridge_v11.py`, remplacer les empreintes factices par des valeurs mesurées et datées avec leurs conventions ; qualifier les anciennes mentions « ticks opérationnels » / « Health Check ALL PASSED » par le résultat de cette recette puis du correctif.
4. `tests/test_v10_bridge_v11_preopening.py` (nouveau) : conservation SQL des deux ticks, leurs valeurs distinctes et leurs topics ; même minute, collisions d'horodatage et données déjà présentes dans une DB de test. Conserver closed/forming. Partir du schéma de production enregistré avec le lot.
5. `tests/test_v10_health_check_zmq.py` (nouveau) : PUB silencieux, publisher absent, message effectivement reçu ; vérifier le booléen et l'effet sur le code retour global.
6. `docs/V10/poste_de_travail/JOURNAL.md` : clôture du lot avec commande, résultats, réserve et prochaine action.

Les preuves sous `docs/V10/preouverture/20261129/` sont la référence Codex ; ne pas réécrire les sorties d'origine. Aucun autre fichier à corriger dans ce lot. Si une migration de schéma exige un autre fichier, documenter ce besoin dans la livraison au lieu de modifier une base de production. Aucun changement EA, broker, Cortex, stratégie, calibrage ou configuration privée.

Critères de retour : diff limité aux six chemins, deux ticks distincts retrouvés simultanément par SQL, échec explicite du contrôle de réception sans message, succès avec message, tests adaptés verts, hashes recalculés. Revue Codex avant intégration ; aucun merge dans main dans ce lot de préparation.

Le harnais fourni valide la reproduction des défauts de référence : son résultat PASS signifie « défauts reproduits », **pas** « correctif validé ». Les tests de non-régression du correctif sont à écrire/exécuter par ZCode sur sa branche. La suite complète n'a pas été relancée pour cette préparation sans changement du code produit.

## Limites observées, hors correctif demandé

- Les requêtes closed/forming retournent `close=0.0` malgré `close=1.2501` dans les messages ; bid/ask/mid des ticks valent également zéro. La conservation des prix n'est donc pas validée.
- Les payloads ZeroMQ closed/forming reçus sont des chaînes JSON contenant `ForcesSnapshot(...)`, pas des objets JSON structurés. Réception des topics prouvée ; compatibilité Cortex non validée et Cortex non démarré.
- Aucun test sur le marché réel, sur MT4/SDI ou sur SHM. La présence du binaire EA et son empreinte ne prouvent pas quel binaire est chargé dans MT4.
- `scripts/v10_init_dbs.py` de la base Git évoque une clé composite de ticks alors que le schéma réellement lu a une PK simple. La recette prend le schéma réel ; elle n'exécute pas ce script d'initialisation.

Décision : livrer la preuve des deux défauts et préparer le lot borné. L'ouverture réelle nécessite une recette distincte après correction ; ce rapport n'est pas une autorisation de déploiement ou d'ordre.
