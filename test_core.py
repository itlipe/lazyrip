"""Testes offline do núcleo: nenhum deles usa rede, navegador ou disco de download.

Rode com:  python test_core.py        (ou: python -m unittest -v test_core)
"""

import glob
import json
import os
import tempfile
import threading
import time
import unittest

import lazyrip as core


RAIZ = os.path.dirname(os.path.abspath(__file__))


def fixture(nome: str) -> str:
    with open(os.path.join(RAIZ, "tests", "fixtures", nome), encoding="utf-8") as fh:
        return fh.read()


class TestBusca(unittest.TestCase):
    def test_parse_results_do_html_real(self):
        res = core.parse_results(fixture("busca-balatro.html"))
        self.assertEqual(len(res), 2)
        primeiro = res[0]
        self.assertEqual(primeiro["name"], "Balatro (v1.0.1o)")
        self.assertEqual(primeiro["year"], "2024")
        self.assertEqual(primeiro["size"], "102 MB")
        self.assertTrue(primeiro["url"].startswith("https://steamrip.com/"))
        self.assertIn("balatro-portrait-steamrip.jpg", primeiro["image"])  # nome do site
        self.assertIn("CloverPit", res[1]["name"])

    def test_clean_title(self):
        self.assertEqual(core.clean_title("Balatro Free Download"), "Balatro")
        self.assertEqual(core.clean_title("Hades Free Download (v1.0)"), "Hades (v1.0)")

    def test_correspondencia(self):
        # pontuação não atrapalha: "silksong" casa com "Hollow Knight: Silksong"
        self.assertTrue(core.is_exact("Hollow Knight: Silksong", "hollow knight silksong"))
        self.assertTrue(core.is_partial("Hollow Knight: Silksong", "silksong"))
        self.assertFalse(core.is_exact("Hollow Knight", "hollow knight silksong"))

    def test_nome_para_busca_na_steam(self):
        self.assertEqual(core._nome_busca("Balatro (v1.0.1o)"), "Balatro")
        self.assertEqual(core._nome_busca("Hades (Build 10929685)"), "Hades")
        self.assertEqual(core._nome_busca("DARK SOULS II SOTFS (v1.02)"),
                         "DARK SOULS II SOTFS")

    def test_limpeza_de_html_da_steam(self):
        limpo = core._limpar_texto_steam("<p>Olá&nbsp;<b>mundo</b><br>linha 2</p>")
        self.assertEqual(limpo, "Olá mundo linha 2")


class TestSeguranca(unittest.TestCase):
    def test_hosts_confiaveis(self):
        self.assertTrue(core.is_trusted("https://store-eu-par-6.gofile.io/x"))
        self.assertTrue(core.is_trusted("https://cdn.xh.ax/f.rar"))
        self.assertTrue(core.is_trusted("https://fs9.megadb.xyz/a/b.rar?download_token=1"))
        self.assertFalse(core.is_trusted("https://exemplo-malicioso.com/f.rar"))
        self.assertFalse(core.is_trusted("https://megadb.xyz.exemplo.com/f.rar"))

    def test_magic_bytes(self):
        self.assertEqual(core.check_magic(b"Rar!\x1a\x07\x01\x00", "a.rar"), "RAR")
        self.assertEqual(core.check_magic(b"PK\x03\x04", "a.zip"), "ZIP")
        self.assertEqual(core.check_magic(b"<!DOCTYPE html>", "a.rar"),
                         "HTML (página, não arquivo!)")
        self.assertEqual(core.check_magic(b"MZ\x90\x00", "a.exe"), "PE/EXE")
        self.assertEqual(core.check_magic(b"\x00\x01\x02", "a.rar"), "")

    def test_ascii_url_com_marca_registrada(self):
        self.assertEqual(core.ascii_url("https://x/DARK-SOULS™-II.jpg"),
                         "https://x/DARK-SOULS%E2%84%A2-II.jpg")
        self.assertEqual(core.ascii_url("https://x/ok.jpg"), "https://x/ok.jpg")

    def test_extensoes_bloqueadas(self):
        self.assertIn(".exe", core.EXEC_EXT)
        self.assertIn(".ps1", core.EXEC_EXT)
        self.assertNotIn(".rar", core.EXEC_EXT)


class TestEspelhos(unittest.TestCase):
    def test_classificacao(self):
        self.assertEqual(core.mirror_kind("//megadb.net/abc"), "megadb")
        self.assertEqual(core.mirror_kind("https://bzzhr.to/abc"), "bzzhr")
        self.assertEqual(core.mirror_kind("https://buzzheavier.com/abc"), "bzzhr")
        self.assertEqual(core.mirror_kind("https://fileditchfiles.me/abc"), "fileditch")
        self.assertEqual(core.mirror_kind("https://gofile.io/d/abc"), "gofile")
        self.assertEqual(core.mirror_kind("https://encurtador.exemplo/abc"), "manual")

    def test_escolha_automatica(self):
        botoes = [("1", "//megadb.net/a"), ("2", "https://bzzhr.to/b"),
                  ("3", "https://gofile.io/d/c")]
        self.assertEqual(core.choose_mirror(botoes, "auto"), 2)   # GoFile primeiro
        self.assertEqual(core.choose_mirror(botoes, "megadb"), 0)
        self.assertEqual(core.choose_mirror(botoes, "bzzhr"), 1)
        self.assertEqual(core.choose_mirror(botoes, "2"), 1)      # por número
        # jogo só com MegaDB não vira "manual"
        self.assertEqual(core.choose_mirror([("1", "//megadb.net/a")], "auto"), 0)
        # espelho pedido que não existe
        self.assertEqual(core.choose_mirror([("1", "//megadb.net/a")], "gofile"), -1)

    def test_espelhos_medidos_em_paralelo_com_teto(self):
        """Cada espelho roda na própria thread, sem passar do teto de Chromium."""
        original = core.espelhos._medir_espelho
        ativos, pico = set(), [0]
        trava = threading.Lock()

        def falso(post_url, href, kind, threads):
            with trava:
                ativos.add(href)
                pico[0] = max(pico[0], len(ativos))
            time.sleep(0.4)
            with trava:
                ativos.discard(href)
            return {"info": {"cdn_url": href}, "kind": kind, "latencia": 1,
                    "velocidade": 3.0}

        botoes = [("1", "//megadb.net/a"), ("2", "https://bzzhr.to/b"),
                  ("3", "https://fileditchfiles.me/c"),
                  ("4", "https://encurtador.exemplo/d")]
        core.espelhos._medir_espelho = falso
        try:
            res = core.testar_espelhos("https://steamrip.com/jogo", botoes, 6, paralelo=2)
        finally:
            core.espelhos._medir_espelho = original
        self.assertEqual(sorted(res), [0, 1, 2])   # o encurtador (manual) fica de fora
        self.assertEqual(pico[0], 2)               # dois juntos, nunca três
        self.assertEqual(res[0]["velocidade"], 3.0)


class TestCache(unittest.TestCase):
    def test_sinopse_sobrevive_ao_reinicio(self):
        """Sinopse em disco: o segundo processo não volta à loja da Steam."""
        originais = (core.base.CACHE_FILE, core.busca._melhor_appid,
                     core.busca._steam_json)
        chamadas = []
        with tempfile.TemporaryDirectory() as tmp:
            core.base.CACHE_FILE = os.path.join(tmp, "cache.json")
            core.busca._melhor_appid = lambda nome: 271590
            core.busca._steam_json = lambda url: (
                chamadas.append(url) or
                {"271590": {"data": {"short_description": "Um jogo de cartas. " * 4}}})
            try:
                core.busca._SINOPSE_CACHE.clear()
                primeira = core.fetch_sinopse("Balatro")
                with open(core.base.CACHE_FILE, encoding="utf-8") as fh:
                    gravado = json.load(fh)["sinopse:" + core._norm("Balatro")]
                core.busca._SINOPSE_CACHE.clear()   # simula outro processo
                segunda = core.fetch_sinopse("Balatro")
            finally:
                (core.base.CACHE_FILE, core.busca._melhor_appid,
                 core.busca._steam_json) = originais
                core.busca._SINOPSE_CACHE.clear()
        self.assertTrue(primeira)
        self.assertEqual(primeira, segunda)
        self.assertEqual(len(chamadas), 1)          # a segunda veio do cache
        self.assertEqual(gravado.get("x"), core.busca.SINOPSE_TTL)

    def test_aria2_e_procurado_uma_vez_so(self):
        original = core.download.shutil.which
        core.download._ARIA2_PATH = ""
        achados = []
        core.download.shutil.which = lambda nome: (
            achados.append(nome) or r"C:\fake\aria2c.exe")
        try:
            primeiro = core.download.find_aria2()
            segundo = core.download.find_aria2()
        finally:
            core.download.shutil.which = original
            core.download._ARIA2_PATH = ""
        self.assertEqual(primeiro, segundo)
        self.assertEqual(achados, ["aria2c"])   # o PATH é consultado só na 1a chamada


class TestDownloadSemRede(unittest.TestCase):
    def test_progresso_do_aria2(self):
        latencia, total, vel = core.parse_aria2_progress(
            "[#7332bb 1.4MiB/102MiB(1%) CN:8 DL:479KiB ETA:3m36s]")
        self.assertEqual(total, 102 * 1024 ** 2)
        self.assertGreater(vel, 0)

    def test_sem_aria2_nao_existe_motor_alternativo(self):
        original = core.download.find_aria2
        core.download.find_aria2 = lambda: ""
        try:
            self.assertEqual(core._aria2_download("https://x/y", "y.part", {}, 4,
                                                  quiet=True), 2)
            self.assertFalse(core._fetch_to_file("https://x/y", "y.part", 0, {}, 4,
                                                 quiet=True))
        finally:
            core.download.find_aria2 = original


class TestEstatico(unittest.TestCase):
    """Guarda contra erro que só aparece em execução (foi assim que o `sys` e o
    `_fileditch_attempt` sumiram na divisão em módulos e quebraram downloads)."""

    def test_sem_nomes_indefinidos(self):
        try:
            from pyflakes.api import checkPath
            from pyflakes.reporter import Reporter
        except ImportError:
            self.skipTest("pyflakes não instalado (pip install pyflakes)")
        import contextlib
        import io as _io
        saida = _io.StringIO()
        problemas = []
        raiz = os.path.dirname(os.path.abspath(__file__))
        alvos = [os.path.join(raiz, "test_core.py"),
                 os.path.join(raiz, "test_tui.py")]
        alvos += [os.path.join(raiz, "lazyrip", f)
                  for f in sorted(os.listdir(os.path.join(raiz, "lazyrip")))
                  if f.endswith(".py")]
        for arquivo in alvos:
            with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(saida):
                checkPath(arquivo, Reporter(saida, saida))
        for linha in saida.getvalue().splitlines():
            # `import *` do __init__ é intencional (reexporta a API antiga)
            if "unable to detect undefined names" in linha:
                continue
            if "undefined name" in linha or "local binary variable" in linha:
                problemas.append(linha)
        self.assertEqual(problemas, [], chr(10).join(problemas))


class TestConsole(unittest.TestCase):
    """O console do Windows (cp850) não tem ✓ ✗ ⋯ ⚠ • → ⤷: aparecem como "?"."""

    def test_mensagens_cabem_no_cp850(self):
        raiz = os.path.dirname(os.path.abspath(__file__))
        problemas = []
        for arquivo in sorted(glob.glob(os.path.join(raiz, "lazyrip", "*.py"))):
            with open(arquivo, encoding="utf-8") as fh:
                for n, linha in enumerate(fh, 1):
                    s = linha.strip()
                    visivel = (s.startswith("print(") or s.startswith('f"')
                               or "print(" in linha or "help=" in linha)
                    if not visivel or s.startswith("#"):
                        continue
                    for ch in linha:
                        try:
                            ch.encode("cp850")
                        except UnicodeEncodeError:
                            problemas.append(f"{os.path.basename(arquivo)}:{n} {ch!r}")
                            break
        self.assertEqual(problemas, [])

    def test_glifos_tem_alternativa_ascii(self):
        # OK/NO/DOTS saem daqui: símbolo no código, ASCII quando o console não aceita
        self.assertIn(core.OK, ("✓", "+"))
        self.assertIn(core.NO, ("✗", "-"))


class TestCancelamento(unittest.TestCase):
    """Esc/Ctrl+C tem que matar o aria2c na hora, sem esperar o arquivo."""

    def test_cancelar_mata_o_aria2_na_hora(self):
        import queue
        from lazyrip import download as dl

        class Saida:
            """stdout que fica bloqueado: simula aria2c sem imprimir nada."""

            def __init__(self):
                self.fila = queue.Queue()

            def __iter__(self):
                return self

            def __next__(self):
                item = self.fila.get(timeout=5)
                if item is None:
                    raise StopIteration
                return item

        class FalsoProc:
            def __init__(self):
                self.stdout = Saida()
                self.returncode = None
                self.terminado = False

            def terminate(self):
                self.terminado = True
                self.stdout.fila.put(None)

            def kill(self):
                self.terminate()

            def wait(self, timeout=None):
                if self.returncode is None:
                    self.returncode = 0
                return self.returncode

            def poll(self):
                return self.returncode

        proc = FalsoProc()
        estado = {"parar": False}
        originais = dl.find_aria2, dl.subprocess.Popen
        try:
            with tempfile.TemporaryDirectory() as pasta:
                part = os.path.join(pasta, "jogo.rar.part")
                dl.find_aria2 = lambda: "aria2c"
                dl.subprocess.Popen = lambda *a, **k: proc
                threading.Timer(0.3, lambda: estado.__setitem__("parar", True)).start()
                t0 = time.time()
                rc = dl._aria2_download("https://exemplo/f.rar", part, {},
                                        progress=lambda *a: None, quiet=True,
                                        cancelar=lambda: estado["parar"])
                gasto = time.time() - t0
                self.assertFalse(os.path.exists(part))
        finally:
            dl.find_aria2, dl.subprocess.Popen = originais
        self.assertEqual(rc, 2)
        self.assertTrue(proc.terminado, "aria2c não foi terminado")
        self.assertLess(gasto, 2.0, f"cancelar demorou {gasto:.1f}s")


class TestDiagnostico(unittest.TestCase):
    def test_pagina_de_erro_do_cdn(self):
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = os.path.join(pasta, "x.part")
            with open(arquivo, "wb") as fh:
                fh.write(b"<!DOCTYPE html><html><body>Rate limit exceeded, try later"
                         b"</body></html>")
            motivo = core.diagnostico_part(arquivo)
            self.assertIn("página de erro", motivo)
            self.assertIn("token", motivo)
            # HTML genérico (não é erro conhecido) continua sendo recusado
            with open(arquivo, "wb") as fh:
                fh.write(b"<html><body>login</body></html>")
            self.assertIn("página web", core.diagnostico_part(arquivo))
            # arquivo de verdade não gera aviso
            with open(arquivo, "wb") as fh:
                fh.write(b"Rar!" + bytes([0x1a, 0x07, 0x01, 0x00]) + bytes(600))
            self.assertEqual(core.diagnostico_part(arquivo), "")


class TestDesinstalar(unittest.TestCase):
    def test_alvos_nao_incluem_os_jogos(self):
        alvos = core.alvos_desinstalar()
        self.assertIn(core.CONFIG_FILE, alvos)
        self.assertIn(core.CACHE_FILE, alvos)
        self.assertIn(core.pasta_dados(), alvos)
        # desinstalar apaga configuração e cache; a pasta de download é do usuário
        jogos = os.path.abspath(core.downloads_dir())
        for alvo in alvos:
            self.assertNotEqual(os.path.abspath(alvo), jogos, alvo)


class TestLog(unittest.TestCase):
    def test_log_grava_e_esconde_token(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, "sub", "lazyrip.log")
            self.assertEqual(core.ativar_log(caminho), caminho)
            core.log("teste de diário")
            url = core.sem_token("https://fs9.megadb.xyz/a/b.rar?download_token=segredo")
            self.assertNotIn("segredo", url)
            self.assertTrue(url.endswith("?…"), url)
            core.log(f"url mascarada: {url}")
            with open(caminho, encoding="utf-8") as fh:
                conteudo = fh.read()
            self.assertIn("teste de diário", conteudo)
            self.assertIn("?…", conteudo)
        core.LOG_ATIVO = False  # não vaza para outros testes


if __name__ == "__main__":
    unittest.main(verbosity=2)
