# Executer avec powershell -NoProfile (le profil du poste redirige vers V8).
Set-Location -LiteralPath 'D:\Projet\V10'
Get-Content -LiteralPath docs/V10/poste_de_travail/JOURNAL.md
git rev-parse --show-toplevel
git rev-parse HEAD
git rev-parse origin/main
git rev-parse --show-object-format
[DateTime]::UtcNow.ToString('o')
Get-FileHash ea/V10_EA.ex4,core/v10/v10_bridge_v11.py -Algorithm SHA256
python -c "import hashlib,subprocess; h=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(); print('HEAD='+h); print('SHA256(HEAD ASCII sans CR/LF)='+hashlib.sha256(h.encode('ascii')).hexdigest())"

# Commande exacte de la recette originale (run-02 doit ne pas exister).
# Pour une nouvelle execution : changer seulement run-02 et console-02.txt.
$env:PYTHONIOENCODING='utf-8'
$env:V9_EXECUTION_ENABLED='0'
python -B reports/preouverture-20261129/reproduce.py --source C:/Users/User/.codex/worktrees/v10-preouverture-zcode/V10 --root D:/Projet/V10 --out D:/Projet/V10/reports/preouverture-20261129/run-02 2>&1 | Tee-Object -FilePath reports/preouverture-20261129/console-02.txt
