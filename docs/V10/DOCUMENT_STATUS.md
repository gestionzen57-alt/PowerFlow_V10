# V10 DOCUMENT STATUS — Hiérarchie de vérité

**Dernière MAJ :** 2026-11-30 14:36 UTC — ZCode (Lexique Grammaire Vivante 8 lentilles + Maj Coffre-Fort complet)

---

## 📂 Documents actifs (source de vérité)

| Document | Rôle | Fréquence MAJ |
|---|---|---|
| `docs/V10/DOCTRINE_PLEIN_POTENTIEL.md` | **La loi** — autonomie totale, performant prime | Référence |
| `docs/V10/MANIFESTE_EXISTENCE_HERMES.md` | Héritage + état de l'edge | Chaque jalon |
| `STATE.md` | État système officiel du dépôt, dont les SHA-256 locaux | Chaque phase livrée |
| `docs/V10/STATE.md` | Historique du pipeline cognitif (document déjà suivi) | Archive de phase |
| `docs/V10/CACHE_BOARD.md` | Snapshot live opérationnel | Chaque session |
| `reports/v10_shadow_edge_*.json` | Track record edge OVERLAP | Chaque run |
| `docs/V10/DOCUMENT_STATUS.md` | Ce fichier | Chaque sprint |
| `docs/V10/ARCHITECTURE.md` | Architecture de référence (Identity TF) | Chaque maj架构 |
| `docs/V10/V10_SYSTEM_OVERVIEW.md` | Architecture complète V10, composants, flux | Chaque release |
| `docs/V10/V10_DEPLOYMENT_GUIDE.md` | Checklist pré-déploiement, étapes MT4, validation | Déploiement |
| `docs/V10/V10_EA_CONFIG.md` | Référence complète paramètres EA, JSON formats | Config EA |
| `docs/V10/V10_TROUBLESHOOTING.md` | Diagnostic, logs, erreurs courantes, rollback | Dépannage |
| `docs/V10/CHANGELOG_V10.md` | Historique versions, migrations, roadmap | Référence |
| `PROCEDURE_LANCEMENT.md` | Procédure complète lancement | Chaque release |
| `docs/V10/coffre_fort/CHARTE_ET_OBJECTIFS.md` | Identité Søn, 5 lois, 4 sas, plan 3 phases | Jalon |
| `docs/V10/coffre_fort/FICHE_MON_EDGE.md` | Edge SDI TCSWL 600+ — hypothèses contextuelles | Chaque séance |
| `docs/V10/coffre_fort/PROTOCOLE_REPLAY_4TF_WORKER.md` | **Projecteur 3 Optiques** + Worker Visuel #2 + Worker Forensique | Chaque release |
| `docs/V10/coffre_fort/CARNET_EXEMPLES_LECTURE.md` | **Journal vivant** d'exemples rapportés à vérifier (Rituel Double Aveugle) | Chaque séance |
| `docs/V10/coffre_fort/LEXIQUE_GRAMMAIRE_VIVANTE.md` | **Lexique 8 lentilles** + quarantaine V8/V9 — doctrine probabiliste | Jalon |
| `docs/V10/coffre_fort/PROTOCOLE_COMPRESSEUR_FORENSIQUE_DB.md` | **Architecture Miroir 2 étages** Worker Forensique → Tour Contrôle | Architecture |

---

## 🏛️ Hiérarchie de vérité

```
1. DOCTRINE_PLEIN_POTENTIEL  ← la loi
2. STATE.md                  ← état courant (tête) + historique
3. V10_SYSTEM_OVERVIEW.md    ← architecture V10 complète
4. ARCHITECTURE.md           ← architecture référence (Identity TF)
5. Rapports JSON             ← audit trails (edge, replay, live)
6. Tests pytest              ← vérité code (1403+/1403 verts)
```

---

## 📋 Documents obsolètes / archivés

| Document | Statut | Remplacé par |
|---|---|---|
| Anciens SESSION_CACHE | Archivé | CACHE_BOARD.md |
| AUDIT_BIAIS_V10 | Statique (audit 2026-08-06) | STATE.md section Phase Cognitive |
| Anciens PROCEDURE_LANCEMENT | Obsolète | PROCEDURE_LANCEMENT.md (mise à jour 2026-11-27) |
| Anciens README | Obsolète | README.md (mise à jour 2026-11-27) |
| Anciens ARCHITECTURE.md | Obsolète | ARCHITECTURE.md (nouveau 2026-11-27) |

---

## 🔒 Gouvernance

- **Source de vérité tests** : résultat pytest live sur `master` (V10)
- **Source de vérité DB** : `data/v10_*.db` (Bridge v11, port 31685 + ZMQ 5555)
- **Mandat CEO actif** : Plein Potentiel — autonomie totale, R10 seul garde-fou
- **Sprint actif** : V10 Production Release (2026-11-28 →)
- **Architecture V10** : GBPUSD single-pair → 8 forces → 8 TFs → 3 DBs → ZMQ stream → Cortex Live

---

## 🔒 Gouvernance Code

- **Tests** : `pytest tests/ -q` → 1403 passed, 3 skipped, 0 failed
- **Bridge v11** : ZeroMQ + Shared Memory + Hot Reload + OTEL — OPÉRATIONNEL
- **Fatman v2.1** : Kalman adaptatif, Quantile Forest, HMM+PELT, XGBoost Gaps
- **Risk Shield R10** : Kill switch DD>10%, pos 2%, lev 5x — ACTIF (DD=0%)
- **Telegram** : Commandes CEO + monitoring (config/telegram.json)

---

## 🔒 Règles V10 (Doctrine 10 règles)

- **R1** : AGIR — le système agit par défaut (micro-décisions auto)
- **R2** : TESTER EN LIVE — micro-lot, jamais 0 (paper → live progressif)
- **R3** : INVENTER — génération continue features/stratégies
- **R4** : APPRENDRE — online learning, RL, ε-exploration 10%
- **R5** : RÉFLÉCHIR — Chain-of-Thought 5 étapes par décision
- **R6** : EXPLIQUER — transparence totale, 1 query SQL = 1 chiffre
- **R7** : MESURER — KPIs auto-archivés, pas de rédaction manuelle
- **R8** : S'AMÉLIORER — boucle fermée 100% auto (trade → métrique → recalib → deploy)
- **R9** : ÊTRE AUDITABLE — 100% vérifiable, reproductible bit-pour-bit
- **R10** : PROTÉGER LE CAPITAL — seul vrai garde-fou (DD 10%, pos 2%, lev 5x)

---

## 📋 Prochaines étapes (Roadmap Live 22h)

| Priorité | Action | Échéance |
|---|---|---|
| 🔴 CRITIQUE | Déploiement MT4 : 1 MT4 / 8 charts GBPUSD (M1→H4) | Ce soir 22h |
| 🔴 CRITIQUE | Validation health check T+5min post-déploiement | Ce soir 22:05 |
| 🟠 HAUT | Monitoring intensif J+1 à J+7 : 100+ trades paper | Semaine 1 |
| 🟠 HAUT | Bayesian recalibration premier drift détecté | J+7 |
| 🟡 MOYEN | Genetic search gen 1, Pareto deploy | J+21 |
| 🟢 BAS | IBKR paper → micro-lot 0.01 live | J+30 |

---

*MAJ automatique — 2026-11-29 10:15 UTC — Bridge v11 corrigé (logs, MessagePack, schema DB, ticks), Health Check ALL PASSED, Prêt Live 22h*
