"""Autochecagem da TUI (roda sem terminal): python test_tui.py"""

import asyncio
import base64
import os
import tempfile

import lazyrip as core
from lazyrip import tui

# PNG 1x1 válido: o widget de capa só aceita arquivo que dê para abrir
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/"
    "q842iQAAAABJRU5ErkJggg==")
_CAPA = os.path.join(tempfile.gettempdir(), "lazyrip_capa_teste.png")
with open(_CAPA, "wb") as _fh:
    _fh.write(_PNG)

JOGOS = [
    {"name": "Jogo A", "title": "Jogo A (v1)", "url": "https://exemplo/a",
     "year": "2024", "size": "1 GB", "image": "https://exemplo/a.jpg"},
    {"name": "Jogo B", "title": "Jogo B", "url": "https://exemplo/b",
     "year": "2025", "size": "2 GB", "image": ""},
]


def checagens_core() -> None:
    """Partes do núcleo que a TUI assume (sem rede)."""
    assert core.mirror_kind("//megadb.net/abc123") == "megadb"
    assert core.is_trusted("https://fs9.megadb.xyz/abc/f.rar?download_token=1")
    assert core.mirror_kind("//bzzhr.to/xyz") == "bzzhr"
    assert core.choose_mirror([("1", "//megadb.net/abc")], "auto") == 0
    html = ('<div style="background-image: url(https://steamrip.com/a-portrait.jpg)"'
            ' class="slide"></div><h2 class="thumb-title"><a href="jogo/">Jogo</a></h2>'
            '<span class="game-meta-line">2024 | 1 GB</span>')
    achado = core.parse_results(html)
    assert achado and achado[0]["image"].endswith("a-portrait.jpg"), achado
    assert core.baixar_capa("") == ""


def preparar_stubs() -> dict:
    """Substitui rede/aria2 por funções falsas e devolve o registro de chamadas."""
    registro = {"baixou": [], "progresso": 0}

    core.baixar_capa = lambda url: _CAPA if url else ""
    core.fetch_search = lambda query, pagina: "html falso"
    core.parse_results = lambda html: list(JOGOS)
    core.fetch_sinopse = lambda nome, limite=600: f"sinopse de {nome}"
    core.get_download_buttons = lambda url: [("1", "https://gofile.io/d/x"),
                                             ("2", "//megadb.net/y")]
    core.resolver_espelho = lambda kind, post, href: (
        {"arquivos": [{"link": "https://store-eu-par-6.gofile.io/f",
                       "name": "f.rar", "size": 1000, "token": "t"}]}
        if kind == "gofile" else
        {"cdn_url": "https://fs9.megadb.xyz/f.rar", "name": "f.rar",
         "size": 1000, "sha256": ""})
    core.testar_integridade = lambda caminho: None

    def baixar_falso(url, name, destino, size=0, expected_sha256="", threads=2,
                     progress=None, quiet=False, status=None, **kw):
        progress(500, 1000, 1_000_000)
        progress(1000, 1000, 1_000_000)
        registro["baixou"].append((name, url))
        return True

    core.download_direct = baixar_falso
    def download_file_falso(f, destino, threads=2, progress=None, quiet=False,
                           cancelar=None):
        return baixar_falso(f["link"], f["name"], destino, progress=progress)

    core.download_file = download_file_falso
    return registro


def texto(widget) -> str:
    return getattr(widget, "msg", "") or str(getattr(widget, "content", ""))


async def main() -> None:
    checagens_core()
    registro = preparar_stubs()
    app = tui.LazyRipApp(threads=2)
    app.busca, app.resultados = "jogo", list(JOGOS)

    async with app.run_test(size=(110, 32)) as pilot:
        tela = app.screen
        assert isinstance(tela, tui.MainScreen), tela
        assert isinstance(app.focused, tui.Input), app.focused
        tela.preencher()
        await pilot.pause()

        tabela = tela.query_one(tui.DataTable)
        assert tabela.row_count == 2, tabela.row_count
        assert '"jogo"' in texto(tela.query_one("#status"))
        assert isinstance(app.focused, tui.DataTable)

        # a prévia segue o cursor: capa e sinopse do primeiro jogo
        await pilot.pause(0.4)
        if tui.CapaImagem:  # textual-image 0.13+ exige Python 3.12
            assert tela.query_one("#capa").image == _CAPA
        assert "Jogo A" in texto(tela.query_one("#sinopse"))
        await pilot.press("down")
        await pilot.pause(0.4)
        # segundo jogo não tem capa: painel limpa em vez de ficar preso
        if tui.CapaImagem:
            assert tela.query_one("#capa").image is None
        assert "Jogo B" in texto(tela.query_one("#sinopse"))

        # atalhos escondidos continuam funcionando
        antes = app.tudo
        await pilot.press("a")
        await pilot.pause()
        assert app.tudo != antes

        # '/', volta para a busca
        await pilot.press("slash")
        await pilot.pause()
        assert isinstance(app.focused, tui.Input)

        # detalhes: abre modal e fecha com Esc
        await pilot.press("tab")
        await pilot.press("h")
        await pilot.pause()
        assert isinstance(app.screen, tui.DetalhesModal), app.screen
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, tui.MainScreen)

        # dois espelhos: Enter abre o modal de escolha
        await pilot.press("enter")
        for _ in range(80):
            await pilot.pause(0.05)
            if isinstance(app.screen, tui.EspelhosModal):
                break
        assert isinstance(app.screen, tui.EspelhosModal), app.screen
        assert app.screen.query_one(tui.DataTable).row_count == 2

        await pilot.press("enter")          # escolhe o primeiro espelho
        for _ in range(120):
            await pilot.pause(0.05)
            if not app.baixando and registro["baixou"]:
                break
        assert registro["baixou"], "download não foi disparado"
        assert registro["baixou"][0][1].startswith("https://store-eu-par-6.gofile.io")

        # o log da tela conta o que aconteceu, sem notificação que some
        linhas = [l.text for l in tela.query_one("#log", tui.RichLog).lines]
        texto_log = chr(10).join(linhas)
        assert "espelhos: GoFile, MegaDB" in texto_log, texto_log
        assert "espelho escolhido: gofile.io" in texto_log, texto_log
        assert "download concluído" in texto_log, texto_log

        # progresso sumiu e o status voltou ao normal
        assert tela.query_one("#barra").display is False
        assert "resultado(s)" in texto(tela.query_one("#status"))


if __name__ == "__main__":
    asyncio.run(main())
    print("TUI ok: busca → lista → prévia → detalhes → espelhos → download")
