"""Espelhos: botões do post, resolução dos links (GoFile/Buzzheavier/FileDitch/MegaDB)."""

import base64
import re
import sys
import threading
import time
import urllib.parse

from .base import NO
from .base import (C, METADATA_HOSTS, UA, _HOSTS_EXTRA, host_of, human_size,
                   is_trusted, log, log_erro)
from .busca import fetch_html
from .download import check_magic

def get_download_buttons(post_url: str) -> list:
    """Extrai os botões de download da página do jogo [(rótulo, url), ...]."""
    page = fetch_html(post_url)
    btns = re.findall(r'<a href="([^"]+)"[^>]*class="shortc-button[^>]*>\s*([^<]*?)\s*<', page)
    out = []
    for href, label in btns:
        if href.startswith("//"):
            href = "https:" + href
        if not href.startswith(("https://", "http://")):
            continue
        out.append((label or "link", href))
    return out

# ------------------------------------------------------------- Playwright

def _launch_chromium(p, headless: bool):
    """Chromium completo: o 'headless shell' é detectado pelo Cloudflare,
    o Chromium real em modo headless (channel='chromium') passa.

    --disable-gpu: a resolução do link não precisa de GPU e isso evita que o
    processo de GPU do Chromium acione reset do driver de vídeo (nvlddmkm 153).
    """
    args = [
        "--disable-blink-features=AutomationControlled",
        "--disable-gpu",
        "--disable-gpu-compositing",
    ]
    if headless:
        try:
            navegador = p.chromium.launch(headless=True, channel="chromium", args=args)
            log("chromium: headless com channel=chromium")
            return navegador
        except Exception as e:
            log_erro("chromium channel=chromium (cai para o padrão)", e)
    log(f"chromium: headless={headless} (padrão)")
    return p.chromium.launch(headless=headless, args=args)

# ----------------------------------------------------------------- GoFile

def resolve_gofile(content_id: str) -> list:
    """Links diretos de um álbum do GoFile via browser oculto."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(
            "Playwright não está instalado. Para baixar, rode:\n"
            "    pip install playwright && python -m playwright install chromium\n"
            "(a busca continua funcionando sem ele — use --open para baixar pelo navegador)"
        )
    cap = {}
    with sync_playwright() as p:
        browser = _launch_chromium(p, True)
        ctx = browser.new_context(user_agent=UA, accept_downloads=False)
        pg = ctx.new_page()

        def on_resp(r):
            if "api.gofile.io/contents/" in r.url:
                try:
                    cap.update(r.json())
                except Exception:
                    pass

        pg.on("response", on_resp)
        try:
            pg.goto(f"https://gofile.io/d/{content_id}", timeout=60000,
                    wait_until="domcontentloaded")
            pg.wait_for_timeout(8000)
            btn = pg.query_selector('button:has-text("Download"), a:has-text("Download")')
            if btn:
                btn.click()
                pg.wait_for_timeout(5000)
            token = next((c["value"] for c in ctx.cookies() if c["name"] == "accountToken"), "")
        finally:
            browser.close()
    if not token:
        raise RuntimeError("não consegui o token de convidado do GoFile")
    files = []
    for ch in cap.get("data", {}).get("children", {}).values():
        if ch.get("link"):
            files.append({"name": ch.get("name") or "arquivo", "size": ch.get("size", 0),
                          "link": ch["link"], "token": token})
    return files

# ------------------------------------------------------------ Buzzheavier

def _bzhr_attempt(p, post_url: str, mirror_url: str, headless: bool) -> dict:
    """Resolve o link direto do Buzzheavier (bzzhr.to) sem abrir anúncio."""
    bzzhr_host = host_of(mirror_url)
    info = {"cdn_url": None, "name": "", "size": 0, "sha256": "", "md5": ""}
    browser = _launch_chromium(p, headless)
    ctx = browser.new_context(user_agent=UA, viewport={"width": 1366, "height": 800},
                              accept_downloads=False)
    ctx.add_init_script("window.open = function(){ return null; };"
                        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")
    pg = ctx.new_page()
    pg.on("popup", lambda q: q.close())
    allowed_hosts = {host_of(post_url), bzzhr_host}

    def route_guard(route):
        req = route.request
        try:
            if req.is_navigation_request() and req.frame == pg.main_frame:
                h = host_of(req.url)
                if h and h not in allowed_hosts:
                    route.abort()
                    return
        except Exception:
            pass
        route.continue_()

    ctx.route("**/*", route_guard)
    try:
        pg.goto(post_url, timeout=60000)
        pg.wait_for_timeout(1500)
        clicked = pg.evaluate(
            """(host) => { const a=[...document.querySelectorAll('a.shortc-button')]
                 .find(x=>(x.href||'').includes(host));
               if(!a) return false; a.target='_self'; a.click(); return true; }""",
            bzzhr_host.split(".")[0],
        )
        if not clicked:
            raise RuntimeError("botão do Buzzheavier não encontrado")
        pg.wait_for_url(f"**{bzzhr_host}/**", timeout=60000)
        pg.wait_for_timeout(6000)
        if host_of(pg.url) != bzzhr_host:
            raise RuntimeError("aba redirecionada para fora do espelho")

        txt = pg.inner_text("body")
        sha = re.search(r"SHA[- ]?256:?\s*([a-f0-9]{64})", txt, re.I)
        md5 = re.search(r"MD5:?\s*([a-f0-9]{32})", txt, re.I)
        title = pg.title().strip()
        nm = re.search(r"([\w\.\-\(\) ]+?\.(?:rar|zip|7z|iso))", title, re.I)
        if not nm:
            nm = re.search(r"([\w\.\-\(\) ]+?\.(?:rar|zip|7z|iso))", txt)
        info["sha256"] = sha.group(1).lower() if sha else ""
        info["md5"] = md5.group(1).lower() if md5 else ""
        info["name"] = nm.group(1).strip() if nm else ""

        btn_txt = pg.evaluate(
            "() => { const b=document.querySelector('.download-btn');"
            " return b ? b.textContent : ''; }"
        ) or ""
        sz = re.search(r"(\d+(?:[.,]\d+)?)\s?(KB|MB|GB|TB)", btn_txt, re.I)
        if not sz:
            sz = re.search(r"\b(\d+(?:[.,]\d+)?)\s?(KB|MB|GB|TB)\b", txt, re.I)
        if sz:
            mult = {"KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}[sz.group(2).upper()]
            info["size"] = int(float(sz.group(1).replace(",", ".")) * mult)
            info["size_text"] = f"{sz.group(1)} {sz.group(2).upper()}"

        onclick = pg.evaluate(
            "() => { const e=document.querySelector('[onclick*=copyDownloadLink]');"
            " return e ? e.getAttribute('onclick') : null; }"
        )
        if not onclick:
            raise RuntimeError("botão 'Copy download link' não encontrado")
        m = re.search(r"copyDownloadLink\('([^']+)'", onclick)
        if not m:
            raise RuntimeError("token de download não encontrado")
        token_path = m.group(1).replace(chr(92), "")

        status, redirect = pg.evaluate(
            """async (p) => { const r = await fetch(p, {headers: {'HX-Request': 'true'}});
                 return [r.status, r.headers.get('HX-Redirect')]; }""",
            token_path,
        )
        if not redirect:
            raise RuntimeError(f"sem link direto (HTTP {status}) — Cloudflare recusou")
        if not is_trusted(redirect):
            raise RuntimeError(f"link direto em host não confiável: {host_of(redirect)}")
        info["cdn_url"] = redirect

        probe = ctx.request.get(redirect, headers={"Range": "bytes=0-2047"})
        if probe.status not in (200, 206):
            raise RuntimeError(f"CDN respondeu HTTP {probe.status}")
        ctype = (probe.headers.get("content-type") or "").lower()
        if "html" in ctype:
            raise RuntimeError("o CDN devolveu página web em vez de arquivo")
        kind = check_magic(probe.body()[:512], info["name"])
        if kind in ("", "HTML (página, não arquivo!)", "PE/EXE", "ELF"):
            raise RuntimeError(f"conteúdo suspeito no CDN ({kind or 'desconhecido'})")
        total = probe.headers.get("content-range", "").split("/")[-1]
        if total.isdigit():
            real = int(total)
            # tolerância 15%: o site anuncia em GB decimal (4.0GB = 4e9) e o
            # CDN informa bytes (4 GiB = 4.29e9) — a diferença natural é ~7%
            if info["size"] and abs(real - info["size"]) > info["size"] * 0.15:
                raise RuntimeError(
                    f"tamanho real ({human_size(real)}) não bate com o anunciado "
                    f"({info.get('size_text') or human_size(info['size'])}): provável isca"
                )
            info["size"] = real
        info["kind"] = kind
        return info
    finally:
        try:
            browser.close()
        except Exception:
            pass

def resolve_buzzheavier(post_url: str, mirror_url: str) -> dict:
    """Resolve o link direto do Buzzheavier em modo OCULTO (headless)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(
            "Playwright não está instalado. Para baixar, rode:\n"
            "    pip install playwright && python -m playwright install chromium"
        )
    erros = []
    log(f"bzzhr: resolvendo {mirror_url}")
    with sync_playwright() as p:  # reiniciar o driver a cada tentativa custa ~0,5 s
        for headless in (True, False):
            try:
                return _bzhr_attempt(p, post_url, mirror_url, headless)
            except Exception as e:
                msg = str(e)
                erros.append(("modo oculto" if headless else "modo visível", msg))
                bloqueio = ("HTTP 403" in msg or "sem link direto" in msg
                            or "Just a moment" in msg or "Cloudflare" in msg)
                if headless and not bloqueio:
                    break
    raise RuntimeError("; ".join(f"{m}: {e}" for m, e in erros))

def _megadb_attempt(p, post_url: str, mirror_url: str, headless: bool) -> dict:
    """Resolve o link do MegaDB: página -> contador de 10s -> CDN fs*.megadb.xyz.

    O hash publicado na página (`data-full`) NÃO é o hash do arquivo servido
    (confirmado em 3 downloads completos, 2026-12-01): é só informativo. A
    verificação real vem do SHA-256 do Buzzheavier (mesmo upload) + `7z t`.

    Nenhuma requisição extra ao CDN: o token do `fs*.megadb.xyz` tem cota e
    expira rápido — sondar antes faz o download morrer em ~7 KB.
    """
    info = {"cdn_url": None, "name": "", "size": 0, "sha256": "", "md5": ""}
    browser = _launch_chromium(p, headless)
    try:
        ctx = browser.new_context(user_agent=UA, viewport={"width": 1366, "height": 800},
                                  accept_downloads=False)
        ctx.add_init_script("window.open = function(){ return null; };")
        pg = ctx.new_page()
        pg.on("popup", lambda q: q.close())
        capturado = {}
        # o arquivo nunca entra no navegador: só queremos a URL final
        ctx.route(re.compile(r".*\.(?:rar|zip|7z|iso)(?:\?.*)?$", re.I),
                  lambda route: route.abort())
        pg.on("request", lambda r: capturado.setdefault("url", r.url)
              if ".megadb.xyz" in r.url else None)
        pg.goto(post_url, timeout=60000)
        pg.wait_for_timeout(900)
        clicou = pg.evaluate(
            """() => { const a=[...document.querySelectorAll('a.shortc-button')]
                 .find(x=>(x.href||'').includes('megadb'));
               if(!a) return false; a.target='_self'; a.click(); return true; }""")
        if not clicou:
            raise RuntimeError("botão do MegaDB não encontrado")
        pg.wait_for_url("**megadb.net/**", timeout=45000)
        pg.wait_for_timeout(2500)
        if "/error" in pg.url:
            raise RuntimeError("o MegaDB recusou o link (Referer não aprovado)")
        info["name"] = pg.title().replace(" - MegaDB", "").strip()
        info["sha256"] = (pg.evaluate(
            "() => { const e=document.querySelector('.hash-value');"
            " return e ? e.dataset.full : ''; }") or "").lower()
        txt = pg.inner_text("body")
        sz = re.search(r"\b(\d+(?:[.,]\d+)?)\s?(KB|MB|GB|TB)\b", txt, re.I)
        if sz:
            mult = {"KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}[sz.group(2).upper()]
            info["size"] = int(float(sz.group(1).replace(",", ".")) * mult)
            info["size_text"] = f"{sz.group(1)} {sz.group(2).upper()}"

        pg.evaluate("() => { const b=document.querySelector('.download-btn');"
                    " if (b) b.click(); }")
        pg.wait_for_timeout(12500)  # contador de 10s + margem
        try:
            pg.click(".download-timer .download-btn", timeout=5000)
        except Exception:
            pass
        for _ in range(20):
            if capturado.get("url"):
                break
            pg.wait_for_timeout(1000)
        url = capturado.get("url")
        if not url:
            raise RuntimeError("o MegaDB não entregou o link do arquivo")
        if not is_trusted(url):
            raise RuntimeError(f"link direto em host não confiável: {host_of(url)}")
        # O token do CDN tem cota de requisições: qualquer sondagem antes gasta a
        # cota e o download real morre em ~7 KB. Então: NADA de probe aqui — o tipo
        # e os CRCs são conferidos depois, no arquivo baixado.
        log(f"megadb: link capturado em {host_of(url)} | "
            f"{info.get('name')} | {info.get('size')} bytes")
        info["cdn_url"] = url
        return info
    finally:
        try:
            browser.close()
        except Exception:
            pass

def resolve_megadb(post_url: str, mirror_url: str) -> dict:
    """Resolve o link do MegaDB em modo oculto."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(
            "Playwright não está instalado. Para baixar, rode:\n"
            "    pip install playwright && python -m playwright install chromium"
        )
    erros = []
    log(f"megadb: resolvendo {mirror_url}")
    with sync_playwright() as p:  # reiniciar o driver a cada tentativa custa ~0,5 s
        for headless in (True, False):
            try:
                return _megadb_attempt(p, post_url, mirror_url, headless)
            except Exception as e:
                msg = str(e)
                erros.append(("modo oculto" if headless else "modo visível", msg))
                bloqueio = ("HTTP 403" in msg or "Just a moment" in msg
                            or "Cloudflare" in msg or "não entregou o link" in msg)
                if headless and not bloqueio:
                    break
    raise RuntimeError("; ".join(f"{m}: {e}" for m, e in erros))

def _fileditch_attempt(p, post_url: str, mirror_url: str, headless: bool) -> dict:
    """Resolve o link do FileDitch sem baixar nada.

    Fluxo: página (referer do lazyrip) → o site roda uma prova-de-trabalho em
    WebAssembly (~10 s) e posta a solução → aparecem as cookies `fdg/fdq/csu` e o
    botão "📋 Copiar link de download" → o clipboard traz uma URL assinada
    (`.../<base64 de "ts:hmac:id/<caminho do arquivo>">`), que serve o arquivo
    direto com Range (206) e sem cookies.
    """
    host = host_of(mirror_url)
    info = {"cdn_url": None, "name": "", "size": 0, "sha256": "", "md5": ""}
    browser = _launch_chromium(p, headless)
    ctx = browser.new_context(user_agent=UA, viewport={"width": 1366, "height": 800},
                              accept_downloads=False,
                              permissions=["clipboard-read", "clipboard-write"])
    ctx.add_init_script("window.open = function(){ return null; };"
                        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")
    pg = ctx.new_page()
    pg.on("popup", lambda q: q.close())

    def _js(codigo: str, padrao=None):
        """evaluate tolerante: o clique dispara navegação e o Playwright derruba
        o contexto JS ("Execution context was destroyed"). Não é falha."""
        try:
            return pg.evaluate(codigo)
        except Exception as e:
            erro = str(e)
            if "Execution context was destroyed" in erro or "navigating" in erro:
                return padrao
            raise

    try:
        pg.goto(post_url, timeout=60000)
        pg.wait_for_timeout(1500)
        clicou = _js(
            """() => { const a=[...document.querySelectorAll('a.shortc-button')]
                 .find(x=>(x.href||'').includes('fileditch'));
               if(!a) return false; a.target='_self'; a.click(); return true; }""",
            padrao=True,
        )
        if not clicou:
            raise RuntimeError("botão do FileDitch não encontrado")
        pg.wait_for_url("**fileditch**", timeout=60000)
        if host_of(pg.url) != host:
            raise RuntimeError("aba redirecionada para fora do espelho")
        if not pg.url.endswith((".rar", ".zip", ".7z", ".iso")):
            raise RuntimeError("link do espelho não aponta para um arquivo")

        # espera a prova-de-trabalho liberar o botão de copiar link
        pronto = False
        for _ in range(24):
            pg.wait_for_timeout(1000)
            if _js("() => !!document.querySelector('.btn-dlcopy')"):
                pronto = True
                break
        if not pronto:
            raise RuntimeError("FileDitch não liberou o link (prova-de-trabalho)")
        _js("() => document.querySelector('.btn-dlcopy').click()")
        pg.wait_for_timeout(2000)
        try:
            link = pg.evaluate("() => navigator.clipboard.readText()")
        except Exception:
            link = ""
        if not link or not link.startswith("http"):
            raise RuntimeError("não consegui ler o link copiado pelo FileDitch")

        # confere que a URL assinada aponta para ESTE arquivo. O link do espelho
        # pode trazer o caminho num parâmetro (`?f=/alpha1/<id>/arquivo.rar`), então
        # a comparação é pelo NOME do arquivo, não pelo caminho do espelho.
        esperado = urllib.parse.unquote(urllib.parse.urlparse(pg.url).path.rsplit("/", 1)[-1])
        try:
            payload = base64.b64decode(link.split("/", 3)[3] + "===").decode("utf-8", "replace")
        except Exception:
            payload = ""
        variantes = {esperado, urllib.parse.quote(esperado),
                     urllib.parse.quote_plus(esperado)}
        if not esperado or not any(v and v in payload for v in variantes):
            raise RuntimeError("link copiado não corresponde ao arquivo do espelho")
        info["cdn_url"] = link

        # sonda: tipo, tamanho real, magic bytes e nome do anexo
        probe = ctx.request.get(link, headers={"Range": "bytes=0-2047"})
        if probe.status not in (200, 206):
            raise RuntimeError(f"CDN respondeu HTTP {probe.status}")
        if "html" in (probe.headers.get("content-type") or "").lower():
            raise RuntimeError("o CDN devolveu página web em vez de arquivo")
        disp = probe.headers.get("content-disposition") or ""
        nm = re.search(r'filename="?([^";]+)"?', disp)
        info["name"] = nm.group(1).strip() if nm else (mirror_url.split("/")[-1])
        kind = check_magic(probe.body()[:512], info["name"])
        if kind in ("", "HTML (página, não arquivo!)", "PE/EXE", "ELF"):
            raise RuntimeError(f"conteúdo suspeito no CDN ({kind or 'desconhecido'})")
        total = probe.headers.get("content-range", "").split("/")[-1]
        if total.isdigit():
            info["size"] = int(total)
        info["kind"] = kind
        _HOSTS_EXTRA.add(host_of(link))     # liberado só após as checagens acima
        return info
    finally:
        try:
            browser.close()
        except Exception:
            pass


def resolve_fileditch(post_url: str, mirror_url: str) -> dict:
    """Resolve o link do FileDitch em modo oculto."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(
            "Playwright não está instalado. Para baixar, rode:\n"
            "    pip install playwright && python -m playwright install chromium"
        )
    erros = []
    log(f"fileditch: resolvendo {mirror_url}")
    with sync_playwright() as p:  # reiniciar o driver a cada tentativa custa ~0,5 s
        for headless in (True, False):
            try:
                return _fileditch_attempt(p, post_url, mirror_url, headless)
            except Exception as e:
                msg = str(e)
                erros.append(("modo oculto" if headless else "modo visível", msg))
                bloqueio = ("HTTP 403" in msg or "Just a moment" in msg
                            or "Cloudflare" in msg)
                if headless and not bloqueio:
                    break
    raise RuntimeError("; ".join(f"{m}: {e}" for m, e in erros))

RESOLVEDORES = {"bzzhr": resolve_buzzheavier, "fileditch": resolve_fileditch,
               "megadb": resolve_megadb}

def resolver_espelho(kind: str, post_url: str, href: str) -> dict:
    """Resolve o espelho e devolve o dicionário de info (GoFile: lista de arquivos)."""
    if kind == "gofile":
        cid = href.split("/d/")[-1].split("?")[0]
        arquivos = resolve_gofile(cid)
        if not arquivos:
            raise RuntimeError("GoFile não retornou arquivos")
        return {"arquivos": arquivos}
    return RESOLVEDORES[kind](post_url, href)

def alvo_do_info(info: dict) -> tuple:
    """(url, headers, nome, tamanho) do primeiro arquivo resolvido."""
    if "arquivos" in info:
        f = info["arquivos"][0]
        return f["link"], {"Authorization": f"Bearer {f['token']}"}, f["name"], f["size"]
    return info["cdn_url"], {}, info["name"], info["size"]

def medir_velocidade(url: str, headers: dict = None, conexoes: int = 8,
                     amostra_por_conexao: int = 256 * 1024, timeout: int = 30):
    """Mede (latência_ms, MB/s) baixando uma faixa pequena em N conexões.

    O download real usa várias conexões (aria2 `-x`), e os servidores costumam
    limitar a velocidade POR CONEXÃO — medir com uma só subestima muito. Aqui as
    faixas são baixadas em paralelo e a vazão é a soma de todas.
    """
    h_base = dict(headers or {})
    h_base.setdefault("User-Agent", UA)
    n = max(1, min(int(conexoes or 1), 16))
    fatias = []

    def baixar(indice: int):
        ini = indice * amostra_por_conexao
        fim = ini + amostra_por_conexao - 1
        h = dict(h_base)
        h["Range"] = f"bytes={ini}-{fim}"
        try:
            with urllib.request.urlopen(
                    urllib.request.Request(url, headers=h), timeout=timeout) as r:
                if r.status not in (200, 206):
                    return None
                primeiro = r.read(65536)
                t1 = time.time() if primeiro else None
                resto = r.read(amostra_por_conexao)  # 200 = servidor ignorou o Range
                if not primeiro:
                    return None
                fatias.append((t1, time.time(), len(primeiro) + len(resto)))
                return True
        except Exception:
            return None

    inicio = time.time()
    threads = [threading.Thread(target=baixar, args=(i,), daemon=True) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout + 5)
    if not fatias:
        return None

    primeiro_byte = min(f[0] for f in fatias)
    ultimo = max(f[1] for f in fatias)
    janela = max(ultimo - primeiro_byte, 0.001)
    total = sum(f[2] for f in fatias)
    vazao = total / janela / 1e6
    return int((primeiro_byte - inicio) * 1000), vazao

MAX_PARALELO = 3  # cada Chromium come ~400 MB: 3 mede rápido e roda em PC fraco

def _medir_espelho(post_url: str, href: str, kind: str, threads: int) -> dict:
    """Resolve o espelho e mede a velocidade (roda na thread do espelho)."""
    try:
        info = resolver_espelho(kind, post_url, href)
        url, headers, _, _ = alvo_do_info(info)
        # amostra leve: no máximo 8 conexões e 2 MB por espelho
        medida = medir_velocidade(url, headers, conexoes=min(threads, 8))
        return {"info": info, "kind": kind,
                "latencia": medida[0] if medida else None,
                "velocidade": medida[1] if medida else None}
    except Exception as e:
        return {"info": None, "kind": kind, "erro": str(e)[:80],
                "latencia": None, "velocidade": None}

def testar_espelhos(post_url: str, btns: list, threads: int = 6,
                    progresso=None, paralelo: int = MAX_PARALELO) -> dict:
    """Resolve e mede a velocidade de cada espelho automatizável — em paralelo.

    Um espelho morto espera o próprio timeout sem segurar os outros: o tempo
    total passa a ser o do espelho mais lento, não a soma de todos.
    Devolve {índice: {"info": info, "latencia": ms, "velocidade": MB/s}}.
    """
    fila = [(i, href, mirror_kind(href)) for i, (_, href) in enumerate(btns)]
    fila = [item for item in fila if item[2] != "manual"]
    resultados, trava, voz = {}, threading.Lock(), threading.Lock()

    def avisar(*args):
        # uma linha por vez: três espelhos falando junto embaralham o terminal
        if progresso:
            with voz:
                progresso(*args)

    def trabalhador():
        while True:
            with trava:
                if not fila:
                    return
                i, href, kind = fila.pop(0)
            avisar(i, kind, None)
            res = _medir_espelho(post_url, href, kind, threads)
            with trava:
                resultados[i] = res
            avisar(i, kind, res)

    equipe = [threading.Thread(target=trabalhador, daemon=True)
              for _ in range(max(1, min(int(paralelo or 1), len(fila) or 1)))]
    for t in equipe:
        t.start()
    for t in equipe:
        t.join()
    return resultados

def melhor_espelho(resultados: dict):
    """Índice do espelho mais rápido (maior MB/s), ou None."""
    validos = [(i, r["velocidade"]) for i, r in resultados.items() if r.get("velocidade")]
    if not validos:
        return None
    return max(validos, key=lambda x: x[1])[0]

# ------------------------------------------------- metadados e segurança

def get_mirror_metadata(post_url: str, timeout_s: int = 60) -> list:
    """Lê os metadados publicados pelos espelhos (nome, tamanho, MD5, SHA-256).

    Navega na MESMA aba (nunca abre popup) e nunca clica em botão de download.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return []
    metas = []
    try:
        with sync_playwright() as p:
            b = _launch_chromium(p, True)
            ctx = b.new_context(user_agent=UA, accept_downloads=False)
            ctx.add_init_script("window.open = function(){ return null; };")
            pg = ctx.new_page()
            pg.on("popup", lambda q: q.close())
            # só tenta os espelhos que realmente existem nesta página
            pg.goto(post_url, timeout=timeout_s * 1000)
            pg.wait_for_timeout(1200)
            presentes = set()
            for btn in pg.query_selector_all("a.shortc-button"):
                h = btn.get_attribute("href") or ""
                presentes.add(host_of("https:" + h if h.startswith("//") else h))
            alvos = [h for h in METADATA_HOSTS if any(h in x for x in presentes)]
            for host in alvos:
                try:
                    pg.goto(post_url, timeout=timeout_s * 1000)
                    pg.wait_for_timeout(1200)
                    clicou = pg.evaluate(
                        """(host) => { const a=[...document.querySelectorAll('a.shortc-button')]
                             .find(x=>(x.href||'').includes(host));
                           if(!a) return false; a.target='_self'; a.click(); return true; }""",
                        host,
                    )
                    if not clicou:
                        continue
                    pg.wait_for_url(f"**{host}/**", timeout=30000)
                    pg.wait_for_timeout(3500)
                    if pg.url.startswith(post_url):
                        continue
                    txt = pg.inner_text("body")
                    title = pg.title()
                    nome = re.search(r"([\w\.\-\(\) ]+?\.(?:rar|zip|7z|iso))", title, re.I) \
                        or re.search(r"([\w\.\-\(\) ]+?\.(?:rar|zip|7z|iso))", txt, re.I)
                    btn_txt = pg.evaluate(
                        "() => { const b=document.querySelector('.download-btn');"
                        " return b ? b.textContent : ''; }") or ""
                    size = re.search(r"(\d+(?:[.,]\d+)?\s?[KMGT]B)", btn_txt, re.I) \
                        or re.search(r"(\d+(?:[.,]\d+)?\s?[KMGT]B)", txt, re.I)
                    sha = re.search(r"S[Hh][Aa][- ]?2?5?6?:?\s*([a-f0-9]{64})", txt, re.I) \
                        or re.search(r"(?:hash|checksum|MD5)\s*:?\s*([a-f0-9]{64})", txt, re.I)
                    md5 = re.search(r"MD5:?\s*([a-f0-9]{32})", txt, re.I)
                    if sha and md5 and sha.group(1).startswith(md5.group(1)):
                        md5 = None  # o site rótula o SHA-256 como "MD5" (MegaDB)
                    log(f"metadata {host}: {nome.group(1) if nome else '?'} "
                        f"sha={'sim' if sha else 'não'} md5={'sim' if md5 else 'não'}")
                    if nome or sha or md5:
                        metas.append({
                            "host": host_of(pg.url),
                            "file": (nome.group(1).strip() if nome else "?"),
                            "size": (size.group(1).strip() if size else "?"),
                            "sha256": (sha.group(1).lower() if sha else ""),
                            "md5": (md5.group(1).lower() if md5 else ""),
                        })
                except Exception:
                    continue
            b.close()
    except Exception:
        pass
    return metas

def print_security_guide(metas: list) -> None:
    """Orientações do Pirated Games Mega Thread (rentry.org/pgames)."""
    print(f"  {C.BOLD}! Segurança (rentry.org/pgames):{C.RESET}")
    print(f"    - Use {C.BOLD}Firefox{C.RESET} + uBlock Origin "
          f"(lista {C.DIM}https://plainraw.com/raw/tdlblock{C.RESET})")
    print(f"      + ViolentMonkey com o script {C.DIM}bypass-all-shortlinks-debloated{C.RESET}")
    print(f"    - {C.BOLD}Nunca{C.RESET} clique botões que abram popups/outras abas estranhas")
    print(f"    - Antes de executar QUALQUER arquivo: confira {C.BOLD}nome, tamanho e hash{C.RESET}")
    if metas:
        print(f"\n  {C.BOLD}Metadados publicados pelos espelhos (use para conferir):{C.RESET}")
        for m in metas:
            extra = (f" · SHA256 {m['sha256']}" if m["sha256"] else "") + \
                    (f" · MD5 {m['md5']}" if m["md5"] else "")
            print(f"    {C.GRAY}{m['host']}{C.RESET} -> {C.BOLD}{m['file']}{C.RESET} "
                  f"· {m['size']}{extra}")
    print()

# ------------------------------------------------------------ escolha/download

def mirror_kind(href: str) -> str:
    """Classifica o espelho: 'gofile', 'bzzhr', 'fileditch', 'megadb' ou 'manual'."""
    h = host_of(href)
    if "gofile.io" in h:
        return "gofile"
    if "bzzhr.to" in h or "buzzheavier.com" in h:
        return "bzzhr"
    if "megadb.net" in h:
        return "megadb"
    if "fileditch" in h:
        return "fileditch"
    return "manual"

def choose_mirror(btns: list, mirror: str) -> int:
    """Decide de qual espelho baixar. Retorna o índice (0-based), ou -1."""
    kinds = [mirror_kind(h) for _, h in btns]
    auto = next((i for i, k in enumerate(kinds) if k == "gofile"), None)
    if auto is None:
        auto = next((i for i, k in enumerate(kinds) if k == "bzzhr"), None)
    if auto is None:
        auto = next((i for i, k in enumerate(kinds) if k == "fileditch"), None)
    if auto is None:  # último recurso: MegaDB é resolvido, mas sem hash confiável
        auto = next((i for i, k in enumerate(kinds) if k == "megadb"), None)

    if mirror and mirror != "auto":
        if mirror.isdigit():
            i = int(mirror) - 1
            if 0 <= i < len(btns):
                return i
            print(f"  {C.RED}{NO}{C.RESET} espelho {mirror} não existe (escolha 1-{len(btns)}).")
            return -1
        if mirror in ("gofile", "bzzhr", "fileditch", "megadb"):
            i = next((n for n, k in enumerate(kinds) if k == mirror), None)
            if i is None:
                print(f"  {C.RED}{NO}{C.RESET} este jogo não tem espelho {mirror}.")
                return -1
            return i
        return -1 if auto is None else auto

    if len(btns) > 1 and sys.stdin.isatty():
        dica = f" (Enter = {auto + 1})" if auto is not None else " (Enter = cancelar)"
        try:
            ans = input(f"  {C.BOLD}De qual espelho baixar?{C.RESET} "
                        f"{C.GRAY}1-{len(btns)}{dica}{C.RESET} ").strip()
        except EOFError:
            return -1 if auto is None else auto
        except KeyboardInterrupt:
            print()
            return -1
        if not ans:
            return -1 if auto is None else auto
        if ans.isdigit() and 1 <= int(ans) <= len(btns):
            return int(ans) - 1
        print(f"  {C.RED}{NO}{C.RESET} opção inválida: {ans}")
        return -1
    if auto is not None:
        return auto
    # só existem espelhos manuais: segue para a orientação/abertura no navegador
    return 0 if btns else -1
