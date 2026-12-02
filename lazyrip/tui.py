"""TUI do lazyrip, feita com Textual (`pip install textual`).

Uma tela só: busca em cima, lista no meio, capa e sinopse na prévia, progresso no
rodapé. Espelhos e detalhes são modais — nada de telas intermediárias.

A busca, a resolução de espelhos e o motor de download vivem no pacote `lazyrip`.
"""

import collections
import contextlib
import os
import re
import threading
import time
import webbrowser

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import (DataTable, DirectoryTree, Footer, Input, OptionList,
                             ProgressBar, RichLog, Static)
from rich.text import Text

import lazyrip as core

try:  # capa no terminal (Sixel no Windows Terminal, com fallback para meio-bloco)
    # IMPORTANTE: `widget.Image` (e não `AutoImage`) porque, quando o terminal
    # responde Sixel, a lib troca a classe por um widget dedicado que injeta o
    # sixel no render. `AutoImage` usa o renderable cru, que NÃO aparece no Textual.
    from textual_image.widget import Image as CapaImagem
    # escape hatch: LAZYRIP_CAPA=halfcell|sixel|tgp|off força o renderizador
    _forcado = os.environ.get("LAZYRIP_CAPA", "").strip().lower()
    if _forcado:
        from textual_image import widget as _w
        CapaImagem = {"halfcell": _w.HalfcellImage, "sixel": _w.SixelImage,
                      "tgp": _w.TGPImage, "off": None}.get(_forcado, CapaImagem)
except Exception:  # sem o pacote a TUI segue igual, só sem foto
    CapaImagem = None

NOMES = {"gofile": "GoFile", "bzzhr": "Buzzheavier", "fileditch": "FileDitch",
         "megadb": "MegaDB"}
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def metodo_capa() -> str:
    """Nome do renderizador escolhido, para mostrar na tela (diagnóstico)."""
    if CapaImagem is None:
        return "desativada"
    try:
        from textual_image.widget import SixelImage, HalfcellImage, TGPImage
        if CapaImagem is SixelImage:
            return "sixel"
        if CapaImagem is HalfcellImage:
            return "meio-bloco"
        if CapaImagem is TGPImage:
            return "tgp"
        from textual_image import widget as _w
        if CapaImagem is _w.AutoImage:
            from textual_image.renderable import Image as _R
            return {"sixel": "sixel", "halfcell": "meio-bloco", "tgp": "tgp",
                    "unicode": "unicode"}.get(_R.__module__.split(".")[-1], "auto")
    except Exception:
        pass
    return "auto"


class SaidaLog:
    """Substitui o StringIO do redirect_stdout: cada linha pronta vai para o log.

    Assim os avisos do núcleo (hash divergente, bloqueio, espelho resolvido) aparecem
    na tela na hora, em vez de ficarem guardados até o fim do download.
    """

    def __init__(self, ao_linha):
        self.ao_linha = ao_linha
        self.partes = []
        self._buffer = ""

    def write(self, texto: str) -> None:
        self.partes.append(texto)
        self._buffer += texto
        while True:
            cortes = [i for i in (self._buffer.find(chr(10)),
                                  self._buffer.find(chr(13))) if i >= 0]
            if not cortes:
                return
            corte = min(cortes)
            linha, self._buffer = self._buffer[:corte], self._buffer[corte + 1:]
            limpa = ANSI.sub("", linha).strip()
            if limpa:
                self.ao_linha(limpa)

    def flush(self) -> None:
        resto = ANSI.sub("", self._buffer).strip()
        self._buffer = ""
        if resto:
            self.ao_linha(resto)

    def getvalue(self) -> str:
        self.flush()
        return "".join(self.partes)


def _sem_capa(_erro) -> Static:
    """Substituto quando o terminal não consegue desenhar a imagem."""
    return Static("(sem foto)", classes="dica")


def _limpo(texto: str) -> str:
    """Última linha útil de um print do motor (que é silenciado na TUI)."""
    for linha in reversed(ANSI.sub("", texto).splitlines()):
        if linha.strip():
            return linha.strip()
    return ""


class EspelhosModal(ModalScreen):
    """Escolha do espelho — só aparece quando o jogo tem mais de um."""

    BINDINGS = [
        Binding("escape", "cancelar", "Voltar"),
        Binding("v", "velocidades", "Medir", show=False),
    ]

    def __init__(self, btns: list):
        super().__init__()
        self.btns = btns

    def compose(self) -> ComposeResult:
        yield Static("De qual espelho baixar?", classes="titulo")
        yield DataTable(id="espelhos", cursor_type="row", zebra_stripes=True)
        yield Static("Enter baixa · v mede a velocidade", classes="dica")
        yield Footer()

    def on_mount(self) -> None:
        tabela = self.query_one(DataTable)
        tabela.add_columns("Host", "Suporte", "Velocidade")
        self.preencher()
        tabela.focus()

    def preencher(self) -> None:
        app = self.app
        tabela = self.query_one("#espelhos", DataTable)
        atual = tabela.cursor_row if tabela.row_count else 0
        tabela.clear()
        # automáticos primeiro: o que a ferramenta resolve sozinha fica no topo
        ordem = sorted(range(len(self.btns)),
                       key=lambda i: (core.mirror_kind(self.btns[i][1]) == "manual", i))
        for i in ordem:
            href = self.btns[i][1]
            tipo = core.mirror_kind(href)
            suporte = f"automático · {NOMES[tipo]}" if tipo in NOMES else "só manual"
            medida = app.velocidades.get(i) or {}
            if medida.get("velocidade"):
                texto = f"{medida['velocidade']:.1f} MB/s"
            elif medida.get("erro"):
                texto = "falhou"
            elif app.medindo:
                texto = "medindo…"
            else:
                texto = ""
            # verde = a ferramenta resolve sozinha; laranja = só na mão
            cor = "green" if tipo in NOMES else "orange3"
            tabela.add_row(Text(core.host_of(href), style=cor),
                           Text(suporte, style=cor), Text(texto, style=cor),
                           key=str(i))
        if tabela.row_count:
            tabela.move_cursor(row=min(atual, tabela.row_count - 1))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.dismiss(int(event.row_key.value))

    def action_cancelar(self) -> None:
        self.dismiss(None)

    def action_velocidades(self) -> None:
        if not self.app.medindo:
            self.app.medir_espelhos(self.btns)


def discos_do_sistema() -> list:
    """Raízes para navegar: unidades C:, D: ... no Windows; / no Linux e macOS."""
    if os.name != "nt":
        return ["/"]
    try:
        import ctypes
        mascara = ctypes.windll.kernel32.GetLogicalDrives()
        return [f"{chr(65 + i)}:\\" for i in range(26) if mascara & (1 << i)]
    except Exception:
        return ["C:\\"]


class PastaModal(ModalScreen):
    """Escolher a pasta onde os jogos são salvos (setas + Enter)."""

    BINDINGS = [Binding("escape", "cancelar", "Voltar")]

    def __init__(self, atual: str):
        super().__init__()
        if os.path.isdir(atual):
            self.raiz = atual
        elif os.path.isdir(os.path.dirname(atual)):
            self.raiz = os.path.dirname(atual)  # pasta ainda não existe: começa na mãe
        else:
            self.raiz = os.path.expanduser("~")

    def compose(self) -> ComposeResult:
        yield Static(f"Onde salvar os jogos?  agora: {self.raiz}", classes="titulo")
        with Horizontal(id="pastas-linha"):
            yield OptionList(*discos_do_sistema(), id="discos")
            yield DirectoryTree(self.raiz, id="pastas")
        yield Static("setas navegam · Enter escolhe · Tab troca de disco · Esc cancela",
                     classes="dica")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DirectoryTree).focus()

    async def on_option_list_option_selected(self, event) -> None:
        """Trocar de disco: recria a árvore na raiz escolhida."""
        raiz = str(event.option.prompt)
        await self.query_one(DirectoryTree).remove()  # precisa sair antes: id único
        nova = DirectoryTree(raiz, id="pastas")
        await self.query_one("#pastas-linha", Horizontal).mount(nova)
        nova.focus()

    def on_directory_tree_directory_selected(self, event) -> None:
        self.dismiss(str(event.path))

    def action_cancelar(self) -> None:
        self.dismiss(None)


class DetalhesModal(ModalScreen):
    """Capa grande, sinopse e hashes publicados por cada espelho."""

    BINDINGS = [Binding("escape", "fechar", "Voltar"),
                Binding("o", "abrir", "Navegador")]

    def __init__(self, r: dict):
        super().__init__()
        self.r = r
        self.linhas = ["lendo metadados dos espelhos (navegador oculto)…"]

    def compose(self) -> ComposeResult:
        yield Static(self.r["name"] or self.r["title"], classes="titulo")
        if CapaImagem is not None:
            with Horizontal(id="detalhe"):
                yield Static("\n".join(self.linhas), id="meta")
                yield CapaImagem(id="capa", on_error=_sem_capa)
        else:
            yield Static("\n".join(self.linhas), id="meta")
        yield Static("", id="sinopse-detalhe", classes="dica")
        yield Footer()

    def on_mount(self) -> None:
        self.carregar()
        self.carregar_sinopse()
        if CapaImagem is not None:
            self.mostrar_capa()

    def action_fechar(self) -> None:
        self.dismiss(None)

    def action_abrir(self) -> None:
        webbrowser.open(self.r["url"])
        self.app.registrar(f"aberto no navegador: {self.r['url']}")

    @work(thread=True)
    def carregar_sinopse(self) -> None:
        texto = core.fetch_sinopse(self.r["name"])
        self.app.call_from_thread(self._por_texto, texto)

    def _por_texto(self, texto: str) -> None:
        try:
            self.query_one("#sinopse-detalhe", Static).update(texto or "")
        except Exception:
            pass

    @work(thread=True)
    def mostrar_capa(self) -> None:
        caminho = core.baixar_capa(self.r.get("image", ""))
        self.app.call_from_thread(self._por_capa, caminho)

    def _por_capa(self, caminho: str) -> None:
        try:
            self.query_one("#capa", CapaImagem).image = caminho or None
        except Exception:
            pass

    @work(thread=True)
    def carregar(self) -> None:
        self.app.call_from_thread(self.app.registrar, "lendo metadados dos espelhos…")
        saida = self.app.saida()
        try:
            with contextlib.redirect_stdout(saida):
                metas = core.get_mirror_metadata(self.r["url"])
        except Exception as e:
            self.app.call_from_thread(self.app.registrar, f"metadados falharam: {e}", "aviso")
            metas = []
        linhas = []
        if not metas:
            linhas.append("nenhum espelho publicou metadados.")
        for m in metas:
            linhas.append(f"{m['host']}  →  {m['file']}  ·  {m['size']}")
            if m["sha256"]:
                linhas.append(f"    SHA-256  {m['sha256']}")
            if m["md5"]:
                linhas.append(f"    MD5      {m['md5']}")
        linhas += ["", "Antes de executar qualquer arquivo, confira nome, tamanho e hash.",
                   "Guia: rentry.org/pgames (Firefox + uBlock + bypass-shortlinks)"]
        self.app.call_from_thread(self._mostrar, linhas)

    def _mostrar(self, linhas: list) -> None:
        self.linhas = linhas
        try:
            self.query_one("#meta", Static).update("\n".join(linhas))
        except Exception:
            pass


class MainScreen(Screen):
    """A única tela: busca, lista, prévia e progresso."""

    BINDINGS = [
        Binding("slash", "focar_busca", "Buscar"),
        Binding("enter", "baixar", "Baixar"),
        Binding("h", "detalhes", "Detalhes"),
        Binding("ctrl+o", "pasta", "Pasta", priority=True),
        Binding("q", "app.quit", "Sair"),
        Binding("escape", "cancelar", "Cancelar"),
        Binding("a", "parciais", "Parciais", show=False),
        Binding("p", "mais", "Mais", show=False),
    ]

    def compose(self) -> ComposeResult:
        yield Input(placeholder="buscar jogo…  (Enter)", id="busca")
        with Horizontal(id="corpo"):
            yield DataTable(id="lista", cursor_type="row", zebra_stripes=True)
            with Vertical(id="previa"):
                if CapaImagem is not None:
                    yield CapaImagem(id="capa", on_error=_sem_capa)
                yield Static("", id="sinopse", classes="dica")
        yield Static("", id="status")
        yield ProgressBar(id="barra", show_eta=False)
        yield RichLog(id="log", max_lines=400, markup=True, wrap=True)
        yield Footer()

    def action_pasta(self) -> None:
        self.app.push_screen(PastaModal(os.path.abspath(core.downloads_dir())),
                             self._pasta_escolhida)

    def _pasta_escolhida(self, caminho) -> None:
        if not caminho:
            return
        pasta = core.set_downloads_dir(caminho)
        self.app.registrar(f"pasta de download: {pasta}")

    def on_mount(self) -> None:
        self.query_one("#barra", ProgressBar).display = False
        tabela = self.query_one(DataTable)
        tabela.add_columns("Jogo", "Ano", "Tamanho")
        self.query_one("#busca", Input).focus()
        self.call_after_refresh(self.app.replay_log)
        self.call_after_refresh(self.app.registrar,
                                f"capa: {metodo_capa()} · terminal "
                                f"{self.app.size.width}x{self.app.size.height}")
        self.call_after_refresh(self.app.registrar,
                                "digite o nome do jogo e aperte Enter")

    def mostrar_log(self, nivel: str, linha: str) -> None:
        cores = {"ok": "green", "erro": "red", "aviso": "yellow", "info": "grey62"}
        try:
            self.query_one("#log", RichLog).write(
                f"[{cores.get(nivel, 'grey62')}]{linha}[/]")
        except Exception:
            pass

    # ------------------------------------------------------------- busca
    def on_input_submitted(self, event: Input.Submitted) -> None:
        texto = event.value.strip()
        if texto:
            self.app.buscar(texto, 1)
            self.query_one(DataTable).focus()

    def action_focar_busca(self) -> None:
        campo = self.query_one("#busca", Input)
        campo.focus()
        campo.action_select_all()

    def action_parciais(self) -> None:
        self.app.tudo = not self.app.tudo
        if self.app.busca:
            self.app.buscar(self.app.busca, 1)

    def action_mais(self) -> None:
        if self.app.busca:
            self.app.buscar(self.app.busca, self.app.pagina + 1)

    def preencher(self) -> None:
        app = self.app
        tabela = self.query_one(DataTable)
        tabela.clear()
        for i, r in enumerate(app.resultados):
            tabela.add_row(r["name"] or r["title"], r.get("year", ""),
                           r.get("size", ""), key=str(i))
        self.atualizar_status()
        if tabela.row_count:
            tabela.move_cursor(row=0)
            tabela.focus()
        else:
            self.query_one("#capa", CapaImagem).image = None if CapaImagem else None
            self.query_one("#sinopse", Static).update("")
        self.limpar_previa()

    def atualizar_status(self) -> None:
        app = self.app
        partes = []
        if app.busca:
            partes.append(f'"{app.busca}"')
            partes.append(f"{len(app.resultados)} resultado(s)")
            partes.append(f"pág {app.pagina}")
            if app.tudo:
                partes.append("com parciais")
        self.query_one("#status", Static).update("  ·  ".join(partes) if partes else "")

    # ------------------------------------------------------------ prévia
    def _indice(self) -> int:
        tabela = self.query_one(DataTable)
        return tabela.cursor_row if tabela.row_count else -1

    def limpar_previa(self) -> None:
        if CapaImagem is not None:
            try:
                self.query_one("#capa", CapaImagem).image = None
            except Exception:
                pass
        self.query_one("#sinopse", Static).update("")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        # a DataTable consome o Enter e emite RowSelected; o binding é o fallback
        self.app.baixar(event.cursor_row)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        i = event.cursor_row
        dados = self.app.resultados
        if not (0 <= i < len(dados)):
            self.limpar_previa()
            return
        self.limpar_previa()
        self.carregar_capa(i, dados[i].get("image", ""))
        self.carregar_sinopse(i, dados[i].get("name", ""))

    @work(thread=True, exclusive=True, group="capa")
    def carregar_capa(self, i: int, url: str) -> None:
        caminho = core.baixar_capa(url)
        self.app.call_from_thread(self._por_capa, i, caminho)

    def _por_capa(self, i: int, caminho: str) -> None:
        if i != self._indice() or CapaImagem is None:
            return
        try:
            self.query_one("#capa", CapaImagem).image = caminho or None
        except Exception:
            pass

    @work(thread=True, exclusive=True, group="sinopse")
    def carregar_sinopse(self, i: int, nome: str) -> None:
        texto = core.fetch_sinopse(nome)
        self.app.call_from_thread(self._por_sinopse, i, texto)

    def _por_sinopse(self, i: int, texto: str) -> None:
        if i != self._indice():
            return
        try:
            self.query_one("#sinopse", Static).update(texto or "—")
        except Exception:
            pass

    # ---------------------------------------------------------- ações
    def action_detalhes(self) -> None:
        i = self._indice()
        if i >= 0:
            self.app.push_screen(DetalhesModal(self.app.resultados[i]))

    def action_baixar(self) -> None:
        i = self._indice()
        if i >= 0:
            self.app.baixar(i)

    def action_cancelar(self) -> None:
        if self.app.baixando:
            self.app.cancelar_download()
        else:
            self.action_focar_busca()

    # -------------------------------------------------------- progresso
    def mostrar_progresso(self, got: int, total: int, speed: float) -> None:
        if not self.query_one("#barra", ProgressBar).display:
            self.query_one("#barra", ProgressBar).display = True
        if total:
            self.query_one("#barra", ProgressBar).update(total=total, progress=got)
            self.query_one("#status", Static).update(
                f"{core.human_size(got)} / {core.human_size(total)}  ·  "
                f"{core.human_size(speed)}/s  ·  Esc cancela")
        else:
            self.query_one("#status", Static).update(f"{core.human_size(got)}  ·  Esc cancela")

    def encerrar_progresso(self, ok: bool, manual: bool, cancelado: bool,
                           saida: str) -> None:
        self.query_one("#barra", ProgressBar).display = False
        self.atualizar_status()
        if manual:
            self.app.registrar("espelho manual: a página do jogo foi aberta no navegador "
                         "(h mostra os hashes)", "aviso")
        elif cancelado:
            self.app.registrar("download cancelado", "aviso")
        elif ok:
            self.app.registrar("download concluído", "ok")
        else:
            motivo = _limpo(saida) or "veja o log acima"
            self.app.registrar(f"download não concluído — {motivo}", "erro")


class LazyRipApp(App):
    TITLE = "LazyRIP"
    CSS = """
    Screen { padding: 0 1; }
    .titulo { text-style: bold; color: $accent; }
    .dica { color: $text-muted; }
    #busca { dock: top; }
    #corpo { height: 1fr; }
    #lista { width: 1fr; }
    #previa { width: 30; padding: 0 0 0 1; }
    #capa { width: 28; height: 17; }
    #sinopse { height: 1fr; color: $text-muted; }
    #status { height: 1; color: $text-muted; }
    #log { height: 7; border-top: solid $panel; padding: 0 1; margin-top: 1; }
    EspelhosModal, DetalhesModal, PastaModal { align: center middle; background: $background 60%; }
    PastaModal > Static, PastaModal > Footer, PastaModal > Horizontal { width: 64; }
    PastaModal > Horizontal { height: 18; }
    #discos { width: 12; height: 100%; }
    #pastas { width: 1fr; height: 100%; }
    EspelhosModal > Static, EspelhosModal > DataTable, EspelhosModal > Footer,
    EspelhosModal > .dica { width: 64; }
    DetalhesModal > Static, DetalhesModal > Horizontal, DetalhesModal > Footer { width: 90%; }
    #detalhe { height: auto; }
    #meta { width: 1fr; }
    DetalhesModal #capa { width: 26; height: 16; margin-left: 1; }
    #sinopse-detalhe { height: auto; color: $text-muted; }
    DataTable { height: 1fr; }
    """

    def __init__(self, threads: int = 16):
        super().__init__()
        self.threads = threads
        self.busca = ""
        self.pagina = 1
        self.tudo = False
        self.resultados = []
        self.velocidades = {}
        self.resolvidos = {}
        self.medindo = False
        self.baixando = False
        self.cancelar = threading.Event()
        self._log = collections.deque(maxlen=400)

    def on_mount(self) -> None:
        self.push_screen(MainScreen())

    def registrar(self, msg: str, nivel: str = "info") -> None:
        """Toda mensagem vai para o painel de log da tela e para o diário em disco."""
        linha = f"{time.strftime('%H:%M:%S')}  {msg}"
        self._log.append((nivel, linha))
        core.log(msg)
        tela = self._tela()
        if tela is not None and tela.is_mounted:
            tela.mostrar_log(nivel, linha)

    def replay_log(self) -> None:
        tela = self._tela()
        if tela is None:
            return
        for nivel, linha in self._log:
            tela.mostrar_log(nivel, linha)

    def saida(self, nivel: str = "info") -> "SaidaLog":
        """Escritor que manda cada linha do núcleo para o log enquanto acontece."""
        return SaidaLog(lambda linha: self.registrar(linha, nivel))

    def _tela(self):
        for tela in self.screen_stack:
            if isinstance(tela, MainScreen):
                return tela
        return None

    # ------------------------------------------------------------- busca
    @work(thread=True, exclusive=True, group="busca")
    def buscar(self, query: str, pagina: int = 1) -> None:
        self.call_from_thread(self.registrar, f'busca: "{query}" (página {pagina})')
        saida = self.saida()
        try:
            with contextlib.redirect_stdout(saida):
                todos = core.parse_results(core.fetch_search(query, pagina))
        except Exception as e:
            self.call_from_thread(self.registrar, f"falha na busca: {e}", "erro")
            return
        exatos = [r for r in todos if core.is_exact(r["title"], query)]
        parciais = [r for r in todos if not core.is_exact(r["title"], query)
                    and core.is_partial(r["title"], query)]
        self.busca, self.pagina = query, pagina
        self.resultados = (exatos + parciais) if self.tudo else exatos
        self.call_from_thread(self.registrar,
                              f"{len(self.resultados)} resultado(s) exato(s)"
                              + (f", {len(parciais)} parcial(is)" if parciais else ""))
        self.call_from_thread(self._mostrar_resultados, len(parciais))

    def _mostrar_resultados(self, parciais: int) -> None:
        tela = self._tela()
        if tela is None:
            return
        if not self.resultados:
            aviso = f'nada encontrado para "{self.busca}"'
            if parciais and not self.tudo:
                aviso += f" — {parciais} parcial(is), aperte a"
            self.registrar(aviso, "aviso")
        if tela.is_mounted:
            tela.preencher()

    # --------------------------------------------------------- download
    @work(thread=True, exclusive=True, group="baixar")
    def baixar(self, indice: int) -> None:
        """Descobre os espelhos e baixa (modal só quando há escolha de verdade)."""
        r = self.resultados[indice]
        nome = r["name"] or r["title"]
        self.call_from_thread(self.registrar, f"procurando espelhos de {nome}…")
        saida = self.saida()
        try:
            with contextlib.redirect_stdout(saida):
                btns = core.get_download_buttons(r["url"])
        except Exception as e:
            self.call_from_thread(self.registrar, f"falha ao ler a página: {e}", "erro")
            return
        if not btns:
            self.call_from_thread(self.registrar, "nenhum espelho encontrado", "aviso")
            return
        self.call_from_thread(
            self.registrar,
            "espelhos: " + ", ".join(f"{NOMES.get(core.mirror_kind(h), 'manual')}"
                                     for _, h in btns))
        if len(btns) == 1:
            self.call_from_thread(self._baixar_espelho, r, btns[0][1])
            return
        self.call_from_thread(self._escolher_espelho, r, btns)

    def _escolher_espelho(self, r: dict, btns: list) -> None:
        self.velocidades = {}
        self.medindo = False
        self.registrar(f"{len(btns)} espelhos — escolha um na lista (Enter)")

        def escolhido(indice) -> None:
            if indice is not None:
                self._baixar_espelho(r, btns[indice][1])

        self.push_screen(EspelhosModal(btns), escolhido)

    @work(thread=True, exclusive=True, group="velocidade")
    def medir_espelhos(self, btns: list) -> None:
        self.medindo = True
        r = self.resultados[self._tela()._indice()] if self._tela() else None
        if r is None:
            self.medindo = False
            return

        self.call_from_thread(self.registrar, "medindo a velocidade de cada espelho…")

        def progresso(i, _kind, res):
            def aplicar():
                self.velocidades[i] = res or {"velocidade": None}
                if res and res.get("info"):
                    self.resolvidos[btns[i][1]] = res["info"]
                tela = self.screen
                if isinstance(tela, EspelhosModal):
                    tela.preencher()
            self.call_from_thread(aplicar)

        saida = self.saida()
        try:
            with contextlib.redirect_stdout(saida):
                resultados = core.testar_espelhos(r["url"], btns, self.threads, progresso)
        except Exception as e:
            self.medindo = False
            self.call_from_thread(self.registrar, f"falha ao medir: {e}", "erro")
            return
        self.medindo = False
        self.velocidades = resultados or {}
        melhor = core.melhor_espelho(self.velocidades)
        if melhor is not None:
            self.call_from_thread(
                self.registrar, f"mais rápido: {core.host_of(btns[melhor][1])} "
                          f"({self.velocidades[melhor]['velocidade']:.1f} MB/s)", "ok")
        self.call_from_thread(self._repintar_espelhos)

    def _repintar_espelhos(self) -> None:
        if isinstance(self.screen, EspelhosModal):
            self.screen.preencher()

    def _baixar_espelho(self, r: dict, href: str) -> None:
        self.registrar(f"espelho escolhido: {core.host_of(href)}")
        self.espelho_atual = href
        self.jogo_atual = r
        self.cancelar = threading.Event()
        self.baixando = True
        self._baixar_em_thread()

    def cancelar_download(self) -> None:
        if self.baixando and not self.cancelar.is_set():
            self.cancelar.set()
            self.registrar("cancelando…", "aviso")
            self._tela().query_one("#status", Static).update("cancelando…")

    @work(thread=True, exclusive=True, group="baixar-arquivo")
    def _baixar_em_thread(self) -> None:
        r, href = self.jogo_atual, self.espelho_atual
        tela = self._tela()
        saida = self.saida()
        self.call_from_thread(self.registrar,
                              f"baixando {r['name'] or r['title']} de "
                              f"{core.host_of(href)}")
        manual = False
        ok = False

        def progresso(got, total, speed):
            if self.cancelar.is_set():
                raise KeyboardInterrupt
            self.call_from_thread(tela.mostrar_progresso, got, total, speed)

        def status(msg):
            self.call_from_thread(self.registrar, msg)

        try:
            with contextlib.redirect_stdout(saida):
                manual, ok = self._baixar(r, href, progresso, status)
        except KeyboardInterrupt:
            pass
        except Exception as e:
            status(f"erro: {e}")
        finally:
            self.baixando = False
            self.call_from_thread(tela.encerrar_progresso, ok, manual,
                                  self.cancelar.is_set(), saida.getvalue())

    def _baixar(self, r: dict, href: str, progresso, status) -> tuple:
        tipo = core.mirror_kind(href)
        if tipo == "manual":
            # abre a página do jogo: o encurtador exige Referer do lazyrip, e o
            # link direto colado na barra cai em "Referrer not allowed".
            status("abrindo a página do jogo no navegador (download manual)")
            webbrowser.open(r["url"])
            return True, False
        destino = os.path.join(core.downloads_dir(), core.sanitize(r["name"] or r["title"]))
        status(f"salvando em {destino}")
        if tipo in ("bzzhr", "fileditch", "megadb"):
            seg = 30 if tipo == "megadb" else 15
            status(f"resolvendo o {NOMES[tipo]} (navegador oculto, ~{seg}s)")
            info = self.resolvidos.get(href) or core.resolver_espelho(tipo, r["url"], href)
            if self.cancelar.is_set():
                return False, False
            nome = info["name"] or (core.sanitize(r["name"]) + ".rar")
            ok = False
            for tentativa in (1, 2):
                if tentativa == 2:
                    # token do CDN pode ter expirado: espera e pede outro
                    status("falhou — esperando 8s e pedindo outro token…")
                    time.sleep(8)
                    info = core.resolver_espelho(tipo, r["url"], href)
                status("baixando")
                ok = core.download_direct(info["cdn_url"], nome, destino, size=info["size"],
                                          expected_sha256=("" if tipo == "megadb"
                                                            else info["sha256"]),
                                          threads=self.threads, progress=progresso,
                                          quiet=True, status=status,
                                          checagem_leve=(tipo == "megadb"),
                                          cancelar=self.cancelar.is_set)
                if ok or tipo != "megadb":
                    break
            if ok and tipo == "megadb":
                status("conferindo os CRCs internos do arquivo")
                core.testar_integridade(os.path.join(destino, core.sanitize(nome)))
            return False, ok
        status("resolvendo o GoFile (navegador oculto, ~15s)")
        info = self.resolvidos.get(href) or core.resolver_espelho("gofile", r["url"], href)
        if self.cancelar.is_set():
            return False, False
        arquivos = info["arquivos"]
        if not arquivos:
            status("GoFile não retornou arquivos")
            return False, False
        ok = True
        for i, f in enumerate(arquivos, 1):
            status(f"arquivo {i}/{len(arquivos)}: {f['name']}")
            if self.cancelar.is_set():
                return False, ok
            ok = core.download_file(f, destino, self.threads, progresso, True,
                                    cancelar=self.cancelar.is_set) and ok
        return False, ok


def run(threads: int = 16) -> int:
    LazyRipApp(threads).run()
    return 0
