<#
  Instalador do lazyrip (Windows).

    irm https://raw.githubusercontent.com/itlipe/lazyrip/main/install.ps1 | iex

  Faz: instala o uv (se faltar) -> instala o lazyrip com a TUI -> baixa o
  Chromium do Playwright -> confere o aria2c.
#>

$ErrorActionPreference = "Stop"

# ---- troque pelo seu repositorio -------------------------------------------
$Repo = "https://github.com/itlipe/lazyrip"
# ----------------------------------------------------------------------------

function Passo($texto) { Write-Host ""; Write-Host "==> $texto" -ForegroundColor Cyan }
function Aviso($texto) { Write-Host "    $texto" -ForegroundColor Yellow }
function Ok($texto)    { Write-Host "    $texto" -ForegroundColor Green }

Passo "1/4  uv"
$uv = Get-Command uv -ErrorAction SilentlyContinue
if ($uv) {
  Ok "ja instalado ($($uv.Source))"
} else {
  Aviso "instalando o uv..."
  irm https://astral.sh/uv/install.ps1 | iex
  $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
  $uv = Get-Command uv -ErrorAction SilentlyContinue
  if (-not $uv) { throw "uv nao entrou no PATH. Reabra o PowerShell e rode de novo." }
  Ok "instalado"
}

Passo "2/4  lazyrip"
# --force: rodar o instalador de novo atualiza em vez de reclamar
& uv tool install --force "lazyrip[tui] @ git+$Repo"
if ($LASTEXITCODE -ne 0) { throw "falhou ao instalar o lazyrip" }
Ok "comando 'lazyrip' disponivel"

Passo "3/4  Chromium (Playwright)"
& uvx --from playwright playwright install chromium
if ($LASTEXITCODE -ne 0) { Aviso "nao consegui baixar o Chromium — rode: uvx --from playwright playwright install chromium" }
else { Ok "pronto" }

Passo "4/4  aria2c (motor de download)"
if (Get-Command aria2c -ErrorAction SilentlyContinue) {
  Ok "ja instalado"
} elseif (Get-Command winget -ErrorAction SilentlyContinue) {
  Aviso "instalando pelo winget..."
  winget install --id aria2.aria2 -e --accept-source-agreements --accept-package-agreements
  Aviso "o aria2c so aparece no PATH em um terminal novo"
} else {
  Aviso "aria2c nao encontrado. Instale: winget install aria2.aria2"
}

Write-Host ""
Write-Host "Pronto. Abra um terminal novo e rode: lazyrip" -ForegroundColor Green
