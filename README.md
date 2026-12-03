# LazyRIP

[![Versão](https://img.shields.io/badge/versão-0.1.0-4fc9a4)](https://github.com/itlipe/lazyrip/releases)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Licença](https://img.shields.io/badge/licença-MIT-blue)](LICENSE)
[![Plataforma](https://img.shields.io/badge/plataforma-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)](README.md)

Ferramenta de terminal que **busca jogos no site `steamrip.com` e baixa os arquivos**,
conferindo o hash no final.

Tem dois modos:

- **TUI** — uma tela interativa, com lista, capa e barra de progresso. É o modo padrão.
- **comandos** — para quando você quer automatizar ou usar em script.

---

## Como é a tela

![Tela do LazyRIP](docs/tela.png)

No terminal, sem a TUI, a mesma coisa sai assim:

```text
  Espelhos encontrados:

  + Automático: a ferramenta resolve o link e baixa sozinha
   1. gofile.io    + GoFile        Balatro.rar
   2. bzzhr.to     + Buzzheavier   Balatro.rar

  ! Manual: abre no navegador, você baixa na mão
   3. encurtador.com               Balatro.rar
```

---

## Como funciona (em 4 passos)

1. **Busca** — a ferramenta consulta o site e mostra os jogos que combinam com o nome.
2. **Espelhos** — cada jogo tem um ou mais servidores de arquivo ("espelhos"). A ferramenta
   descobre o link direto de cada um.
3. **Download** — o arquivo é baixado em várias conexões ao mesmo tempo, pelo programa
   `aria2c`.
4. **Verificação** — antes de dar por concluído, confere se o arquivo é mesmo o certo
   (tipo, tamanho e hash).

### Palavras que você vai ver

| Palavra | O que é |
|---|---|
| **espelho** | servidor onde o arquivo do jogo está hospedado (GoFile, Buzzheavier, FileDitch, MegaDB) |
| **link direto** | endereço do arquivo em si, sem passar por página de anúncio |
| **hash (SHA-256)** | uma "impressão digital" do arquivo. Se bater com a esperada, o arquivo não veio corrompido nem trocado |
| **aria2c** | programinha separado que faz o download rápido. A ferramenta chama ele |
| **Playwright** | navegador automatizado, usado para clicar nos botões dos espelhos |
| **TUI** | interface de terminal: a tela com listas e cores, em vez de comandos |
| **cache** | guarda temporária, para não repetir a mesma busca toda hora |

---

## O que você precisa

| Item | Para quê |
|---|---|
| **Python 3.9 ou mais novo** | rodar a ferramenta |
| **aria2c** | baixar os arquivos |
| **Chromium** (via Playwright) | resolver os links dos espelhos |
| **textual** e **textual-image** | a interface da TUI e as capas |

O instalador abaixo cuida de tudo.

---

## Instalar

**Windows** (PowerShell):

```powershell
irm https://raw.githubusercontent.com/itlipe/lazyrip/main/install.ps1 | iex
```

**Linux / macOS**:

```bash
curl -fsSL https://raw.githubusercontent.com/itlipe/lazyrip/main/install.sh | sh
```

Depois disso, abra um terminal **novo** e digite:

```bash
lazyrip --version
```

Se aparecer um número de versão, deu certo.

### Instalar na mão

Se preferir fazer passo a passo (`uv` é um instalador de programas em Python):

```bash
uv tool install "lazyrip[tui] @ git+https://github.com/itlipe/lazyrip"
uvx --from playwright playwright install chromium
winget install aria2.aria2      # ou: sudo apt install aria2 / brew install aria2
```

### Atualizar

```bash
lazyrip update
```

Se aparecer `Acesso negado`, é porque o lazyrip está aberto: feche e rode de novo.

### Desinstalar

```bash
lazyrip uninstall
```

Mostra a lista do que vai apagar e pede confirmação. Sai o programa (via `uv`) e os
dados dele: `~/.lazyrip.conf`, `~/.lazyrip_cache.json` e a pasta de cache/capas/log.
**Os jogos baixados não são tocados.** O `aria2c` e o Chromium continuam instalados,
porque outros programas usam os dois — tire pelo gerenciador do sistema, se quiser.

---

## Usar

```bash
lazyrip                          # abre a TUI
lazyrip hollow knight            # busca direto
lazyrip hollow knight 1          # busca e baixa o resultado 1
lazyrip balatro -c 1             # só mostra nome, tamanho e hash (sem baixar)
lazyrip balatro -d               # lista os espelhos e pergunta qual usar
```

### Opções

| Opção | O que faz |
|---|---|
| `-d [N]` | baixa o resultado N; sem N, pergunta |
| `-c N` | lê nome, tamanho e hash sem baixar |
| `-m auto\|gofile\|bzzhr\|fileditch\|megadb` | escolhe o espelho |
| `-o PASTA` | pasta onde salvar (fica lembrada) |
| `-j N` | conexões paralelas (padrão 6) |
| `-v` | mede a velocidade de cada espelho |
| `-a` | inclui resultados parciais |
| `-p N` / `-n N` | página de resultados / quantos mostrar |
| `--open N` | abre o jogo N no navegador |
| `--version` | mostra a versão |

---

## Onde os jogos são salvos

Padrão: `./downloads/<nome do jogo>/`.

- **Na TUI**: `Ctrl+O` abre os discos e as pastas. `Tab` troca de disco, setas navegam,
  `Enter` escolhe. Fica salvo.
- **No terminal**: `lazyrip -o "D:\Jogos"`. Fica salvo.
- **Só naquela sessão**: `set LAZYRIP_DIR=D:\Jogos` antes de abrir.

A escolha fica guardada em `~/.lazyrip.conf`.

---

## TUI (a tela)

| Tecla | Ação |
|---|---|
| digitar + `Enter` | buscar |
| `↑` `↓` | andar na lista |
| `Enter` | baixar |
| `h` | detalhes (capa grande, sinopse, hashes) e `o` abre no navegador |
| `Esc` | cancela o download na hora / volta para a busca |
| `/` | voltar para o campo de busca |
| `Ctrl+O` | escolher a pasta de download |
| `q` | sair |

A capa aparece no painel da direita. Em terminal simples ela fica em "meio-bloco"
(meio borrada) — é limite do terminal, não defeito. Para desligar: `LAZYRIP_CAPA=off`.

---

## Se der erro

| Problema | O que fazer |
|---|---|
| "Playwright não instalado" | `python -m playwright install chromium` |
| "aria2c não encontrado" | `winget install aria2.aria2` (ou `apt`/`brew`) |
| Símbolos aparecem como `?` | console antigo. `LAZYRIP_ASCII=1` resolve |
| Nenhum resultado para um jogo que existe | tente `-a` ou um nome mais curto |
| HTTP 403 / Cloudflare recusou | tente outro espelho (`-m bzzhr`) ou `--open N` |
| Download grande falhou | rode de novo; se o parcial estiver no disco ele pode ser reaproveitado |
| Precisa ver o que acontece por dentro | `lazyrip <jogo> --debug` grava um diário com cada passo |

**Cancelar não pausa:** o `Esc` para o download na hora. Na maioria das vezes o pedaço
baixado é descartado na próxima tentativa, então conte com recomeçar.

---

## Segurança

Baixar jogo pirata significa lidar com servidores cheios de anúncio malicioso. A ferramenta
se protege assim:

- só baixa de servidores que ela conhece (lista fixa)
- fecha popups e impede que a página troque de site sozinha
- recusa arquivo que na verdade é página HTML ou executável disfarçado de `.rar`
- compara o tamanho com o anunciado
- confere o **hash** e, se não bater, **apaga o arquivo**
- nunca executa nada do que baixa

Nenhum site desse tipo é 100% confiável. A ferramenta foi montada seguindo as recomendações
do megathread do r/piracy — conferir nome, tamanho e hash antes de extrair e nunca clicar em
popup. Isso reduz o risco, não elimina: o hash impresso no final é a sua conferência.

---

## Licença

MIT — use, modifique e compartilhe por sua conta e risco.
