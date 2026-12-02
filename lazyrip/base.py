"""Constantes, cores, utilidades, segurança de host e log de diagnóstico."""

import json
import os
import re
import sys
import time
import urllib.parse

BASE = "https://steamrip.com"

__version__ = "0.1.0"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

DOWNLOADS_DIR = "downloads"  # padrão de fábrica

CONFIG_FILE = os.path.join(os.path.expanduser("~"), ".lazyrip.conf")
# nome usado antes da troca: quem já tinha escolhido a pasta não perde a escolha
CONFIG_ANTIGO = os.path.join(os.path.expanduser("~"), ".steamrip.conf")

_DOWNLOADS_ESCOLHIDA = None


def _config_ler() -> dict:
    for caminho in (CONFIG_FILE, CONFIG_ANTIGO):
        try:
            with open(caminho, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            continue
    return {}


def _config_gravar(**campos) -> None:
    try:
        dados = _config_ler()
        dados.update(campos)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def downloads_dir() -> str:
    """Pasta onde os jogos são salvos.

    Ordem: escolha desta execução (-o) > LAZYRIP_DIR > pasta lembrada > ./downloads.
    """
    return (_DOWNLOADS_ESCOLHIDA or os.environ.get("LAZYRIP_DIR")
            or _config_ler().get("pasta") or DOWNLOADS_DIR)


def set_downloads_dir(caminho: str, lembrar: bool = True) -> str:
    """Fixa a pasta de downloads. Retorna o caminho absoluto, com ~ expandido.

    Com lembrar=True (padrão) a escolha vale para as próximas execuções.
    """
    global _DOWNLOADS_ESCOLHIDA
    _DOWNLOADS_ESCOLHIDA = os.path.abspath(os.path.expanduser(caminho))
    if lembrar:
        _config_gravar(pasta=_DOWNLOADS_ESCOLHIDA)
    return _DOWNLOADS_ESCOLHIDA

CR = chr(13)  # retorno de carro (barra de progresso)

CACHE_FILE = os.path.join(os.path.expanduser("~"), ".lazyrip_cache.json")

CACHE_TTL = 900  # 15 min: buscas repetidas ficam instantâneas

def _cache_get(key: str):
    try:
        with open(CACHE_FILE, encoding="utf-8") as f:
            item = json.load(f).get(key)
        if item and time.time() - item.get("t", 0) < item.get("x", CACHE_TTL):
            return item.get("h")
    except Exception:
        pass
    return None

def _cache_put(key: str, value: str, ttl: int = CACHE_TTL) -> None:
    try:
        data = {}
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, encoding="utf-8") as f:
                data = json.load(f)
        now = time.time()
        data = {k: v for k, v in data.items()
                if now - v.get("t", 0) < v.get("x", CACHE_TTL)}
        data[key] = {"t": now, "h": value, "x": ttl}
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass

# ------------------------------------------------------------------- cores

def _colors_enabled() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


if os.name == "nt":
    os.system("")  # ativa sequências ANSI no console do Windows

_USE_COLOR = _colors_enabled()

class C:
    """Códigos ANSI; viram string vazia quando a cor está desativada."""
    _on = _USE_COLOR
    RESET = "\x1b[0m" if _on else ""
    BOLD = "\x1b[1m" if _on else ""
    DIM = "\x1b[2m" if _on else ""
    CYAN = "\x1b[36m" if _on else ""
    GREEN = "\x1b[32m" if _on else ""
    YELLOW = "\x1b[33m" if _on else ""
    MAGENTA = "\x1b[35m" if _on else ""
    BLUE = "\x1b[34m" if _on else ""
    RED = "\x1b[31m" if _on else ""
    GRAY = "\x1b[90m" if _on else ""

def _cp_console():
    """Code page do console no Windows (65001 = UTF-8); None fora do console."""
    if os.name != "nt":
        return 65001
    try:
        import ctypes
        return ctypes.windll.kernel32.GetConsoleOutputCP()
    except Exception:
        return None


def _glifo(preferido: str, alternativa: str) -> str:
    """Glifo do console; cai para ASCII quando o terminal nao sabe desenhar.

    cmd/conhost antigo (cp850) troca esses simbolos por "?" — nesse caso usa ASCII.
    A variavel de ambiente LAZYRIP_ASCII=1 forca o modo ASCII.
    """
    if os.environ.get("LAZYRIP_ASCII"):
        return alternativa
    if os.environ.get("LAZYRIP_UNICODE"):
        return preferido
    try:
        preferido.encode(getattr(sys.stdout, "encoding", None) or "ascii")
    except (UnicodeEncodeError, LookupError):
        return alternativa
    codigo = _cp_console()
    if codigo is not None and codigo != 65001:
        return alternativa  # console com code page antigo desenha "?"
    return preferido

OK = _glifo("✓", "+")
NO = _glifo("✗", "-")
DOTS = _glifo("⋯", "...")

def _visible_len(s: str) -> int:
    """Largura visível: ignora códigos ANSI e conta emoji como 2."""
    plain = re.sub(r"\x1b\[[0-9;]*m", "", s)
    width = 0
    for ch in plain:
        width += 2 if ord(ch) > 0x2600 else 1
    return width

def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"

def sanitize(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip(" .") or "jogo"

# ------------------------------------------------------------- segurança

# Espelhos de onde a ferramenta ACEITA baixar automaticamente.

TRUSTED_HOSTS = {"gofile.io", "store-eu-par-6.gofile.io"}

CDN_SUFFIXES = (".gofile.io", ".xh.ax", ".megadb.xyz")  # CDNs (GoFile, Buzzheavier, MegaDB)

EXEC_EXT = (".exe", ".msi", ".bat", ".cmd", ".scr", ".js", ".jse", ".vbs",
            ".vbe", ".ps1", ".hta", ".com", ".pif", ".lnk", ".jar")

ARCHIVE_EXT = (".rar", ".zip", ".7z", ".tar", ".gz", ".xz", ".bz2", ".iso", ".001")

# Hospedeiros conhecidos dos posts do lazyrip (fonte de METADADOS)

METADATA_HOSTS = ("bzzhr.to", "bzzhr.co", "buzzheavier.com", "itsfileditchfiles.st",
                  "fileditchfiles.me", "megadb.net")

MAGIC_SIGS = [
    (b"Rar!", "RAR"), (b"PK\x03\x04", "ZIP"), (b"7z\xbc\xaf\x27\x1c", "7-Zip"),
    (b"\x1f\x8b", "GZIP"), (b"BZh", "BZIP2"), (b"\xfd7zXZ", "XZ"),
    (b"CD001", "ISO9660"), (b"\x7fELF", "ELF"), (b"MZ", "PE/EXE"),
    (b"ustar", "TAR"),
]

def host_of(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower().lstrip("www.")

def ascii_url(url: str) -> str:
    """Percent-encoda o que o urllib não aceita (ex.: `™`, `é`, espaço no nome).

    Vários posts do lazyrip usam o nome do jogo no arquivo da capa —
    `DARK-SOULS™-II_thumbnail_final.jpg` faz o urllib estourar
    UnicodeEncodeError antes mesmo de abrir a conexão.
    """
    try:
        url.encode("ascii")
        return url
    except UnicodeEncodeError:
        pass
    partes = urllib.parse.urlsplit(url)
    host = partes.netloc
    try:
        host.encode("ascii")
    except UnicodeEncodeError:
        host = host.encode("idna").decode("ascii")
    return urllib.parse.urlunsplit((
        partes.scheme, host,
        urllib.parse.quote(partes.path, safe="/%:@!$&'()*+,;=~-._"),
        urllib.parse.quote(partes.query, safe="=&%+:;,@/?[]'()!$*~"),
        "",
    ))

def is_trusted(url: str) -> bool:
    h = host_of(url)
    return (h in TRUSTED_HOSTS or h in _HOSTS_EXTRA
            or any(h.endswith(s) for s in CDN_SUFFIXES))

def check_magic(head: bytes, name: str) -> str:
    """Retorna descrição do tipo real, ou vazio se parecer suspeito."""
    stripped = head.lstrip()
    if stripped[:5] in (b"<!DOC", b"<html") or stripped[:1] == b"<":
        return "HTML (página, não arquivo!)"
    for sig, desc in MAGIC_SIGS:
        if head.startswith(sig) or (sig == b"ustar" and sig in head[257:262]):
            return desc
    return ""

def _sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(blk)
    return h.hexdigest()

_ARIA2_VERIFICOU = [False]      # True quando o aria2 conferiu o --checksum

_HOSTS_EXTRA = set()            # hosts liberados após checagem (ex.: CDN assinado)

UNIDADES = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "TiB": 1024 ** 4}


# --------------------------------------------------------- log de diagnóstico

LOG_ATIVO = False
_LOG_CAMINHO = ""
_LOG_MAX = 2 * 1024 * 1024


def pasta_dados() -> str:
    """Pasta da ferramenta fora do repo (cache, capas, log)."""
    raiz = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
    d = os.path.join(raiz, "lazyrip")
    os.makedirs(d, exist_ok=True)
    return d


def ativar_log(caminho: str = "") -> str:
    """Liga o diário de diagnóstico e devolve o caminho ("" se não deu)."""
    global LOG_ATIVO, _LOG_CAMINHO
    _LOG_CAMINHO = caminho or os.path.join(pasta_dados(), "lazyrip.log")
    try:
        os.makedirs(os.path.dirname(_LOG_CAMINHO) or ".", exist_ok=True)
        if os.path.exists(_LOG_CAMINHO) and os.path.getsize(_LOG_CAMINHO) > _LOG_MAX:
            os.replace(_LOG_CAMINHO, _LOG_CAMINHO + ".old")
        with open(_LOG_CAMINHO, "a", encoding="utf-8") as fh:
            fh.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} | "
                     f"lazyrip | python {sys.version.split()[0]} | "
                     f"{sys.platform} ===\n")
        LOG_ATIVO = True
    except OSError:
        LOG_ATIVO = False
    return _LOG_CAMINHO if LOG_ATIVO else ""


def sem_token(url: str) -> str:
    """URL para o log: sem query, porque ali vão tokens e assinaturas."""
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        return "(url inválida)"
    if p.query:
        return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, "…", ""))
    return url


def log(msg: str) -> None:
    if not LOG_ATIVO:
        return
    try:
        with open(_LOG_CAMINHO, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')}  {msg}\n")
    except OSError:
        pass


def log_erro(contexto: str, exc: BaseException) -> None:
    log(f"ERRO {contexto}: {type(exc).__name__}: {exc}")
