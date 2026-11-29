# Collaboration V10

GitHub main contient la version intégrée. Avant un nouveau lot, Codex vérifie l’état local et met à jour la base si une avance rapide est possible. Chaque contributeur qui modifie le code utilise un dossier de travail et une branche dédiés, créés depuis origin/main. Réserver un lot et ses fichiers dans le journal avant de lancer deux travaux en parallèle.

- ZCode implémente dans son dossier dédié, teste et retourne le nom de la branche ou du dossier, les fichiers, les résultats et la prochaine action. Codex peut publier la branche avec le compte déjà configuré sur le PC.
- Gemini peut relire des extraits et proposer un rapport ou un patch. Transmettre uniquement le contexte nécessaire, sans bases, secrets ni configuration privée. Codex intègre la proposition vérifiée. Si Gemini est utilisé via un agent local capable d’écrire, lui préparer son propre dossier et appliquer le même circuit que pour ZCode.
- Codex revoit le diff, lance les tests adaptés, ouvre une pull request si plusieurs travaux doivent être examinés, puis intègre et vérifie le commit distant. En cas de chevauchement, intégrer un lot puis adapter le suivant à la nouvelle base.

Passation à inscrire dans JOURNAL.md : date UTC, agent, objectif, branche ou dossier, fichiers, tests, décision et prochaine action. Un lot terminé met à jour le journal dans la même livraison. À la reprise, lire ce journal et vérifier l’état Git avant de modifier un fichier.

Consigne à donner à Codex : « Reprends V10 depuis le journal, prépare un lot isolé pour ZCode ou Gemini et intègre sa livraison après revue et tests. »
