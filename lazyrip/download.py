"""Download: aria2c (motor único), sondagem de CDN e verificação de integridade."""

import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from .base import NO, OK
from .base import (C, CR, EXEC_EXT, UA, UNIDADES,
                   _ARIA2_VERIFICOU,
                   _USE_COLOR, _sha256,
                   check_magic, host_of, human_size, is_trusted, log, sanitize)

def find_7z() -> str:
    """Caminho do 7-Zip/7zz, para testar os CRCs internos dos arquivos."""
    import shutil
    for nome in ("7z", "7zz", "7za"):
        caminho = shutil.which(nome)
        if caminho:
            return caminho
    for p in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if os.path.exists(p):
            return p
    return ""

def testar_integridade(path: str) -> None:
    """Confere os CRCs internos do arquivo com `7z t` (só rar/zip/7z).

    Verificação em nível de CONTEÚDO: pega corrupção e truncamento mesmo quando o
    espelho não publica hash válido. Não prova autenticidade — não assina nada.
    """
    import subprocess
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".rar", ".zip", ".7z"):
        return
    exe = find_7z()
    if not exe:
        print(f"  {C.DIM}7-Zip não encontrado: sem teste de integridade "
              f"(instale: winget install 7zip.7zip){C.RESET}")
        return
    try:
        r = subprocess.run([exe, "t", path], capture_output=True, timeout=1800)
    except Exception as e:
        print(f"  {C.DIM}não consegui rodar o teste de integridade: {e}{C.RESET}")
        return
    log(f"7z t {os.path.basename(path)}: código {r.returncode}")
    if r.returncode == 0:
        print(f"  {C.GREEN}{OK}{C.RESET} integridade interna conferida (CRCs do arquivo: OK)")
    else:
        print(f"  {C.YELLOW}!{C.RESET} o teste de integridade FALHOU: arquivo "
              f"corrompido ou truncado. Não extraia sem conferir.")


def _progress(got: int, size: int, speed: float) -> None:
    if size:
        frac = min(got / size, 1.0)
        filled = int(28 * frac)
        bar = C.GREEN + "█" * filled + C.GRAY + "░" * (28 - filled) + C.RESET
        eta = max((size - got) / speed, 0) if speed else 0
        sys.stdout.write(CR + "  " + bar
                         + f" {frac * 100:5.1f}%  {human_size(speed)}/s"
                         + f"  ETA {int(eta // 60)}m{int(eta % 60):02d}s  ")
    else:
        sys.stdout.write(CR + "  " + C.GREEN + "⬇ " + C.RESET
                         + human_size(got) + f" ({human_size(speed)}/s)  ")
    sys.stdout.flush()

def _range_probe(url: str, headers: dict) -> tuple:
    """Descobre o tamanho total, se aceita Range e os primeiros bytes."""
    h = dict(headers)
    h["Range"] = "bytes=0-511"
    h.setdefault("Accept-Encoding", "identity")
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=60) as r:
        head = r.read(512)
        cr = r.headers.get("content-range", "")
        total = 0
        if "/" in cr and cr.split("/")[-1].isdigit():
            total = int(cr.split("/")[-1])
        ctype = (r.headers.get("content-type") or "").lower()
        suporta = (r.status == 206 and total > 0)
    return head, total, suporta, ctype


_ARIA2_PATH = ""  # a varredura do WinGet custa caro e o binário não se move

def find_aria2() -> str:
    """Localiza o aria2c (PATH, winget, choco, scoop, Linux/macOS)."""
    global _ARIA2_PATH
    if _ARIA2_PATH:
        return _ARIA2_PATH
    for nome in ("aria2c", "aria2c.exe"):
        caminho = shutil.which(nome)
        if caminho:
            _ARIA2_PATH = caminho
            return caminho
    candidatos = []
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        base = os.path.join(local, "Microsoft", "WinGet", "Packages")
        if os.path.isdir(base):
            for pasta in os.listdir(base):
                if pasta.lower().startswith("aria2"):
                    for raiz, _, arquivos in os.walk(os.path.join(base, pasta)):
                        if "aria2c.exe" in arquivos:
                            candidatos.append(os.path.join(raiz, "aria2c.exe"))
    candidatos += [
        r"C:\ProgramData\chocolatey\bin\aria2c.exe",
        os.path.expanduser("~/scoop/shims/aria2c.exe"),
        "/usr/bin/aria2c",
        "/usr/local/bin/aria2c",
        "/opt/homebrew/bin/aria2c",
    ]
    for c in candidatos:
        if os.path.isfile(c):
            _ARIA2_PATH = c
            return c
    return ""

def parse_aria2_progress(linha: str):
    """Extrai (baixado, total, velocidade) da linha de progresso do aria2."""
    m = re.search(r"([\d.]+)(B|KiB|MiB|GiB|TiB)/([\d.]+)(B|KiB|MiB|GiB|TiB)", linha)
    if not m:
        return None
    got = float(m.group(1)) * UNIDADES[m.group(2)]
    total = float(m.group(3)) * UNIDADES[m.group(4)]
    v = re.search(r"DL:([\d.]+)(B|KiB|MiB|GiB)", linha)
    speed = float(v.group(1)) * UNIDADES[v.group(2)] if v else 0.0
    return got, total, speed

def _aria2_download(url: str, part: str, headers: dict, threads: int = 6,
                    sha256: str = "", size: int = 0, progress=None,
                    quiet: bool = False, cancelar=None) -> int:
    """Baixa com o aria2c — o único motor de download da ferramenta.

    Retorna 0 = ok, 2 = erro fatal (inclusive aria2c ausente).
    Com `progress`, chama progress(baixado, total, velocidade) em vez de imprimir.
    Com `cancelar` (função que devolve True), o aria2c é morto em ~0,2 s, mesmo
    que ele não esteja imprimindo progresso.
    """
    exe = find_aria2()
    if not exe:
        if not quiet:
            print(f"  {C.RED}{NO}{C.RESET} aria2c não encontrado: ele é o motor de download.")
            print(f"    Windows:        {C.BOLD}winget install aria2.aria2{C.RESET}")
            print(f"    Debian/Ubuntu:  {C.BOLD}sudo apt install aria2{C.RESET}")
            print(f"    macOS:          {C.BOLD}brew install aria2{C.RESET}")
        return 2

    raiz, nome = os.path.split(part)
    raiz = raiz or "."
    os.makedirs(raiz, exist_ok=True)

    # parcial de outra execução pode ter layout incompatível: recomeça
    ctr = part + ".aria2"
    if os.path.exists(part) and not os.path.exists(ctr):
        try:
            os.remove(part)
        except OSError:
            pass

    n = max(1, min(int(threads or 1), 16))
    cmd = [
        exe, url,
        f"-x{n}", f"-s{n}", "-k1M",
        "--file-allocation=none",
        "--continue=true",
        "--auto-file-renaming=false",
        "--allow-overwrite=false",
        "--max-tries=3",
        "--check-certificate=true",
        "--retry-wait=2",
        "--console-log-level=warn",
        "--download-result=hide",
        "--summary-interval=0",
        f"--user-agent={UA}",
        f"--dir={raiz}",
        f"--out={nome}",
    ]
    for k, v in headers.items():
        cmd.append(f"--header={k}: {v}")
    if sha256:
        cmd.append(f"--checksum=sha-256={sha256}")

    log("aria2c: " + " ".join(a for a in cmd[1:]
                             if not a.startswith("--header")
                             and "download_token" not in a))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    ultimo_print, saida = 0.0, []

    if cancelar is not None:
        def _vigia() -> None:
            """Cancela na hora: não depende de o aria2c falar alguma coisa."""
            while proc.poll() is None:
                if cancelar():
                    proc.terminate()
                    return
                time.sleep(0.2)

        threading.Thread(target=_vigia, daemon=True).start()

    try:
        for linha in proc.stdout:
            texto = linha.strip()
            if not texto:
                continue
            saida.append(texto)
            if len(saida) > 30:
                saida.pop(0)
            if "%" in texto:
                if progress:
                    dados = parse_aria2_progress(texto)
                    if dados:
                        progress(*dados)
                    continue
                if quiet or time.time() - ultimo_print < 0.8:
                    continue
                ultimo_print = time.time()
                sys.stdout.write(CR + "  " + C.GRAY + texto[:100] + C.RESET)
                sys.stdout.flush()
            elif not texto.startswith("[#") and not quiet:
                sys.stdout.write(CR + " " * 110 + CR + "  " + C.DIM
                                 + texto[:110] + C.RESET + "\n")
                sys.stdout.flush()
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        if not quiet:
            print()
            print(f"  {C.YELLOW}!{C.RESET} interrompido: o parcial ficou no disco")
        if not os.path.exists(part):
            try:
                if os.path.exists(ctr):
                    os.remove(ctr)
            except OSError:
                pass
        return 2

    if cancelar is not None and cancelar():
        if not quiet:
            print()
            print(f"  {C.YELLOW}!{C.RESET} cancelado: parcial em {part}")
        return 2

    if not quiet:
        print()
    try:
        if os.path.exists(ctr):
            os.remove(ctr)
    except OSError:
        pass

    _ARIA2_VERIFICOU[0] = bool(sha256) and proc.returncode == 0
    log(f"aria2c terminou com código {proc.returncode}")
    if proc.returncode != 0:
        codigos = {
            3: "arquivo não encontrado no servidor",
            9: "espaço em disco insuficiente",
            19: "falha de DNS ao resolver o servidor",
            22: "resposta HTTP inválida",
            24: "autenticação necessária/recusada",
            32: "CHECKSUM não confere (arquivo pode ser isca)",
        }
        msg = codigos.get(proc.returncode)
        if not msg:
            msg = (saida[-1] if saida else "erro desconhecido")[:120]
        if not quiet:
            print(f"  {C.RED}{NO}{C.RESET} aria2 falhou (código {proc.returncode}): {msg}")
        if proc.returncode in (3, 9, 19, 24, 32):
            return 2
        return 1
    return 0 if os.path.exists(part) else 1

def _fetch_to_file(url: str, part: str, size: int, headers: dict,
                   threads: int = 6, sha256: str = "", progress=None,
                   quiet: bool = False, cancelar=None) -> bool:
    """Baixa para `part` — motor único: aria2c (multi-conexão, retomada e hash).

    Não existe motor próprio: um downloader feito em casa é mais lento e tem mais
    superfície para erro do que o aria2c, que já é maduro e auditado.
    """
    _ARIA2_VERIFICOU[0] = False
    return _aria2_download(url, part, headers, threads, sha256, size,
                           progress, quiet, cancelar) == 0

def download_file(f: dict, dest_dir: str, threads: int = 6, progress=None,
                  quiet: bool = False, cancelar=None) -> bool:
    """Baixa um arquivo direto do GoFile (paralelo) com verificações."""
    ext = os.path.splitext(f["name"])[1].lower()
    if ext in EXEC_EXT:
        print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO por segurança: {f['name']} é executável ({ext}).")
        return False
    dest = os.path.join(dest_dir, sanitize(f["name"]))
    if os.path.exists(dest):
        print(f"  {C.YELLOW}!{C.RESET} já existe, pulando: {dest}")
        return True
    if not is_trusted(f["link"]):
        print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO: {host_of(f['link'])} não é host confiável.")
        return False

    headers = {"Authorization": f"Bearer {f['token']}", "User-Agent": UA}
    part = dest + ".part"
    try:
        head, total, suporta, ctype = _range_probe(f["link"], headers)
        kind = check_magic(head, f["name"])
        if not head:
            print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO: resposta vazia.")
            return False
        if kind in ("", "HTML (página, não arquivo!)", "PE/EXE", "ELF"):
            print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO: conteúdo suspeito ({kind or 'desconhecido'}).")
            return False
        size = total or f.get("size") or 0
        if threads > 1 and not quiet:
            print(f"  {C.DIM}aria2c · {threads} conexões{C.RESET}")
        _fetch_to_file(f["link"], part, size, headers, threads, "", progress, quiet,
                       cancelar)

        real = os.path.getsize(part)
        if size and abs(real - size) > max(size * 0.01, 1024 * 1024):
            print()
            print(f"  {C.RED}{NO}{C.RESET} tamanho baixado ({human_size(real)}) difere do "
                  f"esperado ({human_size(size)}): descartado.")
            os.remove(part)
            return False
        os.replace(part, dest)
        if _USE_COLOR:
            print(" " * 78, end=CR)
        print(f"  {C.GREEN}{OK}{C.RESET} salvo: {C.BOLD}{dest}{C.RESET} "
              f"({human_size(real)}, tipo: {kind})")
        print(f"  {C.DIM}SHA256: {_sha256(dest)}{C.RESET}")
        return True
    except KeyboardInterrupt:
        print()
        print(f"  {C.YELLOW}!{C.RESET} interrompido: parcial em: {part}")
        return False
    except Exception as e:
        print()
        print(f"  {C.RED}{NO}{C.RESET} falha ao baixar {f['name']}: {e}")
        if os.path.exists(part) and not os.path.exists(dest):
            try:
                os.remove(part)
            except Exception:
                pass
        return False

# -------------------------------------------------- download direto (CDN)

def diagnostico_part(part: str) -> str:
    """Por que o pedaço baixado não serve? (vira mensagem de erro legível).

    Espelhos às vezes respondem HTTP 200 com uma página de erro pequena quando o
    token expira ou o IP bate no limite de requisições — o aria2 baixa a página,
    termina com sucesso e o tamanho não confere. Sem isso o erro aparecia só como
    "tamanho difere do esperado".
    """
    try:
        with open(part, "rb") as fh:
            cabeca = fh.read(1024)
    except OSError:
        return ""
    tipo = check_magic(cabeca, part)
    if tipo == "HTML (página, não arquivo!)":
        texto = cabeca.decode("utf-8", "replace").lower()
        if any(p in texto for p in ("rate limit", "too many", "limit exceeded",
                                    "expired", "token", "forbidden", "error")):
            return ("o espelho devolveu uma página de erro — token expirado ou "
                    "limite de requisições")
        return "o espelho devolveu uma página web em vez do arquivo"
    if not tipo:
        return "o conteúdo baixado não parece um arquivo válido"
    return ""


def download_direct(url: str, name: str, dest_dir: str, size: int = 0,
                    expected_sha256: str = "", threads: int = 6, progress=None,
                    quiet: bool = False, status=None, checagem_leve: bool = False,
                    tolerante: bool = False, cancelar=None) -> bool:
    """Baixa uma URL direta de CDN conferindo tipo, tamanho e SHA-256.

    `checagem_leve`: não sonda o CDN antes (para servidores com token de uso
    limitado, como o MegaDB); confere tipo e tamanho no arquivo já baixado.
    `tolerante`: hash que não confere vira AVISO em vez de descarte (o hash veio
    de outro espelho e o repack pode ser diferente).
    """
    ext = os.path.splitext(name)[1].lower()
    log(f"download_direct {name} <- {host_of(url)} "
        f"({human_size(size) if size else 'tamanho ?'})")
    if ext in EXEC_EXT:
        log(f"BLOQUEADO extensão executável: {name}")
        print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO: {name} é executável ({ext}).")
        return False
    if not is_trusted(url):
        log(f"BLOQUEADO host não confiável: {host_of(url)}")
        print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO: host não confiável ({host_of(url)}).")
        return False
    dest = os.path.join(dest_dir, sanitize(name))
    if os.path.exists(dest):
        print(f"  {C.YELLOW}!{C.RESET} já existe, pulando: {dest}")
        return True

    headers = {"User-Agent": UA}
    part = dest + ".part"
    margem = 0.15 if checagem_leve else 0.01
    try:
        kind, total = "", 0
        if not checagem_leve:
            head, total, suporta, ctype = _range_probe(url, headers)
            kind = check_magic(head, name)
            if not head:
                print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO: resposta vazia.")
                return False
            if kind in ("", "HTML (página, não arquivo!)", "PE/EXE", "ELF"):
                print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO: conteúdo suspeito "
                      f"({kind or 'desconhecido'}).")
                return False
        if size and total and abs(total - size) > max(size * 0.01, 1024 * 1024):
            print(f"  {C.RED}{NO}{C.RESET} tamanho do CDN ({human_size(total)}) não bate com o "
                  f"esperado ({human_size(size)}): abortado.")
            return False
        size = total or size
        if threads > 1 and not quiet:
            print(f"  {C.DIM}aria2c · {threads} conexões{C.RESET}")
        _fetch_to_file(url, part, size, headers, threads,
                       "" if tolerante else expected_sha256,
                       progress, quiet, cancelar)

        real = os.path.getsize(part)
        if size and abs(real - size) > max(size * margem, 1024 * 1024):
            motivo = diagnostico_part(part)
            print()
            print(f"  {C.RED}{NO}{C.RESET} tamanho baixado ({human_size(real)}) difere do "
                  f"esperado ({human_size(size)}): arquivo descartado.")
            if motivo:
                print(f"    {motivo}")
                print(f"    dica: troque de espelho ({C.BOLD}-m bzzhr{C.RESET}) ou tente "
                      f"de novo em alguns minutos")
            log(f"tamanho divergente: {real} bytes (esperado {size}) {motivo}")
            os.remove(part)
            return False
        if checagem_leve:
            with open(part, "rb") as fh:
                kind = check_magic(fh.read(512), name)
            if kind in ("", "HTML (página, não arquivo!)", "PE/EXE", "ELF"):
                log(f"BLOQUEADO tipo do arquivo baixado: {kind or 'desconhecido'}")
                print()
                print(f"  {C.RED}{NO}{C.RESET} BLOQUEADO: o arquivo baixado é "
                      f"{kind or 'de tipo desconhecido'}: descartado.")
                os.remove(part)
                return False
        # o aria2c já confere o --checksum: não relê o arquivo inteiro (13 GB = minutos)
        if expected_sha256 and _ARIA2_VERIFICOU[0]:
            got_sha = expected_sha256
        else:
            if status:
                status("verificando SHA-256 do arquivo...")
            got_sha = _sha256(part)
        if expected_sha256 and got_sha != expected_sha256:
            if tolerante:
                print()
                print(f"  {C.YELLOW}!{C.RESET} o hash de referência não confere: pode ser "
                      f"outro repack. Arquivo mantido; compare você mesmo:")
                print(f"    referência: {expected_sha256}")
                print(f"    obtido:     {got_sha}")
            else:
                print()
                print(f"  {C.RED}{NO} ALERTA: SHA-256 não confere!{C.RESET}")
                print(f"    esperado: {expected_sha256}")
                print(f"    obtido:   {got_sha}")
                print("    Arquivo descartado: pode ser isca/malware.")
                os.remove(part)
                return False
        if expected_sha256 and got_sha == expected_sha256:
            print()
            print(f"  {C.GREEN}{OK}{C.RESET} SHA-256 confere com o publicado pelo espelho")

        os.replace(part, dest)
        if _USE_COLOR:
            print(" " * 78, end=CR)
        print(f"  {C.GREEN}{OK}{C.RESET} salvo: {C.BOLD}{dest}{C.RESET} "
              f"({human_size(real)}, tipo: {kind})")
        if not expected_sha256:
            print(f"  {C.DIM}SHA256: {got_sha}{C.RESET}")
        return True
    except KeyboardInterrupt:
        print()
        print(f"  {C.YELLOW}!{C.RESET} interrompido: parcial em: {part}")
        return False
    except Exception as e:
        print()
        print(f"  {C.RED}{NO}{C.RESET} falha no download: {e}")
        if os.path.exists(part) and not os.path.exists(dest):
            try:
                os.remove(part)
            except Exception:
                pass
        return False
