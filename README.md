# PowerFlow V10 — Système cognitif financier auto-apprenant

> **Paradigme : CHASSEUR, pas notaire.**
> Score de qualité 0-10. Action immédiate. Zéro friction. Protégé par R10.

## Architecture — VÉRITÉ ABSOLUE : IDENTITÉ TF

```
COUCHE 0 — MARCHÉ (DB forces_snapshots, port 31685)
   ↓
COUCHE 1 — LECTURE PAR TF (CHAQUE TF A SES PROPRES FORCES)
   ↓
COUCHE 2 — CONTEXTE MARCHÉ (Cycles + Coalitions + Antagonismes)
   ↓
COUCHE 3 — SIGNAUX BIBLE (7 signaux + 6 filtres + Fatboy Gate)
   ↓
COUCHE 4 — DÉCISION + RISQUE R10 (DD max 10%, pos 2%, lev 5x)
   ↓
COUCHE 5 — APPRENTISSAGE (RL Thompson + ADWIN) + MÉMOIRE
```

### PRINCIPE FONDAMENTAL — IDENTITÉ TF (VÉRITÉ ABSOLUE)

**L'indicateur Fatman (SDI TCSWL 600+) calcule les forces DEVISES INDÉPENDAMMENT par timeframe.**

- **AUCUNE AGRÉGATION** M1→M5→M15→H1→H4→D1
- **CHAQUE TF A SES PROPRES FORCES** calculées par l'indicateur SDI TCSWL 600+ sur CE timeframe précis
- **MAPPING IDENTITÉ** : M1→M1, M5→M5, M15→M15, M30→M30, H1→H1, H4→H4, D1→D1, W1→W1

### PREUVE GBP/USD (DONNÉES RÉELLES)

| TF | GBP | USD | Diff | Signal |
|----|-----|-----|------|--------|
| M1 | 44.18 | 36.86 | -7.33 | GBP > USD |
| M5 | 34.85 | 59.80 | +24.95 | USD > GBP |
| M15 | 52.22 | 53.04 | +0.82 | ~Neutre |
| M30 | 53.91 | 27.88 | -26.03 | GBP > USD |
| H1 | 52.87 | 43.36 | -9.51 | GBP > USD |
| H4 | 63.76 | 21.93 | -41.83 | GBP >> USD |
| D1 | 35.75 | 70.26 | +34.51 | USD >> GBP |

**IMPOSSIBLE À AGRÉGER. CHAQUE TF = FORCE INDÉPENDANTE.**

## Edge OVERLAP (le terrain de chasse)

- Fenêtre : 12-16 UTC (OVERLAP Londres + NY)
- Paires : EURUSD, USDCHF, AUDUSD
- TF : M15
- Signal : |delta_forces| ≥ 25
- TP=2xATR, SL=1xATR
- R10 : zéro ordre réel sans edge prouvé

## Tests

```bash
pytest tests/test_v10_*.py -q
# 1392+ tests verts
```

## Doctrine

Voir `docs/V10/DOCTRINE_PLEIN_POTENTIEL.md` et `SOUL.md`.

## Séparation V9/V10

Ce projet a été extrait de `C:\projet\V9` le 2026-08-14.
V9 reste archivé dans `C:\projet\V9` (lecture seule).
