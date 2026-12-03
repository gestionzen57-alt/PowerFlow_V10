# NOW_V10 — PowerFlow V10

## Absorption V1 et Epps
- Radar local `core/v10/absorption_radar.py` en observation seule (`observe_only=True`, PISTES). Veille Telegram indépendante. Collecte Double Aveugle en cours sur LDN et OVERLAP jusqu’à n ≥ 30.
- Epps sur période commune · M5 souverain sélectif hors OPEN_LDN, M1 Microscope W10, nœuds en journal passif. Moratoire Double Aveugle maintenu.

## Ticket de session
- Mobile Autopilot · `scripts/v10_mobile_autopilot.py --once --send-telegram` rafraîchit les trois sources, reconstruit le ticket UTF-8 ≤ 4 900 octets, puis envoie texte et document Telegram. `--schedule` couvre les sept créneaux Paris en semaine.
- Release Rotation Rangs V2.1 · Lot 2A de référence c6b1e57
- **Lot ROTATION_M5_ET_ALERTES_V1** · débridage M5 8 forces via `forces_8` + tags session DST, rétrogradation `NOEUD_NAISSANCE` passif, 5 correctifs alertes Telegram + fusion symétrique `S9 <-> EURGBP_VETO`, Absorption V1 archivé hors dépôt dans `D:\Backup_V10\labo_absorption\`, R9/R10 intacts, `observe_only=True`.
- Verrous R9/R10 OK · 4 SHA-256 de référence
- PIDs de référence · Bridge 27180 · Cortex 13344 · veille Telegram 26612
- Calendrier 03/12–04/12 Paris · 03/12 observation · 04/12 fenêtre Tier-1 NFP+CAD 14 h 15–15 h 30

## Observation
- Cortex en observation seule. Les nouvelles commandes consultent des copies froides SQLite en lecture seule.
- Rangs et fenêtre de 20 clôtures par TF, D1 à M15. M1 et M5 restent hors panier G8. W1 en chauffe reste neutralisé.
- Rangs par logit centré [2,98] et Schmitt adaptatif. Les concordances comparent les rangs de barres déjà clôturées.
- Compartiments UTC. C pour le Fix WMR de 15 h 30 à 16 h 30 et la fenêtre Tier-1. B pour Black Friday ou hors 7 h–17 h.
- Les excursions GBP/USD du replay utilisent les extrêmes M1, avec repli M5, et un demi-spread. Le HTML marque les résultats a posteriori. Le spread manquant peut être renseigné via --fallback-spread-points (0 par défaut).

## Exports locaux
- Source de [NOW_V10] · ce fichier. Le ticket reprend aussi le Brief Flash, le cockpit live et la Rotation Rangs.
- Ticket · D:/Backup_V10/export_froid/TICKET_SESSION_V10.md · plafond strict 4 900 octets UTF-8.
- CSV léger · scripts/v10_export_light.py · 23 colonnes · option --no-m1.
- Replays · 27/11, 01/12, 02/12 et plage 30/11–02/12. D1 confirmé le 02/12.
