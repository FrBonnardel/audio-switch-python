$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw 'Environnement absent. Consulte README.md pour installer les dependances.'
}
Push-Location $PSScriptRoot
try {
    & $python -m unittest discover -s tests -v
    if ($LASTEXITCODE -ne 0) { throw 'Les tests ont echoue.' }
    & $python -m PyInstaller --noconfirm --clean --onefile --windowed --name AudioSwitchPython --collect-submodules pycaw --collect-submodules comtypes app.py
    if ($LASTEXITCODE -ne 0) { throw 'La creation de l executable a echoue.' }
    Write-Host "Executable cree : $PSScriptRoot\dist\AudioSwitchPython.exe"
} finally {
    Pop-Location
}
