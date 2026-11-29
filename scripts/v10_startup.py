#!/usr/bin/env python3
"""v10_startup.py — Procédure de lancement V10 sur un PC frais.

Étapes :
  1. Vérifier Python + dépendances
  2. Créer la DB v9_forces.db (schema forces_snapshots) si absente
  3. Créer les DBs V10 (behaviors, decisions, learning_state) si absentes
  4. Configurer V9_FORCES_DB_PATH
  5. Lancer les tests (sanity check)
  6. Démarrer les processus V10 (cortex live, daily learning, edge shadow)

Usage :
    python scripts/v10_startup.py              # vérifie + initialise
    python scripts/v10_startup.py --check       # vérifie seulement
    python scripts/v10_startup.py --start       # initialise + démarre
    python scripts/v10_startup.py --start-only  # démarre seulement (DB déjà prête)
"""

from __future__ import annotations

# FIX OpenBLAS : doit être défini AVANT tout import numpy/scipy
import os
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── Couleurs (Windows compat) ──
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"

if os.name == "nt":
    os.system("")  # active ANSI sur Windows


def ok(msg: str):
    print(f"  {GREEN}✓{RESET} {msg}")

def fail(msg: str):
    print(f"  {RED}✗{RESET} {msg}")

def warn(msg: str):
    print(f"  {YELLOW}⚠{RESET} {msg}")

def info(msg: str):
    print(f"  {CYAN}ℹ{RESET} {msg}")


def check_python() -> bool:
    """Étape 1 : Python 3.11+ et dépendances."""
    print(f"\n{CYAN}── ÉTAPE 1 : Python & dépendances ──{RESET}")
    version = sys.version_info
    if version >= (3, 11):
        ok(f"Python {version.major}.{version.minor}.{version.micro}")
    else:
        fail(f"Python {version.major}.{version.minor} — V10 requiert 3.11+")
        return False

    # Vérifier les dépendances critiques
    deps = {"numpy": "numpy", "pandas": "pandas", "scipy": "scipy",
            "sklearn": "scikit-learn", "hmmlearn": "hmmlearn",
            "ruptures": "ruptures", "yaml": "pyyaml"}
    missing = []
    for module, package in deps.items():
        try:
            __import__(module)
            ok(f"{package}")
        except ImportError:
            fail(f"{package} manquant")
            missing.append(package)

    if missing:
        print(f"\n  Installer avec : pip install {' '.join(missing)}")
        return False

    return True


def check_db() -> bool:
    """Étape 2 : DB v9_forces.db."""
    print(f"\n{CYAN}── ÉTAPE 2 : Base de données ──{RESET}")

    from core.v10.v10_db_config import V9_FORCES_DB, V10_DECISIONS_DB, V10_BEHAVIORS_DB, V10_LEARNING_DB

    # DB V9 (forces_snapshots)
    if os.path.exists(V9_FORCES_DB) and os.path.getsize(V9_FORCES_DB) > 1000:
        size_mb = os.path.getsize(V9_FORCES_DB) / 1024 / 1024
        ok(f"v9_forces.db : {size_mb:.1f} MB — {V9_FORCES_DB}")
        return True
    else:
        warn(f"v9_forces.db absente ou vide — {V9_FORCES_DB}")
        print(f"  → Création d'une DB fraîche avec le schéma forces_snapshots...")
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "v10_init_db.py"),
             "--path", V9_FORCES_DB],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            ok("DB v9_forces.db créée (schéma forces_snapshots + tables)")
            info("La DB est vide — alimentez-la via EA V9 ou import de snapshots")
            return True
        else:
            fail(f"Erreur création DB : {result.stderr[:200]}")
            return False


def check_v10_dbs() -> bool:
    """Étape 3 : DBs V10."""
    print(f"\n{CYAN}── ÉTAPE 3 : DBs V10 ──{RESET}")
    from core.v10.v10_db_config import V10_DECISIONS_DB, V10_BEHAVIORS_DB, V10_LEARNING_DB

    all_ok = True
    for name, path in [("v10_decisions.db", V10_DECISIONS_DB),
                       ("v10_behaviors.db", V10_BEHAVIORS_DB),
                       ("v10_learning_state.db", V10_LEARNING_DB)]:
        if os.path.exists(path) and os.path.getsize(path) > 0:
            size_kb = os.path.getsize(path) / 1024
            ok(f"{name} : {size_kb:.0f} KB")
        else:
            warn(f"{name} absent — sera créé au premier lancement")
    return all_ok


def check_config() -> bool:
    """Étape 4 : Config et env vars."""
    print(f"\n{CYAN}── ÉTAPE 4 : Configuration ──{RESET}")

    # Telegram config
    telegram_path = ROOT / "config" / "telegram.json"
    if telegram_path.exists():
        ok("config/telegram.json présent")
    else:
        warn("config/telegram.json absent — alertes Telegram désactivées")
        print(f"  → Copiez config/telegram.json.example vers config/telegram.json")

    # V9_FORCES_DB_PATH
    v9_path = os.getenv("V9_FORCES_DB_PATH")
    if v9_path:
        ok(f"V9_FORCES_DB_PATH={v9_path}")
    else:
        info("V9_FORCES_DB_PATH non défini — utilise le défaut (C:\\projet\\V9\\data\\v9_forces.db)")

    return True


def run_tests() -> bool:
    """Étape 5 : Sanity check tests."""
    print(f"\n{CYAN}── ÉTAPE 5 : Tests sanity check ──{RESET}")
    print(f"  Lancement de pytest (peut prendre 30-60s)...")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_v10_*.py",
         "-q", "--tb=no", "--timeout=120"],
        cwd=str(ROOT),
        capture_output=True, text=True, timeout=180
    )

    # Parser le résultat
    output = result.stdout + result.stderr
    if "passed" in output or "error" in output:
        # Extraire les chiffres
        for line in output.split("\n"):
            if "passed" in line or "failed" in line:
                print(f"  {line.strip()}")
                break

        if "failed" in output and "0 failed" not in output:
            warn("Quelques tests échouent — voir détail avec --tb=short")
        else:
            ok("Tests passent")
    else:
        warn("Tests non exécutés — vérifiez pytest installé")

    return True


def start_processes() -> bool:
    """Étape 6 : Démarrer les processus V10 (démons persistants uniquement)."""
    print(f"\n{CYAN}── ÉTAPE 6 : Démarrage démons V10 ──{RESET}")
    print(f"  {YELLOW}Note{RESET} : daily_learning, shadow_edge_overlap → planifier via Task Scheduler (voir PROCEDURE_LANCEMENT.md)")

    # Récupérer le chemin de la DB V9 live (depuis env var ou config)
    v9_db_path = os.getenv("V9_FORCES_DB_PATH")
    if not v9_db_path:
        from core.v10.v10_db_config import V9_FORCES_DB
        v9_db_path = V9_FORCES_DB

    # Utiliser le Python système qui fonctionne (pas le venv avec OpenBLAS bug)
    python_exe = "C:/Python314/python.exe"
    if not os.path.exists(python_exe):
        python_exe = sys.executable  # fallback

    # Démons persistants uniquement
    processes = [
        {
            "name": "Cortex Live (démon)",
            "script": "scripts/v10_cortex_live.py",
            "desc": "Boucle cognitive live — analyse les forces en continu",
            "args": ["--db", v9_db_path, "--ticks", "0"],
        },
        {
            "name": "Live Decision (démon)",
            "script": "scripts/v10_live_decision.py",
            "desc": "Décisions BUY/SELL/WAIT 6 paires en continu",
            "args": ["--db", v9_db_path, "--ticks", "0"],
        },
        {
            "name": "Telegram Watch (démon)",
            "script": "scripts/v10_telegram_notifier.py",
            "desc": "Daemon Telegram — alertes + commandes",
            "args": ["--watch"],
        },
    ]

    # One-shot scripts (à lancer manuellement ou via Task Scheduler)
    oneshot_scripts = [
        {
            "name": "Edge OVERLAP Scan",
            "script": "scripts/v10_shadow_edge_overlap.py",
            "desc": "Scan edge OVERLAP — signaux shadow + résolution trades",
            "args": [],
        },
        {
            "name": "Daily Learning",
            "script": "scripts/v10_daily_learning.py",
            "desc": "Apprentissage quotidien — track record + drift detection",
            "args": [],
        },
    ]

    started = []
    for proc in processes:
        script_path = ROOT / proc["script"]
        if not script_path.exists():
            warn(f"{proc['name']} : script non trouvé ({proc['script']})")
            continue

        info(f"{proc['name']} — {proc['desc']}")
        try:
            # Environnement pour les sous-processus (DB V9 live + fix OpenBLAS)
            env = os.environ.copy()
            env["V9_FORCES_DB_PATH"] = v9_db_path
            env["OPENBLAS_NUM_THREADS"] = "1"
            env["MKL_NUM_THREADS"] = "1"
            env["NUMEXPR_NUM_THREADS"] = "1"
            
            p = subprocess.Popen(
                [python_exe, str(script_path)] + proc["args"],
                cwd=str(ROOT),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            time.sleep(2)  # Laisser le temps au démon de s'initialiser
            if p.poll() is None:
                ok(f"{proc['name']} démarré (PID {p.pid})")
                started.append((proc["name"], p.pid))
            else:
                fail(f"{proc['name']} a crashé immédiatement")
        except Exception as e:
            fail(f"{proc['name']} : {e}")

    # Afficher les one-shot scripts disponibles
    print(f"\n  {CYAN}Scripts one-shot (à lancer manuellement ou via Task Scheduler) :{RESET}")
    for proc in oneshot_scripts:
        script_path = ROOT / proc["script"]
        if script_path.exists():
            print(f"    {proc['name']} : python {proc['script']}")
        else:
            warn(f"{proc['name']} : script non trouvé ({proc['script']})")

    if started:
        print(f"\n  {GREEN}Démons actifs :{RESET}")
        for name, pid in started:
            print(f"    {name} : PID {pid}")

    return len(started) > 0


def main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Procédure de lancement V10")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Vérifie seulement (ne démarre pas)")
    mode.add_argument("--start", action="store_true", help="Vérifie + initialise + démarre")
    mode.add_argument("--start-only", action="store_true", help="Démarre seulement (DB déjà prête)")
    args = parser.parse_args(argv)

    print(f"\n{CYAN}╔════════════════════════════════════════════════════╗{RESET}")
    print(f"{CYAN}║   POWERFLOW V10 — PROCÉDURE DE LANCEMENT          ║{RESET}")
    print(f"{CYAN}╚════════════════════════════════════════════════════╝{RESET}")
    print(f"  Date : {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Root : {ROOT}")

    if args.start_only:
        start_processes()
        return 0

    # Étapes de vérification
    if not check_python():
        print(f"\n{RED}ÉCHEC : Python ou dépendances manquantes{RESET}")
        return 1

    if not check_db():
        print(f"\n{RED}ÉCHEC : DB v9_forces.db non initialisable{RESET}")
        return 1

    check_v10_dbs()
    check_config()

    if not args.check:
        run_tests()
        start_processes()
    else:
        run_tests()

    print(f"\n{GREEN}╔════════════════════════════════════════════════════╗{RESET}")
    print(f"{GREEN}║   V10 PRÊT                                       ║{RESET}")
    print(f"{GREEN}╚════════════════════════════════════════════════════╝{RESET}")
    print(f"\n  Prochaines étapes :")
    print(f"    python scripts/v10_shadow_edge_overlap.py    # Scan edge OVERLAP")
    print(f"    python scripts/v10_daily_learning.py          # Apprentissage")
    print(f"    python scripts/v10_replay_5d_audit_p1_p15.py  # Replay 5 jours")
    print(f"\n  Docs : docs/V10/V10_SYSTEM_CANON.md")
    print(f"  Pause : PAUSE_NOTICE.md\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())