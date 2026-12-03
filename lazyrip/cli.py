"""CLI: argumentos, escolha de espelho, download e entrada da TUI."""

import argparse
import os
import sys
import time
import urllib.error
import webbrowser

from .base import DOTS, NO, OK
from .base import (C, CR, _USE_COLOR, __version__, ativar_log, downloads_dir, host_of,
                   human_size, log, sanitize, set_downloads_dir)
from .base import CACHE_FILE, CONFIG_ANTIGO, CONFIG_FILE, pasta_dados
from .busca import fetch_search, is_exact, is_partial, parse_results
from .download import download_direct, download_file  # noqa: F401
from .download import testar_integridade  # noqa: F401
from .espelhos import (choose_mirror, get_download_buttons, get_mirror_metadata,
                       melhor_espelho, mirror_kind, print_security_guide,
                       resolver_espelho, testar_espelhos)
from .saida import print_results

NOMES_ESPELHO = {"gofile": "GoFile", "bzzhr": "Buzzheavier",
                 "fileditch": "FileDitch", "megadb": "MegaDB"}

def download_result(r: dict, mirror: str = "auto", threads: int = 6) -> bool:
    """Lista os espelhos, deixa escolher e baixa com verificação."""
    print(f"\n  {C.DIM}{DOTS} procurando links de download em {r['url']}...{C.RESET}")
    try:
        btns = get_download_buttons(r["url"])
    except Exception as e:
        print(f"  {C.RED}{NO}{C.RESET} não consegui ler a página do jogo: {e}")
        return False
    if not btns:
        print(f"  {C.RED}{NO}{C.RESET} nenhum botão de download encontrado na página.")
        return False

    kinds = [mirror_kind(h) for _, h in btns]
    # automáticos primeiro: a numeração vira 1..N e o -m N segue esta ordem
    ordem = ([i for i, k in enumerate(kinds) if k != "manual"] +
             [i for i, k in enumerate(kinds) if k == "manual"])
    if ordem != list(range(len(btns))):
        btns = [btns[i] for i in ordem]
        kinds = [kinds[i] for i in ordem]
    automaticos = [i for i, k in enumerate(kinds) if k != "manual"]
    manuais = [i for i, k in enumerate(kinds) if k == "manual"]

    def _linha(i: int) -> str:
        label, href = btns[i]
        host = urllib.parse.urlparse(href).netloc
        if kinds[i] == "manual":
            return f"   {C.CYAN}{i + 1}{C.RESET}. {C.GRAY}{host}{C.RESET}  {C.DIM}{label}{C.RESET}"
        extra = f" {C.YELLOW}(sem hash publicado){C.RESET}" if kinds[i] == "megadb" else ""
        nome = NOMES_ESPELHO.get(kinds[i], kinds[i])
        return (f"   {C.CYAN}{i + 1}{C.RESET}. {C.GRAY}{host}{C.RESET}  "
                f"{C.GREEN}{OK} {nome}{C.RESET}{extra}  {C.DIM}{label}{C.RESET}")

    print(f"  {C.BOLD}Espelhos encontrados:{C.RESET}")
    if automaticos:
        print(f"\n  {C.GREEN}{OK} Automático{C.RESET}: "
              f"{C.DIM}a ferramenta resolve o link e baixa sozinha{C.RESET}")
        for i in automaticos:
            print(_linha(i))
    if manuais:
        print(f"\n  {C.YELLOW}! Manual{C.RESET}: "
              f"{C.DIM}abre no navegador, você baixa na mão{C.RESET}")
        for i in manuais:
            print(_linha(i))
    print()

    idx = choose_mirror(btns, mirror)
    if idx < 0:
        print(f"  {C.YELLOW}!{C.RESET} nada baixado.")
        return False
    href = btns[idx][1]
    kind = mirror_kind(href)

    if kind == "manual":
        print(f"  {C.YELLOW}!{C.RESET} {host_of(href)} não é automatizável (encurtador com\n"
              f"    armadilhas de anúncio). Lendo metadados para conferência manual...")
        metas = get_mirror_metadata(r["url"])
        print_security_guide(metas)
        webbrowser.open(r["url"])
        return False

    if kind in ("bzzhr", "fileditch", "megadb"):
        nome_espelho = {"bzzhr": "Buzzheavier", "fileditch": "FileDitch",
                        "megadb": "MegaDB"}[kind]
        dest_dir = os.path.join(downloads_dir(), sanitize(r["name"] or r["title"]))

        # O token do CDN do MegaDB morre em segundos e tem cota de requisições:
        # qualquer trabalho extra tem de vir ANTES de resolver o espelho.
        referencia = ""
        if kind == "megadb" and any(mirror_kind(h) == "bzzhr" for _, h in btns):
            # o arquivo do MegaDB é o MESMO upload do Buzzheavier (conferido byte a
            # byte): o hash publicado no bzzhr serve de referência sem baixar 2x
            print(f"  {C.DIM}{DOTS} lendo o hash de referência no Buzzheavier...{C.RESET}")
            try:
                metas = get_mirror_metadata(r["url"])
                referencia = next((m["sha256"] for m in metas
                                   if "bzzhr" in m["host"] and m["sha256"]), "")
            except Exception:
                referencia = ""
            if referencia:
                print(f"  {C.DIM}referência: {referencia}{C.RESET}")

        segundos = 30 if kind == "megadb" else 15
        print(f"  {C.DIM}{DOTS} resolvendo o espelho {nome_espelho} em segundo plano "
              f"(navegador oculto, ~{segundos}s)...{C.RESET}")
        try:
            info = resolver_espelho(kind, r["url"], href)
        except Exception as e:
            print(f"  {C.RED}{NO}{C.RESET} {e}")
            return False
        name = info["name"] or (sanitize(r["name"] or r["title"]) + ".rar")
        print(f"  {C.GREEN}{OK}{C.RESET} link direto obtido: {C.GRAY}{host_of(info['cdn_url'])}"
              f"{C.RESET} · {human_size(info['size'])}")
        print(f"  {C.DIM}arquivo: {name}{C.RESET}")
        if kind == "megadb":
            publicado = (f" ({info['sha256'][:16]}…)" if info.get("sha256") else "")
            print(f"  {C.YELLOW}!{C.RESET} o hash publicado pelo MegaDB{publicado} não "
                  f"corresponde ao arquivo servido (conferido em 3 downloads): não uso "
                  f"esse hash; valido tipo, tamanho e os CRCs internos (7z t).")
        elif info["sha256"]:
            print(f"  {C.DIM}SHA-256 publicado: {info['sha256']}{C.RESET}")
        else:
            print(f"  {C.YELLOW}!{C.RESET} o espelho não publica SHA-256; vou conferir "
                  f"tamanho e tipo do arquivo.")

        ok = False
        for tentativa in (1, 2):
            if tentativa == 2:
                # token expirado ou limite de requisições: espera e pede outro
                print(f"  {C.YELLOW}!{C.RESET} falhou: esperando 8s e pedindo um token "
                      f"novo ao MegaDB...")
                time.sleep(8)
                try:
                    info = resolver_espelho(kind, r["url"], href)
                except Exception as e:
                    print(f"  {C.RED}{NO}{C.RESET} {e}")
                    return False
            ok = download_direct(info["cdn_url"], name, dest_dir,
                                 size=info["size"],
                                 expected_sha256=(referencia if kind == "megadb"
                                                  else info["sha256"]),
                                 threads=threads, checagem_leve=(kind == "megadb"),
                                 tolerante=bool(referencia))
            if ok or kind != "megadb":
                break
        if ok and kind == "megadb":
            testar_integridade(os.path.join(dest_dir, sanitize(name)))
        return ok

    # GoFile
    print(f"  {C.DIM}{DOTS} resolvendo link do GoFile (navegador oculto, ~15s)...{C.RESET}")
    try:
        files = resolver_espelho("gofile", r["url"], href)["arquivos"]
    except Exception as e:
        print(f"  {C.RED}{NO}{C.RESET} {e}")
        webbrowser.open(r["url"])
        return False
    if not files:
        print(f"  {C.RED}{NO}{C.RESET} o GoFile não retornou arquivos (link pode ter expirado).")
        return False

    dest_dir = os.path.join(downloads_dir(), sanitize(r["name"] or r["title"]))
    total = sum(f["size"] for f in files)
    print(f"  {C.BOLD}{len(files)} arquivo(s){C.RESET} · {human_size(total)} no total -> "
          f"{C.BOLD}{dest_dir}/{C.RESET}\n")
    ok = True
    for i, f in enumerate(files, 1):
        print(f"  {C.CYAN}[{i}/{len(files)}]{C.RESET} {f['name']} ({human_size(f['size'])})")
        ok = download_file(f, dest_dir, threads) and ok
    return ok

def atualizar() -> int:
    """Reinstala a partir da mesma fonte usada na instalação (uv tool)."""
    import shutil
    import subprocess

    exe = shutil.which("uv")
    if not exe:
        print(f"  {C.YELLOW}!{C.RESET} uv não encontrado neste PATH. Atualize como instalou:")
        print("    pasta local:  rode o instalar.bat de novo")
        print(f"    do GitHub:    {C.BOLD}uv tool upgrade --reinstall lazyrip{C.RESET}")
        return 1

    print(f"  {C.DIM}{DOTS} atualizando com {C.BOLD}uv tool upgrade --reinstall lazyrip{C.RESET}")
    codigo = subprocess.run([exe, "tool", "upgrade", "--reinstall", "lazyrip"]).returncode
    if codigo != 0:
        print()
        print(f"  {C.YELLOW}!{C.RESET} não deu. Se a mensagem citou 'Acesso negado', é o próprio")
        print("    lazyrip em execução travando o arquivo: feche os terminais com ele")
        print(f"    aberto e rode {C.BOLD}lazyrip update{C.RESET} de novo.")
        return 1
    print()
    print(f"  {C.GREEN}{OK}{C.RESET} atualizado. Abra o lazyrip de novo para usar a versão nova.")
    return 0

def alvos_desinstalar() -> list:
    """O que a instalação deixa no disco. A pasta de download não entra na lista."""
    return [CONFIG_FILE, CONFIG_ANTIGO, CACHE_FILE, pasta_dados()]

def desinstalar() -> int:
    """Apaga o programa e os dados dele. Nunca toca nos jogos baixados."""
    import shutil
    import subprocess

    alvos = alvos_desinstalar()
    print(f"  {C.BOLD}vai apagar{C.RESET} (os jogos baixados ficam onde estão):")
    for alvo in alvos:
        if os.path.exists(alvo):
            print(f"    {alvo}")
    print(f"  {C.BOLD}e o programa{C.RESET} {C.DIM}uv tool uninstall lazyrip{C.RESET}")
    try:
        resposta = input("\n  continuar? [s/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        resposta = ""
    if resposta not in ("s", "sim", "y", "yes"):
        print("  nada foi apagado.")
        return 1

    for alvo in alvos:
        try:
            if os.path.isdir(alvo):
                shutil.rmtree(alvo, ignore_errors=True)
            elif os.path.exists(alvo):
                os.remove(alvo)
        except OSError as e:
            print(f"  {C.YELLOW}!{C.RESET} não consegui apagar {alvo}: {e}")

    exe = shutil.which("uv")
    if not exe:
        print(f"  {C.YELLOW}!{C.RESET} os dados foram apagados, mas o programa não saiu:")
        print(f"    uv não está neste PATH. Rode {C.BOLD}uv tool uninstall lazyrip{C.RESET}")
        return 1
    if subprocess.run([exe, "tool", "uninstall", "lazyrip"]).returncode != 0:
        print(f"  {C.YELLOW}!{C.RESET} o uv não conseguiu remover o programa. Se houver um")
        print("    terminal com o lazyrip aberto, feche e rode de novo.")
        return 1

    print(f"\n  {C.GREEN}{OK}{C.RESET} lazyrip removido. Ficaram o aria2c e o Chromium,")
    print("    que outros programas usam: tire com o gerenciador do sistema, se quiser.")
    return 0


def interactive_pick(results: list) -> None:
    """Pergunta um número e abre no navegador ou baixa."""
    try:
        choice = input(f"  {C.BOLD}Escolher qual número?{C.RESET} "
                       f"{C.GRAY}(Enter para pular){C.RESET} ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if not choice:
        return
    if not choice.isdigit() or not (1 <= int(choice) <= len(results)):
        print(f"  {C.RED}{NO}{C.RESET} Opção inválida: {choice} (escolha 1-{len(results)})\n")
        return
    r = results[int(choice) - 1]
    try:
        action = input(f"  {C.BOLD}O que fazer com '{r['name'] or r['title']}'?{C.RESET} "
                       f"{C.GRAY}[a]brir / [b]aixar / Enter cancela{C.RESET} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if action in ("a", "abrir"):
        webbrowser.open(r["url"])
        print(f"  {C.GREEN}{OK}{C.RESET} {C.BOLD}{r['name'] or r['title']}{C.RESET} "
              f"aberto no seu navegador\n")
    elif action in ("b", "baixar", "d", "download"):
        download_result(r)

# -------------------------------------------------------------------- TUI

def run_tui(threads: int = 16, fallback: bool = False) -> int:
    """Abre a interface Textual (lazyrip/tui.py).

    Retorna 2 quando o Textual não está instalado e `fallback` foi pedido, para o
    chamador seguir pelo prompt normal em vez de morrer.
    """
    if not (sys.stdout.isatty() and sys.stdin.isatty()):
        print("  A TUI precisa de um terminal interativo. Use os comandos normais.")
        return 1
    try:
        from .tui import run
    except ImportError:
        if fallback:
            print(f"  {C.YELLOW}!{C.RESET} TUI indisponível (pip install textual): "
                  f"seguindo pelo terminal.")
            return 2
        print("  A TUI agora usa Textual. Instale com: pip install textual")
        return 1
    return run(threads)

# ------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(
        prog="lazyrip", description="Pesquise e baixe jogos do steamrip.com",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
        epilog=(
            "uso rápido:\n"
            '  lazyrip                     abre a TUI: busca, espelhos, download\n'
            '  lazyrip hollow knight       busca (sem aspas)\n'
            '  lazyrip hollow knight 1     busca e já baixa o resultado 1\n'
            '  lazyrip -t                  abre a TUI (padrão sem argumentos)\n'
            '\noutras opções:\n'
            '  -a  inclui resultados parciais     -p 2  próxima página\n'
            '  -j 16  mais conexões = download mais rápido\n'
            '  -m gofile|bzzhr|fileditch|megadb  espelho   -c N  checa hashes\n'
            '  -o D:\\Jogos  pasta de destino: fica salva\n'
            '  lazyrip update  instala a versão mais nova\n'
            '  lazyrip uninstall  apaga o programa e os dados dele (não os jogos)\n'
        ),
    )
    ap.add_argument("-h", "--help", action="help", help="mostra esta ajuda e sai")
    ap.add_argument("--version", action="version",
                    version=f"lazyrip {__version__}")
    ap.add_argument("query", nargs="*",
                    help="nome do jogo (sem aspas) e, opcionalmente, o número para baixar")
    ap.add_argument("-p", "--page", type=int, default=1, help="página de resultados (padrão: 1)")
    ap.add_argument("-n", "--num", type=int, default=20,
                    help="máximo de resultados exibidos (padrão: 20)")
    ap.add_argument("--open", type=int, metavar="N", dest="open_n",
                    help="abre o resultado de número N no navegador")
    ap.add_argument("-d", "--download", nargs="?", const="ask", metavar="N",
                    dest="download_n", help="baixa o resultado N; sem N, pergunta qual")
    ap.add_argument("-o", "--out", metavar="PASTA",
                    help="pasta onde salvar: fica lembrada nas próximas vezes "
                         "(padrão: ./downloads)")
    ap.add_argument("-j", "--threads", type=int, default=6, metavar="N",
                    help="conexões paralelas no download (padrão: 6; 1 = uma só)")
    ap.add_argument("-v", "--speed", action="store_true",
                    help="testa a velocidade de cada espelho e usa o mais rápido")
    ap.add_argument("-m", "--mirror", metavar="ESPELHO", default="auto",
                    help="espelho: auto, gofile, bzzhr, fileditch, megadb ou o número "
                         "da lista (padrão: auto)")
    ap.add_argument("-c", "--check", type=int, metavar="N", dest="check_n",
                    help="lê os metadados (nome/tamanho/hash) dos espelhos do resultado N")
    ap.add_argument("-t", "--tui", action="store_true",
                    help="abre a TUI (é o padrão quando você não passa argumentos)")
    ap.add_argument("-i", "--interactive", action="store_true",
                    help="pergunta qual resultado abrir depois de listar")
    ap.add_argument("-a", "--all", action="store_true",
                    help="mostra também correspondências parciais")
    ap.add_argument("--debug", action="store_true",
                    help="grava o diário de diagnóstico (log) para investigar falhas")
    args = ap.parse_args()

    if args.query == ["update"]:
        return atualizar()

    if args.query == ["uninstall"]:
        return desinstalar()

    if args.out:
        # testa a pasta ANTES de salvar: caminho inválido não pode ficar no config
        pasta = os.path.abspath(os.path.expanduser(args.out))
        try:
            os.makedirs(pasta, exist_ok=True)
        except OSError as e:
            print(f"  {C.RED}{NO}{C.RESET} não consigo usar a pasta {pasta}: {e}")
            return 1
        set_downloads_dir(pasta)

    pedido = os.environ.get("LAZYRIP_LOG", "").strip()
    if args.debug or pedido:
        caminho = ativar_log("" if pedido in ("", "1") else pedido)
        print(f"  {C.DIM}diário: {caminho or '(não foi possível abrir)'}{C.RESET}")
    log(f"argv={sys.argv[1:]}")

    if args.tui:
        return run_tui(args.threads)

    # "lazyrip hollow knight 1" -> busca "hollow knight" e baixa o resultado 1
    words = list(args.query)
    if words and words[-1].isdigit() and args.download_n is None:
        args.download_n = words.pop()
    query = " ".join(words)

    # sem argumento, em terminal e sem outra ação: abre a TUI
    if (not query and not args.download_n and not args.check_n
            and not args.open_n and sys.stdout.isatty() and sys.stdin.isatty()):
        codigo = run_tui(args.threads, fallback=True)
        if codigo != 2:
            return codigo

    # sem argumento: pergunta o jogo
    if not query:
        try:
            query = input(f"{C.BOLD}Jogo:{C.RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not query:
            print(f"  {C.YELLOW}!{C.RESET} nada para buscar.")
            return 0

    site_nome = "steamrip.com"
    print(f"\n  {C.DIM}{DOTS} buscando \"{query}\" em {site_nome}...{C.RESET}",
          end=CR if _USE_COLOR else "\n")
    t_busca = time.time()
    try:
        page_html = fetch_search(query, args.page)
        all_results = parse_results(page_html)
    except urllib.error.HTTPError as e:
        print(f"  {C.RED}{NO} Erro: HTTP {e.code} do steamrip.com{C.RESET}")
        return 1
    except urllib.error.URLError as e:
        print(f"  {C.RED}{NO} Erro: não foi possível acessar o steamrip.com ({e.reason}){C.RESET}")
        return 1
    if _USE_COLOR:
        print(" " * 60, end=CR)  # limpa a linha de busca

    exact = [r for r in all_results if is_exact(r["title"], query)]
    partial = [r for r in all_results
               if not is_exact(r["title"], query) and is_partial(r["title"], query)]

    if args.all:
        results = (exact + partial)[: args.num]
        shown_partial = max(len(results) - min(len(exact), args.num), 0)
        note = (f"{len(exact)} exato(s) · {shown_partial} parcial(is)" if partial else "")
    else:
        results = exact[: args.num]
        note = (f"{len(partial)} outro(s) resultado(s) podem combinar: use -a para ver"
                if partial else "")

    print_results(results, query, args.page, note)

    if args.check_n:
        if not (1 <= args.check_n <= len(results)):
            print(f"  {C.RED}{NO}{C.RESET} Número inválido: {args.check_n}")
            return 1
        r = results[args.check_n - 1]
        print(f"\n  {C.DIM}{DOTS} lendo metadados dos espelhos de '{r['name'] or r['title']}' "
              f"(browser isolado, nada é baixado)...{C.RESET}")
        metas = get_mirror_metadata(r["url"])
        if not metas:
            print(f"  {C.YELLOW}!{C.RESET} nenhum espelho publicou metadados.")
        print_security_guide(metas)
        return 0

    # -d sem número: pergunta qual baixar (só quando há mais de um resultado)
    if args.download_n == "ask":
        if not results:
            return 0
        if len(results) == 1:
            args.download_n = "1"
        else:
            try:
                ans = input(f"  {C.BOLD}Baixar qual número?{C.RESET} "
                            f"{C.GRAY}1-{len(results)}, Enter cancela{C.RESET} ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            args.download_n = ans or None

    if args.download_n:
        try:
            n = int(args.download_n)
        except (TypeError, ValueError):
            print(f"  {C.RED}{NO}{C.RESET} número inválido: {args.download_n}")
            return 1
        if 1 <= n <= len(results):
            if args.speed and args.mirror == "auto":
                alvo = results[n - 1]
                try:
                    btns = get_download_buttons(alvo["url"])
                except Exception as e:
                    print(f"  {C.RED}{NO}{C.RESET} {e}")
                    return 1
                print(f"\n{C.BOLD}Comparando velocidades:{C.RESET}")

                def progresso(i, kind, res):
                    if res is None:
                        print(f"   {host_of(btns[i][1]):<24} {C.DIM}resolvendo...{C.RESET}")
                    elif res.get("velocidade"):
                        print(f"   {host_of(btns[i][1]):<24} "
                              f"{C.GREEN}{res['velocidade']:6.1f} MB/s{C.RESET} "
                              f"{C.GRAY}{res['latencia']} ms{C.RESET}")
                    else:
                        print(f"   {host_of(btns[i][1]):<24} {C.RED}falhou{C.RESET}")
                medidos = testar_espelhos(alvo["url"], btns, args.threads, progresso)
                melhor = melhor_espelho(medidos)
                if melhor is None:
                    print(f"  {C.YELLOW}!{C.RESET} nenhum espelho medido; usando o padrão")
                else:
                    args.mirror = str(melhor + 1)
                    print(f"  {C.GREEN}{OK}{C.RESET} escolhido: {host_of(btns[melhor][1])}\n")
            print(f"  {C.DIM}(busca em {time.time() - t_busca:.1f}s){C.RESET}")
            return 0 if download_result(results[n - 1], args.mirror, args.threads) else 1
        print(f"  {C.RED}{NO}{C.RESET} Número de resultado inválido: {n} (1-{len(results)})")
        return 1

    if args.open_n:
        if 1 <= args.open_n <= len(results):
            webbrowser.open(results[args.open_n - 1]["url"])
            print(f"  {C.GREEN}{OK}{C.RESET} Aberto: {results[args.open_n - 1]['url']}\n")
        else:
            print(f"  {C.RED}{NO}{C.RESET} Número de resultado inválido: {args.open_n} "
                  f"(1-{len(results)})")
            return 1
    elif args.interactive and results:
        interactive_pick(results)
    return 0


if __name__ == "__main__":
    sys.exit(main())
