"""Busca no steamrip.com, parsing dos resultados, capas e sinopses (Steam)."""

import html as html_mod
import json
import os
import re
import urllib.parse
import urllib.request

from .base import (BASE, UA, _cache_get, _cache_put, ascii_url, log, log_erro,
                   sanitize, sem_token)

# ------------------------------------------------------- busca / parsing

RESULT_RE = re.compile(
    r'<h2 class="thumb-title"><a href="([^"]+)">([^<]+)</a></h2>'
    r'[\s\S]*?(?:<span class="tagmetafield">([^<]*)</span>)?'
    r'[\s\S]*?<span class="game-meta-line">([^<]*)</span>'
)

def fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    log(f"GET {sem_token(url)}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        log_erro(f"GET {sem_token(url)}", e)
        raise

_SINOPSE_CACHE: dict = {}

SINOPSE_TTL = 7 * 86400  # sinopse não muda: 7 dias

STEAM_API = "https://store.steampowered.com/api"

def _steam_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))

def _nome_busca(nome: str) -> str:
    """Tira ruído do título do lazyrip: "(v1.0)", "[Build 123]", edições."""
    nome = re.sub(r"[\[(\(].*?[\])\)]", " ", nome)
    nome = re.sub(r"build\s*\d+", " ", nome, flags=re.I)
    return re.sub(r"\s+", " ", nome).strip()

def _melhor_appid(nome: str) -> int:
    """appid da Steam que melhor casa com o nome do jogo (0 = nenhum).

    Tenta o nome inteiro e vai encurtando: "DARK SOULS II SOTFS" não existe na
    busca da Steam, mas "DARK SOULS II" sim.
    """
    palavras = _nome_busca(nome).split()
    if not palavras:
        return 0
    alvo = set(_norm(" ".join(palavras)).split())
    tentativas = [" ".join(palavras[:n]) for n in range(len(palavras), 0, -1)][:4]
    for termo in tentativas:
        try:
            busca = _steam_json(f"{STEAM_API}/storesearch/?term={urllib.parse.quote(termo)}"
                                f"&l=brazilian&cc=BR")
        except Exception:
            return 0
        itens = [i for i in (busca.get("items") or [])
                 if i.get("id")
                 and not re.search(r"soundtrack|demo|beta|server|artbook|season pass|dlc",
                                   i.get("name", ""), re.I)]
        if not itens:
            continue
        melhor, pontuacao = 0, 0.0
        for item in itens:
            outras = set(_norm(item.get("name", "")).split())
            if not outras:
                continue
            nota = len(alvo & outras) / max(len(alvo), 1)
            if nota > pontuacao:
                melhor, pontuacao = int(item["id"]), nota
        if pontuacao >= 0.5 or len(itens) == 1:
            return melhor
    return 0

def _limpar_texto_steam(txt: str) -> str:
    txt = re.sub(r"<br\s*/?>|</p>", " ", txt or "", flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html_mod.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()

def fetch_sinopse(nome: str, limite: int = 600) -> str:
    """Sinopse em pt-BR vinda da loja da Steam (API pública, sem chave).

    Tenta o appid pelo nome; a descrição oficial vem em `short_description`.
    Se o pt-BR não existir, cai para o inglês. Falhou? string vazia.
    """
    nome = (nome or "").strip()
    if not nome:
        return ""
    chave = f"sinopse:{_norm(nome)}"
    if chave in _SINOPSE_CACHE:
        return _SINOPSE_CACHE[chave]
    # em disco também: cada hover custa duas idas à loja da Steam
    salvo = _cache_get(chave)
    if salvo is not None:
        _SINOPSE_CACHE[chave] = salvo
        return salvo
    try:
        appid = _melhor_appid(nome)
        log(f"sinopse: {nome!r} -> appid {appid or '(nenhum)'}")
        if not appid:
            return ""
        texto = ""
        for idioma in ("brazilian", "english"):
            dados = _steam_json(f"{STEAM_API}/appdetails?appids={appid}"
                                f"&l={idioma}&cc=BR")
            info = (dados.get(str(appid)) or {}).get("data") or {}
            texto = _limpar_texto_steam(info.get("short_description")
                                       or info.get("detailed_description") or "")
            if len(texto) > 40:
                break
    except Exception as e:
        log_erro(f"sinopse {nome!r}", e)
        return ""  # não cacheia: pode ser falha passageira
    if len(texto) > limite:
        corte = texto.rfind(". ", 0, limite)
        if corte > int(limite * 0.5):
            texto = texto[:corte + 1]
        else:
            texto = texto[:limite].rsplit(" ", 1)[0] + "..."
    _SINOPSE_CACHE[chave] = texto
    if texto:
        _cache_put(chave, texto, ttl=SINOPSE_TTL)
    return texto

def fetch_search(query: str, page: int) -> str:
    """Busca com cache de 15 min — repetir a mesma busca fica instantâneo."""
    url = f"{BASE}/?s={urllib.parse.quote(query)}"
    if page > 1:
        url += f"&paged={page}"
    cached = _cache_get(url)
    if cached:
        log(f"cache HIT busca {sem_token(url)}")
        return cached
    log(f"cache MISS busca {sem_token(url)}")
    page_html = fetch_html(url)
    _cache_put(url, page_html)
    return page_html

def clean_title(title: str) -> str:
    """Remove o ruído "Free Download" dos títulos."""
    t = re.sub(r"\s*free download\s*", " ", title, flags=re.I)
    return t.strip(" -–—")

def parse_results(page_html: str) -> list:
    results, seen = [], set()
    # capa de cada resultado: o retrato vem num background-image antes do título
    capas = {href: img for img, href in re.findall(
        r"background-image: url\(([^)]+)\)[\s\S]{0,600}?<h2 class=\"thumb-title\"><a href=\"([^\"]+)\"",
        page_html)}
    for href, title, version, meta in RESULT_RE.findall(page_html):
        url = href if href.startswith("http") else f"{BASE}/{href.lstrip('/')}"
        if url in seen:
            continue
        seen.add(url)
        parts = [p.strip() for p in meta.split("|")]
        year = parts[0] if len(parts) > 1 else ""
        size = parts[-1] if len(parts) > 1 else parts[0]
        raw = html_mod.unescape(title).strip()
        results.append({
            "title": raw,
            "name": clean_title(raw),
            "url": url,
            "year": year,
            "size": size,
            "version": html_mod.unescape(version or "").strip(),
            "image": capas.get(href, ""),
        })
    return results

# --------------------------------------------------------- correspondência

def _norm(s: str) -> str:
    """Normaliza para comparação: minúsculas, sem pontuação, espaços simples.
    Assim 'hollow knight silksong' casa com 'Hollow Knight: Silksong'."""
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()

def is_exact(title: str, query: str) -> bool:
    return _norm(query) in _norm(title)

def is_partial(title: str, query: str) -> bool:
    words = [w for w in _norm(query).split() if w]
    low = _norm(title)
    return any(w in low for w in words)

def capas_dir() -> str:
    """Pasta de cache das capas (fora do repo)."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache")
    d = os.path.join(base, "lazyrip", "capas")
    os.makedirs(d, exist_ok=True)
    return d

def baixar_capa(url: str, timeout: int = 30) -> str:
    """Baixa a capa do jogo uma única vez e devolve o caminho local ("" se falhar).

    O lazyrip responde 403 sem `Referer` do próprio site. Só aceita JPEG/PNG:
    nada de HTML de erro salvo como se fosse imagem.
    """
    if not url:
        return ""
    nome = sanitize(os.path.basename(urllib.parse.urlparse(url).path)) or "capa.jpg"
    dest = os.path.join(capas_dir(), nome)

    def _eh_imagem(cabeca: bytes) -> bool:
        return cabeca[:3] == b"\xff\xd8\xff" or cabeca[:8] == b"\x89PNG\r\n\x1a\n"

    if os.path.exists(dest):
        try:
            with open(dest, "rb") as fh:
                if _eh_imagem(fh.read(8)) and os.path.getsize(dest) > 2048:
                    return dest
        except OSError:
            pass
    try:
        req = urllib.request.Request(ascii_url(url), headers={"User-Agent": UA,
                                                             "Referer": BASE + "/"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            dados = r.read()
    except Exception as e:
        log_erro(f"capa {sem_token(ascii_url(url))}", e)
        return ""
    if not _eh_imagem(dados):
        log(f"capa recusada (não é JPEG/PNG): {sem_token(url)}")
        return ""
    # grava em .part e renomeia: downloads simultâneos nunca deixam arquivo pela metade
    tmp = dest + ".part"
    try:
        with open(tmp, "wb") as fh:
            fh.write(dados)
        os.replace(tmp, dest)
    except OSError as e:
        log_erro(f"gravar capa {dest}", e)
        return ""
    log(f"capa baixada {nome} ({len(dados)} bytes)")
    return dest
