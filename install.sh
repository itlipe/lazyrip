#!/bin/sh
# Instalador do lazyrip (Linux / macOS).
#
#   curl -fsSL https://raw.githubusercontent.com/itlipe/lazyrip/main/install.sh | sh
#
# Faz: instala o uv (se faltar) -> instala o lazyrip com a TUI -> baixa o
# Chromium do Playwright -> confere o aria2c.

set -eu

# ---- troque pelo seu repositorio -------------------------------------------
REPO="https://github.com/itlipe/lazyrip"
# ----------------------------------------------------------------------------

passo() { printf '\n==> %s\n' "$1"; }
aviso() { printf '    %s\n' "$1"; }

passo "1/4  uv"
if command -v uv >/dev/null 2>&1; then
  aviso "ja instalado ($(command -v uv))"
else
  aviso "instalando o uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  PATH="$HOME/.local/bin:$PATH"
  export PATH
  command -v uv >/dev/null 2>&1 || {
    echo "uv nao entrou no PATH. Adicione $HOME/.local/bin ao PATH e rode de novo." >&2
    exit 1
  }
  aviso "instalado"
fi

passo "2/4  lazyrip"
uv tool install --force "lazyrip[tui] @ git+$REPO"
aviso "comando 'lazyrip' disponivel"

passo "3/4  Chromium (Playwright)"
uvx --from playwright playwright install chromium ||
  aviso "nao consegui baixar o Chromium — rode: uvx --from playwright playwright install chromium"

passo "4/4  aria2c (motor de download)"
if command -v aria2c >/dev/null 2>&1; then
  aviso "ja instalado"
elif command -v brew >/dev/null 2>&1; then
  aviso "instalando pelo brew..."
  brew install aria2
elif command -v apt-get >/dev/null 2>&1; then
  aviso "instalando pelo apt..."
  sudo apt-get install -y aria2
elif command -v dnf >/dev/null 2>&1; then
  aviso "instalando pelo dnf..."
  sudo dnf install -y aria2
elif command -v pacman >/dev/null 2>&1; then
  aviso "instalando pelo pacman..."
  sudo pacman -S --noconfirm aria2
else
  aviso "aria2c nao encontrado. Instale pelo gerenciador da sua distro."
fi

printf '\nPronto. Rode: lazyrip\n'
