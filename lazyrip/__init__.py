"""lazyrip — busca e baixa jogos do steamrip.com pelo terminal.

A API pública é reexportada aqui, então `import lazyrip as core` continua valendo
(era o nome do módulo único antigo). Quem quiser importar só uma parte pode usar
os submódulos direto: `from lazyrip.busca import fetch_search`.
"""

from .base import *  # noqa: F401,F403
from .base import (_ARIA2_VERIFICOU, _HOSTS_EXTRA, _USE_COLOR, _cache_get,
                   _cache_put, _sha256, _visible_len, ativar_log, log, log_erro)

from .busca import *  # noqa: F401,F403
from .busca import (_SINOPSE_CACHE, _limpar_texto_steam, _melhor_appid,
                    _nome_busca, _norm, _steam_json)

from .saida import *  # noqa: F401,F403

from .download import *  # noqa: F401,F403
from .download import (_aria2_download, _fetch_to_file, _progress, _range_probe,
                       parse_aria2_progress)

from .espelhos import *  # noqa: F401,F403
from .espelhos import (RESOLVEDORES, _bzhr_attempt, _launch_chromium,
                       _megadb_attempt)

from .cli import *  # noqa: F401,F403
from .cli import main
