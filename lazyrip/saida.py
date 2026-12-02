"""Saída no terminal: cabeçalho, lista de resultados e destaques."""

from .base import NO
from .base import C, _visible_len

# ------------------------------------------------------------------- saída

def print_header(query: str, page: int) -> None:
    plain = f' 🎮 LazyRIP · "{query}" · página {page} '
    w = _visible_len(plain)
    colored = (f" {C.BOLD}🎮 LazyRIP{C.RESET} {C.GRAY}·{C.RESET} "
               f"\"{C.BOLD}{query}{C.RESET}\" {C.GRAY}·{C.RESET} página {page} ")
    print(f"{C.BLUE}┌{'─' * w}┐{C.RESET}")
    print(f"{C.BLUE}│{C.RESET}{colored}{C.BLUE}│{C.RESET}")
    print(f"{C.BLUE}└{'─' * w}┘{C.RESET}")

def badge(text: str, color: str) -> str:
    if not text:
        return ""
    return f"{color}{C.BOLD}{text}{C.RESET}"

def print_results(results: list, query: str, page: int, note: str = "") -> None:
    if not results:
        print(f"\n  {C.RED}{NO}{C.RESET} Nenhum resultado encontrado."
              + (f" {C.DIM}{note}{C.RESET}" if note else "") + "\n")
        return

    print_header(query, page)
    if note:
        print(f"  {C.GRAY}{note}{C.RESET}\n")

    for i, r in enumerate(results, 1):
        num = f"{C.BOLD}{C.CYAN}{i:>3}{C.RESET}"
        name = f"{C.BOLD}{r['name']}{C.RESET}" if r["name"] else r["title"]
        tags = []
        if r["year"]:
            tags.append(badge(r["year"], C.YELLOW))
        if r["size"]:
            tags.append(badge(r["size"], C.GREEN))
        if r["version"]:
            tags.append(badge(r["version"], C.MAGENTA))
        tagline = f"  {C.GRAY}{'  '.join(t for t in tags if t)}{C.RESET}" if tags else ""
        print(f" {num} │ {name}")
        if tagline.strip():
            print(f"     │{tagline}")
        print(f"     {C.DIM}{C.BLUE}-> {r['url']}{C.RESET}")
    print()
