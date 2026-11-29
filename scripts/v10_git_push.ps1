$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $root
if (git status --porcelain) { throw 'Des changements restent a examiner et committer avant publication.' }
if ($LASTEXITCODE -ne 0) { throw 'Verification Git impossible.' }
$branch = git branch --show-current
if (!$branch) { throw 'Branche Git absente.' }
git push --set-upstream origin $branch
if ($LASTEXITCODE -ne 0) { throw 'Publication impossible. Examiner la connexion ou la divergence distante.' }
$local = git rev-parse HEAD
$remote = git ls-remote origin "refs/heads/$branch"
if ($LASTEXITCODE -ne 0 -or !$remote -or $remote.Split()[0] -ne $local) { throw 'Verification du commit distant impossible.' }
Write-Output "Publication verifiee sur GitHub ($branch, $local)."
