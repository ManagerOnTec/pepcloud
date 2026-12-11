"""
Filtros do ADMIN persistentes na SESSÃO (todas as telas de listagem)
=====================================================================

Regra de negócio:
- Qualquer filtro aplicado numa listagem do Django Admin (filtros laterais,
  busca `q`, filtros analíticos de topo e datas De/Até) fica gravado na
  SESSÃO do usuário.
- Ao voltar para a listagem SEM querystring (ex.: abriu a tela pelo menu),
  a listagem reapresenta os MESMOS filtros — o recorte só sai quando o
  usuário clica em "✕ Limpar Todos os Filtros" (barra de topo) ou
  "&#10006; Limpar filtros" (painel lateral). Ambos passam por
  ``?limpar_filtros=1`` e limpam URL + sessão, com mensagem clara.

Implementação como MIDDLEWARE para valer para TODOS os ModelAdmin de uma vez
(sem tocar admin por admin). A chave da sessão é POR TELA
(``admin_filtros:<app>.<model>``): os filtros de uma tela não vazam para a
outra. Filtragem de múltipla escolha (valores repetidos) é preservada via
``urlencode(request.GET)``.
"""

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.urls import resolve
from urllib.parse import urlencode

# Parâmetro que aciona a limpeza (barra de topo e painel lateral).
PARAM_LIMPAR = 'limpar_filtros'

# Parâmetros técnicos que NUNCA são persistidos nem restaurados:
# paginação, ordenação, popup de seleção, erro de lookup e o próprio
# parâmetro de limpeza. A busca `q` PERSISTE (faz parte do recorte).
_PARAMETROS_TECNICOS = frozenset({
    'p', 'all', 'o', '_popup', '_to_field', '_changelist_filters',
    'e', PARAM_LIMPAR,
})

_CHAVE_SESSAO_PREFIXO = 'admin_filtros:'


def _parametros_persistentes(querydict):
    """Lista de (chave, valor) persistível, na ordem da URL."""
    return [
        (k, v) for k, v in querydict.items()
        if k not in _PARAMETROS_TECNICOS and v != ''
    ]


class AdminFiltrosSessaoMiddleware:
    """
    1. GET da changelist COM filtros  -> grava na sessão (por tela).
    2. GET da changelist SEM querystring -> restaura da sessão (redirect).
    3. GET com ``?limpar_filtros=1``  -> apaga a sessão da tela + mensagem.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == 'GET' and request.path.startswith('/admin/'):
            user = getattr(request, 'user', None)
            if user is not None and user.is_authenticated and user.is_staff:
                try:
                    match = resolve(request.path)
                except Exception:
                    match = None
                # Nas URLs do admin a changelist é <app>_<model>_changelist;
                # o nome da rota junta app+model com '_' e o model também tem
                # '_' (ambíguo para split). O CAMINHO é inequívoco:
                # /admin/<app_label>/<model_name>/ (changelist tem exatamente
                # esses segmentos; listas de model com pk têm um a mais).
                if match and match.app_name == 'admin' \
                        and str(match.url_name or '').endswith('_changelist'):
                    segmentos = [s for s in request.path.split('/') if s]
                    if len(segmentos) == 3 and segmentos[0] == 'admin':
                        app_label, model_name = segmentos[1], segmentos[2]
                        chave = (
                            f'{_CHAVE_SESSAO_PREFIXO}{app_label}.{model_name}'
                        )
                        resposta = self._tratar_changelist(request, chave)
                        if resposta is not None:
                            return resposta

        return self.get_response(request)

    # ------------------------------------------------------------------
    def _tratar_changelist(self, request, chave):
        # 1. LIMPAR: apaga a sessão da tela e cai na URL sem filtros,
        #    avisando com mensagem clara como os filtros funcionam.
        if request.GET.get(PARAM_LIMPAR):
            if chave in request.session:
                del request.session[chave]
            messages.info(
                request,
                'Filtros desta listagem foram limpos. Enquanto você navega, '
                'os filtros continuam gravados na sua sessão e reaparecem '
                'nesta tela; eles só são removidos quando você usa '
                '“✕ Limpar Todos os Filtros”.',
            )
            return HttpResponseRedirect(request.path)

        filtros_sessao = request.session.get(chave)

        # 2. SEM filtros na URL: restaura os filtros gravados (redirect para
        #    a mesma tela com a querystring persistida). Só quando a URL está
        #    TOTALMENTE vazia — usuário abriu a tela pelo menu.
        if not request.GET:
            if filtros_sessao:
                query = filtros_sessao if isinstance(filtros_sessao, str) \
                    else urlencode(filtros_sessao)
                return HttpResponseRedirect(f'{request.path}?{query}')
            return None

        # 3. COM filtros novos na URL: grava/atualiza na sessão (por tela).
        persistentes = _parametros_persistentes(request.GET)
        if persistentes:
            request.session[chave] = urlencode(persistentes)
        else:
            # Só parâmetros técnicos (ex.: paginação de uma listagem sem
            # filtros): sessão da tela não precisa existir.
            request.session.pop(chave, None)
        return None
