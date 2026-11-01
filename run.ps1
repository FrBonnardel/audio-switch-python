$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) {
    throw 'Environnement absent. Consulte README.md pour installer les dependances.'
}
Start-Process -FilePath $python -ArgumentList ('"{0}"' -f (Join-Path $PSScriptRoot 'app.py')) -WorkingDirectory $PSScriptRoot
