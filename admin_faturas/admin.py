from django.forms import DateInput
import re
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.middleware.csrf import get_token
from django.contrib import admin
from django.http import HttpResponseRedirect
from django.urls import path
from django.shortcuts import redirect, get_object_or_404
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse
from contas.models import Perfil
from .models import AcordoFaturamento, PreFatura, Fatura, BaixaFatura, periodo_cobranca
from .forms import (
    AcordoFaturamentoForm, BaixaFaturaForm, FaturaAnexoUploadForm,
    FaturaForm, PreFaturaForm,
)
from django.contrib import messages
from django.utils import timezone
from dominios.utils import (
    ExportToXLSMixin, ExportToXLSWithAttachmentsMixin,
    AdminEstabelecimentoPadraoMixin, StatusFilterAdminMixin, chain_form_init,
    Select2AdminModelAdminMixin, ExclusaoEmLoteComRegrasMixin,
    EdicaoComRegrasMixin, BotaoExcluirLinhaMixin,
)
from .dashboard import (
    AcordoFaturamentoPagadorFilter, FaturasDashboardMixin, _money, _qtd,
)
from datetime import timedelta, date
import calendar
from decimal import Decimal
from django.db import models
from admin_cadastros.utils import EstabelecimentoFilterAdminMixin
from admin_cadastros.models import Pessoa
from admin_cadastros_financeiros.models import TransacaoFinanceira
from admin_financeiro.models import CompetenciaBancaria, MovimentoBancario
from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from django import forms
from django.db import DatabaseError, IntegrityError, transaction
import logging
from django.utils.html import format_html
from django.urls import reverse
from datetime import datetime
from django.contrib import admin
from .models import AcordoFaturamento, PreFatura, Fatura, BaixaFatura
from .changelist_editavel import ChangeListEditavel  # noqa: F401
from .changelist_editavel import ChangeListEditavel  # noqa: F401

logger = logging.getLogger(__name__)


class DateInput(forms.DateInput):
    input_type = 'date'
    format = '%d/%m/%Y'  # Define o formato de entrada de data


class CustomDateFilter(admin.SimpleListFilter):
    title = _('Competência')
    parameter_name = 'competencia'

    def lookups(self, request, model_admin):
        # Obtém todas as competências únicas do modelo PreFatura com status 'A'
        competencias = PreFatura.objects.filter(
            status='A'  # Adiciona o filtro para status 'A'
        ).values_list(
            'competencia', flat=True
        ).distinct().order_by('competencia')
        # Para fins de depuração, imprima as competências obtidas
        # print("Competências obtidas do banco de dados:", competencias)

        # Formata as datas no formato desejado para o filtro
        formatted_dates = [
            (competencia.strftime('%Y-%m-%d'), competencia.strftime('%d/%m/%Y'))
            for competencia in competencias
        ]

        # Para fins de depuração, imprima as datas formatadas
        # print("Datas formatadas para o filtro:", formatted_dates)

        return formatted_dates

    def queryset(self, request, queryset):
        valor = self.value()
        # O valor pode chegar como lista (a listagem editável monta os
        # `used_parameters` do próprio request); usa o primeiro.
        if isinstance(valor, (list, tuple)):
            valor = valor[0] if valor else None
        if valor:
            try:
                # Tenta converter o valor da URL para uma data no formato 'yyyy-mm-dd'
                date_obj = datetime.strptime(valor, '%Y-%m-%d')
                return queryset.filter(competencia=date_obj)
            except (ValueError, TypeError):
                return queryset
        return queryset

    # Removendo o método 'choices' que foi sobrescrito anteriormente
    # def choices(self, changelist):
    #     # Remove a escolha padrão 'All'
    #     return []

    # Mantém os métodos padrão abaixo, se necessário
    def expected_parameters(self):
        return [self.parameter_name]

    def field_name(self):
        return format_html(
            '<input type="date" name="competencia" value="{}" style="width: 110px; display: inline-block; margin-left: 5px;" />',
            self.value() if self.value() else ''
        )

    def value(self):
        if self.used_parameters.get(self.parameter_name):
            return self.used_parameters[self.parameter_name]
        return None


class PreFaturadoQueryFilter(admin.SimpleListFilter):
    title = 'Pré-Faturado'
    parameter_name = 'pre_faturado_status'

    def lookups(self, request, model_admin):
        return (('sim', 'Pré-Faturados'), ('nao', 'Sem Pré-Fatura'))

    def queryset(self, request, queryset):
        if self.value() == 'sim':
            return queryset.filter(pre_faturado=True)
        if self.value() == 'nao':
            return queryset.filter(pre_faturado=False)
        return queryset
class EmpenhoPreFaturaFilter(admin.SimpleListFilter):
    title = 'Empenho'
    parameter_name = 'empenho_status'

    def lookups(self, request, model_admin):
        return (('com', 'Com empenho'), ('sem', 'Sem empenho'))

    def queryset(self, request, queryset):
        from django.db.models import Q
        if self.value() == 'com':
            return queryset.exclude(empenho__isnull=True).exclude(empenho='')
        if self.value() == 'sem':
            return queryset.filter(Q(empenho__isnull=True) | Q(empenho=''))
        return queryset
class EmpenhoAcordoFaturamentoFilter(admin.SimpleListFilter):
    title = 'Empenho Global'
    parameter_name = 'empenho_global_status'

    def lookups(self, request, model_admin):
        return (('com', 'Com empenho'), ('sem', 'Sem empenho'))

    def queryset(self, request, queryset):
        from django.db.models import Q
        if self.value() == 'com':
            return queryset.exclude(empenho_global__isnull=True).exclude(empenho_global='')
        if self.value() == 'sem':
            return queryset.filter(
                Q(empenho_global__isnull=True) | Q(empenho_global=''))
        return queryset
class PreFaturaAdmin(BotaoExcluirLinhaMixin, EdicaoComRegrasMixin, ExclusaoEmLoteComRegrasMixin, AdminEstabelecimentoPadraoMixin, FaturasDashboardMixin, Select2AdminModelAdminMixin, ExportToXLSMixin, admin.ModelAdmin):

    form = PreFaturaForm
    actions = ['export_as_xls', 'faturar_pre_faturas_em_lote',
               'excluir_selecionados']
    # Seleção para as ações em lote (ex.: "Faturar pré-faturas selecionadas").
    # O POST de uma ação é tratado ANTES de o Django olhar o formset
    # (`_save` ausente), então os campos ocultos do `changelist-form` não
    # interferem na ação.
    selecao_desabilitada = False

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                '<path:object_id>/faturar/',
                self.admin_site.admin_view(self.faturar_pre_fatura_view),
                name='admin_faturas_prefatura_faturar',
            ),
        ]
        return custom_urls + urls
    def render_change_form(self, request, context, *args, **kwargs):
        if context.get('original') and context['original']._meta.model is PreFatura:
            context['faturar_form_template'] = (
                'admin_faturas/includes/faturar_form_inline.html')
        return super().render_change_form(
            request, context, *args, **kwargs)
    @admin.action(description='Faturar pré-faturas selecionadas')
    def faturar_pre_faturas_em_lote(self, request, queryset):
        geradas = 0
        ja_faturadas = 0
        erros = 0
        for prefatura in queryset:
            try:
                with transaction.atomic():
                    if self._faturar_pre_fatura(prefatura, request.user):
                        geradas += 1
                    else:
                        ja_faturadas += 1
            except Exception:
                erros += 1
        if geradas:
            self.message_user(
                request, f'{geradas} fatura(s) gerada(s) com sucesso.',
                level=messages.SUCCESS)
        if ja_faturadas:
            self.message_user(
                request, f'{ja_faturadas} pré-fatura(s) já estavam faturadas; '
                'foram ignoradas.', level=messages.WARNING)
        if erros:
            self.message_user(
                request, f'Falha ao gerar {erros} fatura(s). '
                'As outras selecionadas foram processadas normalmente.',
                level=messages.ERROR)

    def _faturar_pre_fatura(self, prefatura, user=None):
        if Fatura.objects.filter(prefatura_ptr_id=prefatura.pk).exists():
            return False
        prefatura.pre_faturado = True
        if user:
            prefatura.us_atualizacao = user
            prefatura.dt_atualizacao = timezone.now()
            prefatura.save(update_fields=[
                'pre_faturado', 'us_atualizacao', 'dt_atualizacao',
            ])
        else:
            prefatura.save(update_fields=['pre_faturado'])
        prefatura.create_fatura()
        return True
    def changelist_view(self, request, extra_context=None):
        # ModelAdmin.get_list_display() não recebe request; guarde-o para o
        # renderizador do botão, que precisa incluir o token CSRF do POST.
        self._current_request = request
        # Edição em linha de linhas TRAVADAS pelo fluxo: recusa com mensagem.
        if request.method == 'POST' and '_save' in request.POST:
            self._recusar_edicoes_em_linha(request)
        return super().changelist_view(request, extra_context=extra_context)
    def get_list_display(self, request):
        self._current_request = request
        return super().get_list_display(request)
    def faturar_pre_fatura_view(self, request, object_id):
        if request.method != 'POST':
            return HttpResponseRedirect(
                reverse('admin:admin_faturas_prefatura_changelist'))

        # A própria URL identifica a pré-fatura; não confie em object_id de
        # POST, que pode vir como "undefined" quando o botão está na tabela.
        prefatura = get_object_or_404(PreFatura, pk=object_id)
        try:
            with transaction.atomic():
                gerada = self._faturar_pre_fatura(prefatura, request.user)
            if gerada:
                messages.success(
                    request, f'Fatura gerada para a pré-fatura {prefatura.pk}.')
            else:
                messages.info(
                    request, f'A pré-fatura {prefatura.pk} já foi faturada.')
        except Exception as erro:
            messages.error(
                request,
                f'Não foi possível gerar a fatura da pré-fatura '
                f'{prefatura.pk}: {erro}')

        # O browser envia a URL completa da changelist junto ao POST para
        # preservar integralmente os filtros da listagem.
        return_to = request.POST.get('return_to', '')
        if not url_has_allowed_host_and_scheme(
                return_to, allowed_hosts={request.get_host()},
                require_https=request.is_secure()):
            return_to = reverse('admin:admin_faturas_prefatura_changelist')
        return redirect(return_to)

    def gerar_fatura_button(self, obj):
        if Fatura.objects.filter(prefatura_ptr_id=obj.pk).exists():
            return format_html(
                '<span title="Faturada" style="color:#198754;font-size:18px;'
                'font-weight:bold;">&#10003;</span>')
        if obj.pre_faturado:
            return format_html(
                '<span title="Marcada para faturar" '
                'style="color:#198754;font-size:18px;font-weight:bold;">'
                '&#10003;</span>')
        url = reverse('admin:admin_faturas_prefatura_faturar', args=[obj.pk])
        csrf_token = get_token(self._current_request)
        # Os filtros da listagem seguem na query string do POST (ver o script
        # de change_list_results_editavel.html).
        return format_html(
            '<button type="button" class="button js-faturar-prefatura" '
            'data-url="{}" data-csrf="{}">Faturar</button>',
            url, csrf_token)
    gerar_fatura_button.short_description = 'Faturamento'
    gerar_fatura_button.allow_tags = True

    def get_top_filter_presets(self, request):
        # Presets de competência e vencimento das pré-faturas.
        hoje = timezone.localdate()
        if hoje.month == 1:
            inicio_anterior = date(hoje.year - 1, 12, 1)
        else:
            inicio_anterior = date(hoje.year, hoje.month - 1, 1)
        if hoje.month == 12:
            inicio_proximo = date(hoje.year + 1, 1, 1)
        else:
            inicio_proximo = date(hoje.year, hoje.month + 1, 1)

        def url_competencia(**filtros):
            params = self._query_params(request)
            for chave in list(params.keys()):
                if chave.startswith((
                    'competencia__', 'dt_vencimento__',
                    'pre_faturado_status', 'pre_faturado__exact',
                )):
                    params.pop(chave, None)
            params.update(filtros)
            query = params.urlencode()
            return f'{request.path}?{query}' if query else request.path
        def competencia_ativa(ano, mes):
            return (request.GET.get('competencia__year') == str(ano)
                    and request.GET.get('competencia__month') == str(mes))

        return [
            {'label': 'Todos', 'url': url_competencia(),
             'active': not any(k.startswith(('competencia__', 'dt_vencimento__'))
                               for k in request.GET)},
            {'label': f'Competência atual ({hoje:%m/%Y})',
             'url': url_competencia(competencia__year=hoje.year,
                                    competencia__month=hoje.month),
             'active': competencia_ativa(hoje.year, hoje.month)},
            {'label': 'Competência anterior',
             'url': url_competencia(competencia__year=inicio_anterior.year,
                                    competencia__month=inicio_anterior.month),
             'active': competencia_ativa(inicio_anterior.year,
                                         inicio_anterior.month)},
            {'label': 'Próxima competência',
             'url': url_competencia(competencia__year=inicio_proximo.year,
                                    competencia__month=inicio_proximo.month),
             'active': competencia_ativa(inicio_proximo.year,
                                         inicio_proximo.month)},
            {'label': 'Vencidas',
             'url': url_competencia(dt_vencimento__lt=hoje.isoformat()),
             'active': request.GET.get('dt_vencimento__lt') == hoje.isoformat()},
            {'label': 'A vencer',
             'url': url_competencia(dt_vencimento__gte=hoje.isoformat()),
             'active': request.GET.get('dt_vencimento__gte') == hoje.isoformat()},
        ]

    dashboard_competencia_field = 'competencia'
    dashboard_vencimento_field = 'dt_vencimento'
    dashboard_valor_field = 'valor'

    # Listagem editável com TODAS as colunas do list_display (ver
    # admin_faturas/changelist_editavel.py).
    def get_changelist(self, request, **kwargs):
        from .changelist_editavel import ChangeListEditavel
        return ChangeListEditavel

    readonly_fields = ['us_registro', 'dt_registro',
                       'us_atualizacao', 'dt_atualizacao']

    def get_pagador(self, obj):
        if obj.pagador_pj:
            return obj.pagador_pj.empresa
        if obj.pagador_pf:
            return obj.pagador_pf.nome
        return "-"
    get_pagador.short_description = "Pagador"

    def get_documento_pagador(self, obj):
        if obj.pagador_pj and hasattr(obj.pagador_pj, 'cnpj'):
            return obj.pagador_pj.cnpj
        if obj.pagador_pf and hasattr(obj.pagador_pf, 'cpf'):
            return obj.pagador_pf.cpf
        return "-"
    get_documento_pagador.short_description = "CNPJ / CPF"

    # ORDEM: id → botões personalizados → dados → excluir (no fim).
    list_display = ['id', 'gerar_fatura_button', 'excluir_linha',
                    'get_pagador', 'cliente', 'competencia', 'dia_envio',
                    'dt_vencimento', 'valor', 'empenho', 'nr_contrato',
                    'nr_aditivo', 'estabelecimento', 'status']
    list_editable_sempre = ['valor', 'empenho', 'status']
    list_editable = list_editable_sempre

    list_display_links = ['id']

    search_fields = ['pagador_pj__empresa', 'pagador_pf__nome', 'empenho',
                     'dia_envio', 'cliente', 'nr_contrato', 'nr_aditivo']
    list_filter = [AcordoFaturamentoPagadorFilter, StatusFilterAdminMixin,
                   PreFaturadoQueryFilter, EmpenhoPreFaturaFilter,
                   EstabelecimentoFilterAdminMixin,
                   'cliente', 'dia_envio', CustomDateFilter]
    ordering = ['competencia', 'cliente', 'nr_contrato',
                'nr_aditivo', 'valor', 'dia_envio', 'pre_faturado', 'id']
    list_per_page = 99

    def list_editable_permitido(self, request):
        """Pré-fatura que JÁ gerou a fatura não tem edição em linha.

        A edição em linha passa pelas mesmas regras da tela de alteração
        (`motivo_recusa_edicao`): as linhas travadas saem como texto (ver
        `ChangeListEditavel.linha_renderizada`).
        """
        campos = list(self.list_editable_sempre)
        # No recorte “Faturadas” a linha já está faturada: o `status` (coluna
        # editável da listagem) vira texto, como no restante do fluxo.
        if request.GET.get('pre_faturado_status') == 'sim' and 'status' in campos:
            campos.remove('status')
        return campos

    def get_linhas_nao_editaveis(self, request):
        """Pks (string) cujas colunas editaveis aparecem como TEXTO.

        Pré-fatura com FATURA gerada: a tela de alteração já recusa
        (`motivo_recusa_edicao`), então a listagem também não deixa editar.
        """
        return {str(pk) for pk in Fatura.objects.values_list(
            'prefatura_ptr_id', flat=True)}

    # ------------------------------------------------------------------
    # DASHBOARD DE PRÉ-FATURAS
    # ------------------------------------------------------------------
    def get_dashboard_kpis(self, request, queryset):
        from django.db.models import Sum
        hoje = timezone.localdate()
        total = queryset.aggregate(t=Sum('valor'))['t'] or 0
        pre_faturado = queryset.filter(pre_faturado=True).aggregate(
            t=Sum('valor'))['t'] or 0
        vencidas = queryset.filter(
            pre_faturado=False, dt_vencimento__lt=hoje).aggregate(
            t=Sum('valor'))['t'] or 0

        return [
            {
                'title': 'Pré-Faturas',
                'value': _qtd(queryset.count()),
                'subtitle': 'Registros no filtro',
                'color_class': 'kpi-blue',
                'icon': 'fa-file-invoice',
            },
            {
                'title': 'Valor Total',
                'value': _money(total),
                'subtitle': 'Soma do valor das pré-faturas',
                'color_class': 'kpi-teal',
                'icon': 'fa-money-bill-wave',
            },
            {
                'title': 'A Faturar',
                'value': _money(total - pre_faturado),
                'subtitle': f'{_qtd(queryset.filter(pre_faturado=False).count())} pendentes',
                'color_class': 'kpi-orange',
                'icon': 'fa-hourglass-half',
            },
            {
                'title': 'Vencidas sem Faturar',
                'value': _money(vencidas),
                'subtitle': f'Vencimento anterior a {hoje:%d/%m/%Y}',
                'color_class': 'kpi-red',
                'icon': 'fa-triangle-exclamation',
            },
            {
                'title': 'Já Faturado',
                'value': _money(pre_faturado),
                'subtitle': f'{_qtd(queryset.filter(pre_faturado=True).count())} convertidas',
                'color_class': 'kpi-green',
                'icon': 'fa-circle-check',
            },
        ]

    def get_top_extra_filters(self, request):
        status = request.GET.get('status')
        pre_faturado = request.GET.get('pre_faturado_status')
        empenho = request.GET.get('empenho_status')
        return [
            self.filtro_todos_status(request, (
                'status', 'pre_faturado_status', 'empenho_status')),
            {
                'label': 'Ativos',
                'url': self._url_com(request, status='A'),
                'active': status == 'A',
                'icon': '✅',
            },
            {
                'label': 'Inativos',
                'url': self._url_com(request, status='I'),
                'active': status == 'I',
                'icon': '🚫',
            },
            {
                'label': 'Faturadas',
                'url': self._url_com(request, pre_faturado_status='sim'),
                'active': pre_faturado == 'sim',
                'icon': '🧾',
            },
            {
                'label': 'Não Faturadas',
                'url': self._url_com(request, pre_faturado_status='nao'),
                'active': pre_faturado == 'nao',
                'icon': '➕',
            },
            {
                'label': 'Com Empenho',
                'url': self._url_com(request, empenho_status='com'),
                'active': empenho == 'com',
                'icon': '📌',
            },
            {
                'label': 'Sem Empenho',
                'url': self._url_com(request, empenho_status='sem'),
                'active': empenho == 'sem',
                'icon': '📌',
            },
        ]
    top_extra_filter_label = 'Status, Pré-Fatura & Empenho'

    def get_readonly_fields(self, request, obj=None):
        if obj:  # Se o objeto já existir (change)
            return self.readonly_fields  # Não altera o comportamento padrão
        else:  # Se for uma nova instância (add)
            # Converter para lista para permitir a concatenação
            return self.readonly_fields + ['pre_faturado', 'status']

    # TODO: AJUSTAR PARA FILTRAR PADRAO OU QQ UM OUTRO

    def save_model(self, request, obj, form, change):
        if not change:
            obj.us_registro = request.user
            obj.dt_registro = timezone.now()
        else:
            obj.us_atualizacao = request.user
            obj.dt_atualizacao = timezone.now()
        super().save_model(request, obj, form, change)
        if obj.pre_faturado and not Fatura.objects.filter(
                prefatura_ptr_id=obj.pk).exists():
            obj.create_fatura()

    def has_delete_permission(self, request, obj=None):
        """Permissão de exclusão (padrão do Django + regra do fluxo).

        Sem `obj` é a checagem GENÉRICA (usada para exibir a ação em lote
        "Excluir selecionados"): vale a permissão `delete` do usuário.
        Com `obj`, a recusa por regra vira mensagem amigável.
        """
        if not super().has_delete_permission(request, obj):
            return False
        if obj is not None:
            # HERANÇA MULTITABLE: ao excluir uma FATURA o Django também coleta
            # a linha pai (PreFatura de mesma pk) e, por isso, consulta ESTE
            # admin de novo para ela. Nesse caso não há pré-fatura a recusar
            # — ela é a própria fatura sendo excluída. Sem este atalho a tela
            # da fatura exibia “a pré-fatura N já gerou a fatura N” e
            # bloqueava a exclusão (tela “Não é possível excluir Fatura”).
            if Fatura.objects.filter(pk=obj.pk).exists():
                return True
            motivo = self._recusa_exclusao(obj)
            if motivo:
                messages.error(request, motivo)
                return False
        return True

    def _recusa_exclusao(self, obj):
        """Motivo para BLOQUEAR a exclusão, checando a pré-fatura E a fatura
        gerada por ela (a fatura é objeto separado na herança multitable)."""
        motivo = obj.motivo_recusa_exclusao()
        if motivo:
            return motivo
        fato = Fatura.objects.filter(prefatura_ptr_id=obj.pk).first()
        if fato is not None:
            return fato.motivo_recusa_exclusao()
        return None

    def delete_queryset(self, request, queryset):
        """Exclui só as pré-faturas SEM impedimento; as demais ficam com
        mensagem amigável explicando o motivo."""
        if not self.has_delete_permission(request):
            messages.error(
                request, "Não é possível excluir registros deste tipo.")
            return
        excluidas = 0
        for obj in list(queryset):
            motivo = self._recusa_exclusao(obj)
            if motivo:
                messages.warning(request, motivo)
                continue
            super().delete_model(request, obj)
            excluidas += 1
        if excluidas:
            messages.success(
                request, f'{excluidas} pré-fatura(s) excluída(s) com sucesso.')

    def delete_model(self, request, obj):
        """Exclusão de uma pré-fatura: só se ela não tiver fatura gerada, ou
        se a fatura gerada puder ser excluída (regra da fatura)."""
        if not self.has_delete_permission(request, obj):
            messages.error(
                request, "Não é possível excluir este objeto.")
            return
        motivo = self._recusa_exclusao(obj)
        if motivo:
            messages.error(request, motivo)
            return
        super().delete_model(request, obj)


class AcordoFaturamentoAdmin(BotaoExcluirLinhaMixin, EdicaoComRegrasMixin, ExclusaoEmLoteComRegrasMixin, AdminEstabelecimentoPadraoMixin, FaturasDashboardMixin, Select2AdminModelAdminMixin, ExportToXLSMixin, admin.ModelAdmin):
    form = AcordoFaturamentoForm
    dashboard_competencia_field = 'inicio_vigencia'
    dashboard_vencimento_field = 'final_vigencia'
    dashboard_valor_field = 'valor_mensal'

    def get_top_filter_presets(self, request):
        # A tela de convênios filtra os períodos pela competência e vencimento
        # de suas pré-faturas relacionadas.
        hoje = timezone.localdate()
        if hoje.month == 1:
            competencia_anterior = date(hoje.year - 1, 12, 1)
        else:
            competencia_anterior = date(hoje.year, hoje.month - 1, 1)
        if hoje.month == 12:
            competencia_proxima = date(hoje.year + 1, 1, 1)
        else:
            competencia_proxima = date(hoje.year, hoje.month + 1, 1)

        prefixos_periodo = (
            'prefaturas__competencia__', 'prefaturas__dt_vencimento__',
            'inicio_vigencia__', 'final_vigencia__',
        )
        prefixos_vazios = ('inicio_vigencia__', 'final_vigencia__')

        def url_periodo(**filtros):
            params = self._query_params(request)
            for chave in list(params.keys()):
                if chave.startswith(prefixos_periodo):
                    params.pop(chave, None)
            params.update(filtros)
            query = params.urlencode()
            return f'{request.path}?{query}' if query else request.path
        def competencia_url(ref):
            return url_periodo(**{
                'prefaturas__competencia__year': ref.year,
                'prefaturas__competencia__month': ref.month,
            })

        def competencia_ativa(ref):
            return (
                request.GET.get('prefaturas__competencia__year') == str(ref.year)
                and request.GET.get('prefaturas__competencia__month') == str(ref.month)
            )

        tem_periodo = any(
            chave.startswith(prefixos_periodo)
            and bool(request.GET.get(chave))
            for chave in request.GET
        )
        return [
            {'label': 'Todos', 'url': url_periodo(), 'active': not tem_periodo},
            {
                'label': f'Competência atual ({hoje:%m/%Y})',
                'url': competencia_url(hoje),
                'active': competencia_ativa(hoje),
            },
            {
                'label': 'Competência anterior',
                'url': competencia_url(competencia_anterior),
                'active': competencia_ativa(competencia_anterior),
            },
            {
                'label': 'Próxima competência',
                'url': competencia_url(competencia_proxima),
                'active': competencia_ativa(competencia_proxima),
            },
            {
                'label': 'Vencidas',
                'url': url_periodo(**{
                    'prefaturas__dt_vencimento__lt': hoje.isoformat(),
                }),
                'active': request.GET.get(
                    'prefaturas__dt_vencimento__lt') == hoje.isoformat(),
            },
            {
                'label': 'A vencer',
                'url': url_periodo(**{
                    'prefaturas__dt_vencimento__gte': hoje.isoformat(),
                }),
                'active': request.GET.get(
                    'prefaturas__dt_vencimento__gte') == hoje.isoformat(),
            },
        ]

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if any(chave.startswith((
            'prefaturas__competencia__', 'prefaturas__dt_vencimento__',
        )) for chave in request.GET):
            queryset = queryset.distinct()
        return queryset
    def get_top_extra_filters(self, request):
        status = request.GET.get('status')
        pre_faturado = request.GET.get('pre_faturado__exact')
        empenho = request.GET.get('empenho_global_status')
        return [
            self.filtro_todos_status(request, (
                'status', 'pre_faturado__exact', 'empenho_global_status')),
            {'label': 'Ativos', 'url': self._url_com(request, status='A'),
             'active': status == 'A', 'icon': '✅'},
            {'label': 'Inativos', 'url': self._url_com(request, status='I'),
             'active': status == 'I', 'icon': '🚫'},
            {'label': 'Pré-Faturados',
             'url': self._url_com(request, **{'pre_faturado__exact': '1'}),
             'active': pre_faturado == '1', 'icon': '🧾'},
            {'label': 'Sem Pré-Fatura',
             'url': self._url_com(request, **{'pre_faturado__exact': '0'}),
             'active': pre_faturado == '0', 'icon': '➕'},
            {'label': 'Com Empenho',
             'url': self._url_com(request, empenho_global_status='com'),
             'active': empenho == 'com', 'icon': '📌'},
            {'label': 'Sem Empenho',
             'url': self._url_com(request, empenho_global_status='sem'),
             'active': empenho == 'sem', 'icon': '📌'},
        ]

    top_extra_filter_label = 'Status & Pré-Fatura'

    # Listagem editável com TODAS as colunas do list_display (ver
    # admin_faturas/changelist_editavel.py).
    def get_changelist(self, request, **kwargs):
        from .changelist_editavel import ChangeListEditavel
        return ChangeListEditavel

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        valor = (request.GET.get('acordo_faturamento_pagador')
                 or request.GET.get('AcordoFaturamento_pagador'))
        if valor:
            from .dashboard import filtrar_por_acordo_pagador
            queryset = filtrar_por_acordo_pagador(queryset, valor)
        return queryset

    # A geração de pré-faturas é feita pelo botão "Pré-faturar" de cada linha
    # (`gerar_prefaturas_button`). Não existe ação em lote: ela recebia o
    # ModelAdmin no lugar do acordo e não gerava nada.
    actions = ['export_as_xls', 'excluir_selecionados']

    # ORDEM: id → botões personalizados → dados.
    # `excluir_linha` vem logo depois de "Duplicar" (último botão).
    list_display = ['id', 'gerar_prefaturas_button', 'duplicate_button',
                    'excluir_linha', 'acordo_faturamento', 'pagador_pj',
                    'pagador_pf', 'display_clientes', 'client_count',
                    'nr_contrato', 'nr_aditivo', 'inicio_vigencia',
                    'final_vigencia', 'oficio_renovacao_column',
                    'dia_envio', 'dias_pagamento',
                    'valor_mensal', 'valor_diaria', 'empenho_global',
                    'total_value', 'tx_retencao_nf', 'vl_retencao_nf',
                    'modo_fatura', 'estabelecimento', 'status']
    readonly_fields = ['us_registro', 'dt_registro',
                       'us_atualizacao', 'dt_atualizacao']
    list_filter = (
        StatusFilterAdminMixin,
        EstabelecimentoFilterAdminMixin,
        EmpenhoAcordoFaturamentoFilter, 'cliente', 'pre_faturado',
        'dia_envio', 'dias_pagamento', 'modo_fatura', 'dt_registro',
        'us_registro',
    )
    search_fields = ['acordo_faturamento',]
    list_display_links = ['id', 'acordo_faturamento']
    list_editable_sempre = [
        'status', 'valor_mensal', 'valor_diaria', 'dia_envio',
        'dias_pagamento', 'empenho_global', 'nr_contrato', 'nr_aditivo',
        'inicio_vigencia', 'final_vigencia', 'tx_retencao_nf',
        'vl_retencao_nf',
    ]
    list_editable = list_editable_sempre
    list_per_page = 99

    def list_editable_permitido(self, request):
        """Convênio COM pré-fatura gerada não tem edição em linha.

        É a mesma regra da tela de alteração: com pré-fatura gerada o
        convênio é somento leitura (as pré-faturas/faturas é que são
        ajustadas, conforme o fluxo).
        """
        if request.GET.get('pre_faturado__exact') == '1':
            # Recorte “Pré-Faturados”: nenhuma linha editável.
            return []
        return list(self.list_editable_sempre)

    def get_linhas_nao_editaveis(self, request):
        """Convênios COM pré-fatura gerada: editáveis só como texto."""
        return {str(pk) for pk in PreFatura.objects.values_list(
            'acordo_faturamento_id', flat=True)}

    # Recorte da busca do select2: 'cliente' só lista pacientes ativos —
    # o mesmo queryset usado pelo AcordoFaturamentoForm na validação/salvamento.
    select2_querysets = {
        'cliente': Pessoa.objects.filter(
            classificacao_pessoa='paciente', status='A'),
    }

    # Select2 de digitação em todos os FKs/M2M (cliente, pagador PJ/PF, etc.).
    # 'estabelecimento' é filtrado pelo AutocompleteJsonView (search_fields).
    autocomplete_fields = ('estabelecimento',)

    # ------------------------------------------------------------------
    # DASHBOARD DE CONVÊNIOS
    # ------------------------------------------------------------------
    def get_dashboard_kpis(self, request, queryset):
        hoje = timezone.localdate()
        ativos = queryset.filter(status='A')
        em_vigor = ativos.filter(
            inicio_vigencia__lte=hoje, final_vigencia__gte=hoje).count()
        pre_faturados = queryset.filter(pre_faturado=True).count()
        clientes = queryset.values('cliente__id').distinct().count()
        contratos_vencidos = queryset.filter(final_vigencia__lt=hoje).count()

        return [
            {
                'title': 'Convênios',
                'value': _qtd(queryset.count()),
                'subtitle': f'{_qtd(ativos.count())} ativos',
                'color_class': 'kpi-blue',
                'icon': 'fa-file-invoice',
            },
            {
                'title': 'Em Vigor',
                'value': _qtd(em_vigor),
                'subtitle': 'Vigência na data de hoje',
                'color_class': 'kpi-green',
                'icon': 'fa-calendar-days',
            },
            {
                'title': 'Pré-Faturados',
                'value': _qtd(pre_faturados),
                'subtitle': 'Já geraram pré-faturas',
                'color_class': 'kpi-orange',
                'icon': 'fa-receipt',
            },
            {
                'title': 'Clientes Vinculados',
                'value': _qtd(clientes),
                'subtitle': 'Pacientes nos convênios do filtro',
                'color_class': 'kpi-purple',
                'icon': 'fa-users',
            },
            {
                'title': 'Contratos vencidos',
                'value': _qtd(contratos_vencidos),
                'subtitle': 'Convênios com vigência final anterior a hoje',
                'color_class': 'kpi-teal',
                'icon': 'fa-file-circle-xmark',
            },
        ]

    # Método para controlar campos read-only
    def get_readonly_fields(self, request, obj=None):
        if obj:  # Se o objeto já existir (change)
            return self.readonly_fields  # Não altera o comportamento padrão
        else:  # Se for uma nova instância (add)
            # Converter para lista para permitir a concatenação
            return self.readonly_fields + ['pre_faturado', 'status']

    def save_model(self, request, obj, form, change):
        if not change:  # se estiver criando um novo objeto
            obj.us_registro = request.user
            obj.dt_registro = timezone.now()
        else:  # se estiver editando um objeto existente
            obj.us_atualizacao = request.user
            obj.dt_atualizacao = timezone.now()

        super().save_model(request, obj, form, change)

    def display_clientes(self, obj):
        return "; ".join([cliente.nome for cliente in obj.cliente.all()])
    display_clientes.short_description = 'Cliente'

    def client_count(self, obj):
        return obj.cliente.count()
    client_count.short_description = 'Qtd.Cliente(s)'

    def total_value(self, obj):
        valor_mensal = obj.valor_mensal if obj.valor_mensal else 0
        valor_diaria = obj.valor_diaria if obj.valor_diaria else 0
        total = (valor_mensal + (valor_diaria * 30)) * self.client_count(obj)
        return f"{total:.2f}"
    total_value.short_description = 'Vl.Mensal(30 dias)'

    def changelist_view(self, request, extra_context=None):
        extra_context = dict(extra_context or {})
        if self.has_add_permission(request):
            extra_context['acordo_import_url'] = reverse(
                'admin:admin_faturas_acordofaturamento_importar')
        return super().changelist_view(
            request, extra_context=extra_context)

    # ------------------------------------------------------------------
    # OFÍCIO DE RENOVAÇÃO (coluna na listagem + geração de PDF)
    # ------------------------------------------------------------------
    @admin.display(description='Ofício Renovação')
    def oficio_renovacao_column(self, obj):
        """Vazio com botão ENVIAR OFÍCIO quando não enviado;
        após gerado, link para abrir o PDF com a data de geração + link
        para EDITAR o ofício relacionado (oficios_editar). Ao salvar a
        edição, o PDF é regenerado e o espelho no acordo é atualizado."""
        if obj.oficio_renovacao:
            data = timezone.localtime(obj.oficio_renovacao_dt) \
                if obj.oficio_renovacao_dt else None
            rotulo_data = data.strftime('%d/%m/%Y %H:%M') if data else ''
            oficio_vinculado = obj.oficios.order_by('-pk').first()
            link_editar = ''
            if oficio_vinculado:
                link_editar = format_html(
                    ' <a class="button" title="Editar o ofício relacionado '
                    '(ao salvar, o PDF do acordo é atualizado)" '
                    'href="{}">✎ Editar</a>',
                    reverse('oficios_editar',
                            args=[oficio_vinculado.pk]))
            # Link mailto: abre um NOVO e-mail no cliente de correio do
            # navegador (Gmail web via ?view=cm não funciona por link
            # direto; mailto abre o app padrão — Outlook/Thunderbird/Gmail
            # configurado como handler). Assunto + corpo com o texto do
            # ofício; anexo do PDF fica a anexar manualmente pelo usuário.
            link_email = ''
            if oficio_vinculado:
                from urllib.parse import quote
                assunto = (
                    f'Ofício de renovação contratual — Contrato '
                    f'{obj.nr_contrato or ""}')
                corpo = (
                    'Prezados,\n\nSegue em anexo o ofício de renovação '
                    'contratual e reajuste de valores (IPCA) do contrato '
                    f'{obj.nr_contrato or ""}.\n\nAtenciosamente,')
                # DESTINATÁRIOS: e-mail(s) da empresa do PAGADOR do acordo
                # (separados por , ou ; no cadastro). mailto usa ','.
                destinatarios = _emails_da_empresa(getattr(obj.pagador_pj, 'email', ''))
                mailto = 'mailto:'
                if destinatarios:
                    mailto += destinatarios + '?'  # mailto:dest1,dest2?subject=...
                else:
                    mailto += '?'
                link_email = format_html(
                    ' <a class="button" title="Abrir novo e-mail com os '
                    'destinatários do acordo, assunto e texto do ofício '
                    '(anexe o PDF manualmente)" '
                    'href="{}subject={}&body={}">✉ E-mail</a>',
                    mailto, quote(assunto), quote(corpo))
            return format_html(
                '<a class="button" href="{}" target="_blank" '
                'title="Abrir PDF do ofício">Ofício</a>{}{}'
                '<br><small>{}</small>',
                reverse('admin:enviar_oficio_renovacao', args=[obj.pk]),
                link_editar,
                link_email,
                rotulo_data)
        return format_html(
            '<a class="button" style="background:#0d6efd;color:#fff" '
            'title="Gerar e enviar ofício de renovação" '
            'href="{}">Enviar Ofício</a>',
            reverse('admin:enviar_oficio_renovacao', args=[obj.pk]))

    def enviar_oficio_view(self, request, acordo_faturamento_id):
        """Cria um OFÍCIO (app oficios) vinculado ao acordo, com o texto
        inicializado com os dados do acordo na descrição do ofício.

        Reaproveita a estrutura existente: cria o ``Oficios`` (que gera o
        PDF assinado via ``salvar_pdf_prontuario`` no fluxo normal — aqui
        geramos o PDF na hora com o mesmo utilitário). O PDF fica:
        - no Oficio (anexo) — aberto pelo link "Ofício";
        - registrado no acordo (oficio_renovacao/oficio_renovacao_dt).
        """
        from django.contrib import messages
        from django.shortcuts import get_object_or_404, redirect
        from django.http import HttpResponse
        from oficios.models import Oficios
        from prontuarios.utils import salvar_pdf_prontuario
        from admin_pagamentos.importacao import _normalizar_cnpj

        acordo = get_object_or_404(AcordoFaturamento,
                                   pk=acordo_faturamento_id)

        # Ofício de renovação mais recente deste acordo (cria só se não existir)
        oficio_vinculado = acordo.oficios.order_by('-pk').first()

        # Já enviado: abre o PDF espelhado no próprio acordo
        if acordo.oficio_renovacao:
            try:
                with acordo.oficio_renovacao.open('rb') as arquivo:
                    conteudo = arquivo.read()
                resposta = HttpResponse(conteudo, content_type='application/pdf')
                resposta['Content-Disposition'] = (
                    f'inline; filename="oficio_renovacao_{acordo.pk}.pdf"')
                return resposta
            except Exception:
                messages.warning(
                    request,
                    'O PDF do ofício não está disponível no armazenamento. '
                    'Gere novamente o ofício para continuar.')
                return redirect(request.META.get('HTTP_REFERER') or '/')

        try:
            estabelecimento = _estabelecimento_do_request(request)
            empresa = estabelecimento.empresa if estabelecimento else None
            if empresa is None:
                raise ValidationError(
                    'Selecione o estabelecimento na barra superior antes de '
                    'gerar o ofício (a empresa do estabelecimento é a '
                    'remetente).')
            cnpj_empresa = _normalizar_cnpj(empresa.cnpj or '')

            texto = _texto_oficio_renovacao(acordo, empresa, cnpj_empresa)
            # Reutiliza o ofício vinculado existente (evita duplicar a cada
            # "Enviar Ofício"); só cria quando não há nenhum.
            oficio = oficio_vinculado or Oficios.objects.create(
                observacao=(f'Ofício de renovação — Acordo #{acordo.pk} '
                            f'(Contrato {acordo.nr_contrato or "—"})')[:255],
                oficio=texto,
                estabelecimento=estabelecimento,
                acordo_faturamento=acordo,
                assinar=True,
                us_registro=request.user,
                dt_registro=timezone.now(),
                status='A',
            )
            if oficio_vinculado:
                oficio.oficio = texto  # texto sempre atualizado
                oficio.save(update_fields=['oficio'])

            # ESTRUTURA EXISTENTE dos ofícios: gerar pelo utilitário padrão
            # (cabeçalho padrão + assinatura digital quando há certificado).
            # O PDF é gravado no Relatorio (tipo='oficios') apontando o ofício.
            relatorio = salvar_pdf_prontuario(
                request.user, oficio, assinar=oficio.assinar)

            # Espelha o PDF (do Relatorio do ofício) no acordo para o link
            from admin_relatorios.models import Relatorio
            from django.contrib.contenttypes.models import ContentType
            rel_pdf = Relatorio.objects.filter(
                tipo='oficios',
                object_id=oficio.pk).order_by('-pk').first()
            if rel_pdf and rel_pdf.relatorio:
                try:
                    with rel_pdf.relatorio.open('rb') as arquivo:
                        conteudo = arquivo.read()
                    acordo.oficio_renovacao.save(
                        f'oficio_renovacao_{acordo.pk}.pdf',
                        ContentFile(conteudo), save=False)
                except Exception:
                    messages.warning(
                        request,
                        'O PDF do ofício foi gerado, mas não pôde ser '
                        'espelhado no acordo por indisponibilidade do '
                        'armazenamento.')
            acordo.oficio_renovacao_dt = timezone.now()
            acordo.us_atualizacao = request.user
            acordo.dt_atualizacao = timezone.now()
            acordo.save()

            messages.success(
                request, 'Ofício de renovação criado (app Ofícios), PDF '
                'gerado e vinculado ao acordo.')
        except ValidationError as erro:
            messages.error(request, '; '.join(erro.messages))
        except Exception as erro:
            messages.error(
                request, f'Não foi possível gerar o ofício: {erro}. '
                'Revise os dados do acordo e do estabelecimento.')
        return redirect(
            'admin:admin_faturas_acordofaturamento_changelist')

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('duplicate/<int:acordo_faturamento_id>/',
                 self.admin_site.admin_view(self.duplicate_view),
                 name='duplicate_acordo_faturamento'),
            path('gerar_prefaturas/<int:acordo_faturamento_id>/',
                 self.admin_site.admin_view(self.gerar_prefaturas_view),
                 name='gerar_prefaturas'),
            # OFÍCIO DE RENOVAÇÃO: gera o PDF com os dados do acordo.
            path('enviar_oficio/<int:acordo_faturamento_id>/',
                 self.admin_site.admin_view(self.enviar_oficio_view),
                 name='enviar_oficio_renovacao'),
            # IMPORTAÇÃO da planilha CONVENIOS.xlsx (botão na changelist).
            path('importar-planilha/',
                 self.admin_site.admin_view(self.importar_planilha_view),
                 name='admin_faturas_acordofaturamento_importar'),
        ]
        return custom_urls + urls

    # ------------------------------------------------------------------
    # IMPORTAÇÃO DE PLANILHA (CONVENIOS.xlsx)
    # ------------------------------------------------------------------
    def importar_planilha_view(self, request):
        """Upload, revisão editável e gravação atômica dos acordos."""
        from zipfile import BadZipFile

        from django.template.response import TemplateResponse
        from openpyxl.utils.exceptions import InvalidFileException
        from uuid import uuid4

        from dominios.breadcrumbs import breadcrumbs_context
        from .importacao import (
            ACORDOS_SESSION_KEY, ACORDOS_TEMP_PREFIX,
            AcordoImportRowFormSet, UploadAcordosForm, importar,
            formatar_clientes_revisao, ler_planilha,
        )

        contexto = dict(self.admin_site.each_context(request))
        contexto.update({'title': 'Importar acordos de faturamento',
                         'opts': self.model._meta,
                         'model_admin': self})
        contexto.update(breadcrumbs_context(
            self.admin_site, request, self.model._meta.app_label,
            modelo_nome='Importar acordos',
            modelo_url=reverse(
                'admin:admin_faturas_acordofaturamento_changelist')))

        def remover_pendencia(token, pendencia=None):
            pendencias = dict(request.session.get(ACORDOS_SESSION_KEY, {}))
            existente = pendencias.pop(token, None)
            request.session[ACORDOS_SESSION_KEY] = pendencias
            storage_name = (existente or pendencia or {}).get('storage_name')
            if storage_name:
                try:
                    default_storage.delete(storage_name)
                except Exception:
                    logger.exception(
                        'Falha ao remover planilha temporária da importação %s',
                        token)

        def renderizar_revisao(acordos, avisos, formset, pendencia, token):
            for acordo, form in zip(acordos, formset.forms):
                form.preview = acordo
            contexto.update({
                'acordos': acordos,
                'avisos': avisos,
                'total_competencias': sum(
                    acordo['qtd_competencias'] for acordo in acordos),
                'formset': formset,
                'pendencia': pendencia,
                'token': token,
                'previa': True,
            })
            return TemplateResponse(
                request, 'admin_faturas/importar_acordos.html', contexto)

        if not self.has_add_permission(request):
            messages.error(
                request, 'Você não tem permissão para importar acordos. '
                'Solicite ao administrador o acesso de criação.')
            return redirect(
                'admin:admin_faturas_acordofaturamento_changelist')

        token = request.GET.get('token') or request.POST.get('token')
        if request.method == 'POST' and request.POST.get('acao') == 'cancelar':
            pendencia = request.session.get(
                ACORDOS_SESSION_KEY, {}).get(token)
            if token:
                remover_pendencia(token, pendencia)
            messages.info(
                request, 'Importação cancelada; nenhum acordo foi criado.')
            return redirect(
                'admin:admin_faturas_acordofaturamento_changelist')

        if not token:
            form = UploadAcordosForm(
                request.POST or None, request.FILES or None)
            if request.method == 'POST' and form.is_valid():
                arquivo = form.cleaned_data['planilha']
                conteudo = arquivo.read()
                try:
                    acordos, avisos = ler_planilha(conteudo)
                except (BadZipFile, InvalidFileException, OSError, ValueError):
                    logger.exception('Falha ao ler planilha de acordos')
                    form.add_error(
                        'planilha',
                        'Não foi possível ler a planilha. Verifique o arquivo '
                        'e tente novamente.')
                else:
                    if not acordos:
                        form.add_error(
                            'planilha',
                            'Nenhum acordo válido foi encontrado. Corrija a '
                            'planilha e tente novamente.')
                    else:
                        token = uuid4().hex
                        extensao = arquivo.name.rsplit('.', 1)[-1].lower()
                        try:
                            storage_name = default_storage.save(
                                f'{ACORDOS_TEMP_PREFIX}{token}.{extensao}',
                                ContentFile(conteudo))
                        except Exception:
                            logger.exception(
                                'Falha ao armazenar planilha de acordos')
                            form.add_error(
                                'planilha',
                                'Não foi possível guardar a planilha para '
                                'revisão. Tente novamente.')
                        else:
                            pendencias = dict(request.session.get(
                                ACORDOS_SESSION_KEY, {}))
                            pendencias[token] = {
                                'storage_name': storage_name,
                                'nome': arquivo.name.rsplit('/', 1)[-1],
                            }
                            request.session[ACORDOS_SESSION_KEY] = pendencias
                            return redirect(f'{request.path}?token={token}')

            contexto.update({
                'form': form,
                'cancel_url': reverse(
                    'admin:admin_faturas_acordofaturamento_changelist'),
            })
            return TemplateResponse(
                request, 'admin_faturas/importar_acordos.html', contexto)

        pendencia = request.session.get(
            ACORDOS_SESSION_KEY, {}).get(token)
        if not pendencia:
            messages.error(
                request,
                'A importação expirou ou não foi encontrada. Selecione a '
                'planilha novamente.')
            return redirect(
                'admin:admin_faturas_acordofaturamento_importar')

        try:
            with default_storage.open(pendencia['storage_name'], 'rb') as f:
                conteudo = f.read()
            acordos, avisos = ler_planilha(conteudo)
        except Exception:
            logger.exception('Falha ao reler planilha temporária de acordos')
            remover_pendencia(token, pendencia)
            messages.error(
                request, 'Não foi possível recuperar a planilha da revisão. '
                'Envie o arquivo novamente.')
            return redirect(
                'admin:admin_faturas_acordofaturamento_importar')

        iniciais = [{
            'incluir': True,
            'cidade': acordo['cidade'],
            'cidade_rotulo': acordo['cidade_rotulo'],
            'cnpj': acordo['cnpj'],
            'acordo_faturamento': acordo['acordo_faturamento'],
            'nr_contrato': acordo['nr_contrato'],
            'nr_aditivo': '',
            'empenho_global': acordo['empenho_global'],
            'inicio_vigencia': acordo['inicio_vigencia'],
            'final_vigencia': acordo['final_vigencia'],
            'dia_envio': acordo['emitido_no'],
            'dias_pagamento': 30,
            'valor_mensal': acordo['valor_mensal'],
            'valor_diaria': acordo['valor_diaria'],
            'modo_fatura': 'CO',
            'modalidade_contrato': 'CO',
            'descricao_internacao': 'acolhimento',
            'tx_retencao_nf': Decimal('0.00'),
            'vl_retencao_nf': Decimal('0.00'),
            'clientes': formatar_clientes_revisao(acordo['clientes']),
        } for acordo in acordos]
        formset = AcordoImportRowFormSet(
            request.POST if request.method == 'POST' else None,
            initial=iniciais,
            prefix='acordos')
        estabelecimento, _ = self._estabelecimento_da_sessao(
            request, getattr(request.user, 'perfil', None))
        contexto['estabelecimento'] = estabelecimento

        if request.method == 'POST' and request.POST.get('acao') == 'confirmar':
            valido = formset.is_valid()
            if len(formset.forms) != len(acordos):
                erro_revisao = (
                    'A revisão não corresponde à planilha carregada. '
                    'Atualize a tela e tente novamente.')
                if formset.forms:
                    formset.forms[0].add_error(None, erro_revisao)
                else:
                    messages.error(request, erro_revisao)
                valido = False
            selecionados = [
                form for form in formset.forms
                if form.is_valid() and form.cleaned_data.get('incluir')]
            if valido and not selecionados:
                formset.forms[0].add_error(
                    'incluir',
                    'Selecione pelo menos um acordo para importar.')
                valido = False
            if valido and estabelecimento is None:
                formset.forms[0].add_error(
                    None,
                    'Nenhum estabelecimento está definido para o usuário. '
                    'Selecione um estabelecimento na sessão antes de importar.')
                valido = False

            if valido:
                acordos_revisados = []
                for acordo, form in zip(acordos, formset.forms):
                    dados = form.cleaned_data
                    if not dados['incluir']:
                        continue
                    revisado = dict(acordo)
                    for campo in (
                            'cidade', 'cidade_rotulo', 'cnpj',
                            'acordo_faturamento', 'nr_contrato', 'nr_aditivo',
                            'empenho_global', 'inicio_vigencia',
                            'final_vigencia', 'dias_pagamento',
                            'valor_mensal', 'valor_diaria', 'modo_fatura',
                            'modalidade_contrato', 'descricao_internacao',
                            'tx_retencao_nf', 'vl_retencao_nf', 'clientes'):
                        revisado[campo] = dados[campo]
                    revisado['emitido_no'] = dados['dia_envio']
                    acordos_revisados.append(revisado)

                try:
                    with transaction.atomic():
                        resumo = importar(
                            acordos_revisados, request.user, estabelecimento)
                except (DatabaseError, OSError, ValidationError, ValueError) as erro:
                    logger.exception('Falha ao importar acordos de faturamento')
                    detalhe = (
                        erro.messages[0]
                        if isinstance(erro, ValidationError) else str(erro))
                    formset.forms[0].add_error(
                        None,
                        f'Não foi possível concluir a importação: {detalhe} '
                        'Nenhum dado foi gravado. Corrija e tente novamente.')
                else:
                    remover_pendencia(token, pendencia)
                    criados = len(resumo['acordos_criados'])
                    if criados:
                        messages.success(
                            request,
                            f'{criados} acordo(s) importado(s) com sucesso. '
                            f'{len(resumo["empresas_criadas"])} empresa(s), '
                            f'{len(resumo["cidades_criadas"])} cidade(s) e '
                            f'{len(resumo["clientes_criados"])} cliente(s) '
                            'criado(s).')
                    if resumo['acordos_ignorados']:
                        messages.warning(
                            request,
                            f'{len(resumo["acordos_ignorados"])} acordo(s) '
                            'não foram importados; confira os motivos.')
                        for cnpj, motivo in resumo['acordos_ignorados'][:10]:
                            messages.warning(request, f'{cnpj}: {motivo}')
                    return redirect(
                        'admin:admin_faturas_acordofaturamento_changelist')

        return renderizar_revisao(
            acordos, avisos, formset, pendencia, token)

    def duplicate_button(self, obj):
        if obj.pre_faturado:
            return format_html(
                '<a class="button" href="{}">Duplicar</a>',
                reverse('admin:duplicate_acordo_faturamento', args=[obj.pk]))
        return format_html('<span style="color:gray;">Duplicar</span>')
    duplicate_button.short_description = 'Duplicar'
    duplicate_button.allow_tags = True

    def has_delete_permission(self, request, obj=None):
        """REGRA: o acordo só se exclui SEM pré-fatura ligada a ele
        (`AcordoFaturamento.motivo_recusa_exclusao`). A recusa vira mensagem
        amigável; a checagem genérica (`obj=None`) vale a permissão `delete`."""
        if not super().has_delete_permission(request, obj):
            return False
        if obj is not None:
            motivo = obj.motivo_recusa_exclusao()
            if motivo:
                messages.error(request, motivo)
                return False
        return True

    def _impedimento_extra_exclusao(self, obj):
        """REGRA da ação em lote: a mesma do botão Excluir (no modelo)."""
        return obj.motivo_recusa_exclusao()

    def delete_queryset(self, request, queryset):
        """Só exclui os convênios SEM pré-fatura; os demais ficam com
        mensagem amigável explicando o motivo."""
        if not self.has_delete_permission(request):
            return
        excluidos = 0
        for obj in list(queryset):
            motivo = obj.motivo_recusa_exclusao()
            if motivo:
                messages.warning(request, motivo)
                continue
            super().delete_model(request, obj)
            excluidos += 1
        if excluidos:
            messages.success(
                request, f'{excluidos} convênio(s) excluído(s) com sucesso.')

    def delete_model(self, request, obj):
        if not self.has_delete_permission(request, obj):
            return
        super().delete_model(request, obj)

    def gerar_prefaturas_button(self, obj):
        if obj.pre_faturado:
            return format_html(
                '<span title="Pré-faturado" style="color:#198754;font-size:18px;'
                'font-weight:bold;">&#10003;</span>')
        return format_html(
            '<a class="button" href="{}">Pré-faturar</a>',
            reverse('admin:gerar_prefaturas', args=[obj.pk]))
    gerar_prefaturas_button.short_description = 'Pré-Fatura'
    gerar_prefaturas_button.allow_tags = True

    def duplicate_view(self, request, acordo_faturamento_id):
        original = get_object_or_404(AcordoFaturamento, pk=acordo_faturamento_id)
        novo = AcordoFaturamento.objects.get(pk=original.pk)
        novo.pk = None
        novo.nr_contrato = f"{original.nr_contrato}"
        novo.pre_faturado = False
        novo.status = 'A'
        novo.save()
        original.status = 'I'
        original.save()
        # Duplica os relacionamentos ManyToMany
        novo.cliente.set(original.cliente.all())

        messages.success(request, 'Acordo de faturamento duplicado com sucesso.')
        opts = self.model._meta
        return redirect(f'admin:{opts.app_label}_{opts.model_name}_change', novo.pk)

    def gerar_prefaturas_view(self, request, acordo_faturamento_id):
        acordo_faturamento = get_object_or_404(
            AcordoFaturamento, pk=acordo_faturamento_id)
        opts = self.model._meta

        if acordo_faturamento.pre_faturado:
            messages.error(
                request, 'Pré-faturas já foram geradas para este acordo de faturamento.')
            return redirect(f'admin:{opts.app_label}_{opts.model_name}_changelist')

        try:
            with transaction.atomic():
                quantidade = self._gerar_prefaturas_para_acordo(
                    request, acordo_faturamento)
        except ValueError as erro:
            messages.warning(request, str(erro))
            return redirect(f'admin:{opts.app_label}_{opts.model_name}_changelist')
        messages.success(
            request,
            'Pré-faturas geradas com sucesso: %d pré-fatura(s) criada(s).'
            % quantidade)
        return redirect(f'admin:{opts.app_label}_{opts.model_name}_changelist')

    def _gerar_prefaturas_para_acordo(self, request, acordo_faturamento):
        if acordo_faturamento.pre_faturado:
            return False
        start_date = acordo_faturamento.inicio_vigencia
        end_date = acordo_faturamento.final_vigencia
        dia_envio = acordo_faturamento.dia_envio
        clientes = acordo_faturamento.cliente.all()

        valor_mensal = Decimal(acordo_faturamento.valor_mensal or 0)
        valor_diaria = Decimal(acordo_faturamento.valor_diaria or 0)

        if start_date > end_date:
            raise ValueError('A vigência não contém período faturável.')

        # O número de faturas segue os meses de contrato, não a quantidade
        # de competências que caem estritamente dentro das datas de vigência.
        meses_contrato = (
            (end_date.year - start_date.year) * 12
            + end_date.month - start_date.month
            + (1 if end_date.day >= start_date.day else 0)
        )
        quantidade_faturas = max(1, meses_contrato)

        # Primeira competência cujo PERÍODO DE COBRANÇA alcança a vigência.
        # A competência de um mês cobre o período ANTERIOR (ex.: envio dia 01
        # cobre o mês anterior inteiro), então comparar só a data da
        # competência com o início da vigência não basta: vigência 01/12 com
        # dia de envio 01 gera competência 01/12, cujo período é 01/11–30/11,
        # totalmente fora da vigência — é preciso avançar para o próximo mês
        # (competência 01/01, período 01/12–31/12) para cobrir a vigência.
        primeiro_mes = start_date.replace(day=1)
        while True:
            ultimo_dia_mes = calendar.monthrange(
                primeiro_mes.year, primeiro_mes.month)[1]
            competencia_teste = date(
                primeiro_mes.year, primeiro_mes.month,
                min(dia_envio, ultimo_dia_mes))
            _, fim_periodo_teste = periodo_cobranca(
                competencia_teste, dia_envio)
            # Período já alcança a vigência OU já passou do fim do contrato
            # (não há mais mês que possa cobrir) — para o avanço.
            if fim_periodo_teste >= start_date or primeiro_mes > end_date:
                break
            if primeiro_mes.month == 12:
                primeiro_mes = date(primeiro_mes.year + 1, 1, 1)
            else:
                primeiro_mes = date(primeiro_mes.year, primeiro_mes.month + 1, 1)

        competencias = []
        mes = primeiro_mes
        for _ in range(quantidade_faturas):
            ultimo_dia = calendar.monthrange(mes.year, mes.month)[1]
            competencias.append(
                date(mes.year, mes.month, min(dia_envio, ultimo_dia)))
            if mes.month == 12:
                mes = date(mes.year + 1, 1, 1)
            else:
                mes = date(mes.year, mes.month + 1, 1)

        periodos_faturamento = []
        for competencia in competencias:
            periodo_inicio, periodo_fim = periodo_cobranca(
                competencia, dia_envio)
            periodo_inicio = max(periodo_inicio, start_date)
            periodo_fim = min(periodo_fim, end_date)
            if periodo_inicio <= periodo_fim:
                periodos_faturamento.append(
                    (competencia, periodo_inicio, periodo_fim))

        # Se sobrar vigência depois do último ciclo mensal, cria uma fatura
        # adicional proporcional no próximo dia de envio (ex.: 01/05 para
        # cobrir 01/04 a 25/04).
        if periodos_faturamento:
            ultima_competencia, _, ultimo_dia_faturado = periodos_faturamento[-1]
            periodo_residual_inicio = ultimo_dia_faturado + timedelta(days=1)
            if periodo_residual_inicio <= end_date:
                if ultima_competencia.month == 12:
                    competencia_residual_mes = date(
                        ultima_competencia.year + 1, 1, 1)
                else:
                    competencia_residual_mes = date(
                        ultima_competencia.year,
                        ultima_competencia.month + 1, 1)
                ultimo_dia_mes = calendar.monthrange(
                    competencia_residual_mes.year,
                    competencia_residual_mes.month)[1]
                competencia_residual = date(
                    competencia_residual_mes.year,
                    competencia_residual_mes.month,
                    min(dia_envio, ultimo_dia_mes),
                )
                periodos_faturamento.append((
                    competencia_residual, periodo_residual_inicio, end_date))

        if not periodos_faturamento:
            # Nada faturável: NÃO marcar o acordo como pré-faturado. Aviso ao
            # usuário explicando por que nenhuma pré-fatura foi gerada.
            raise ValueError(
                'Nenhuma pré-fatura gerada: o período de cobrança das '
                'competências (dia de envio %s) não se sobrepõe à vigência '
                '%s a %s. Ajuste o dia de envio ou a vigência do acordo.' % (
                    dia_envio,
                    start_date.strftime('%d/%m/%Y'),
                    end_date.strftime('%d/%m/%Y'),
                )
            )

        quantidade_gerada = 0
        for competencia, periodo_inicio, periodo_fim in periodos_faturamento:
            dias_cobrados = max(0, (periodo_fim - periodo_inicio).days + 1)
            periodo_padrao_inicio, periodo_padrao_fim = periodo_cobranca(
                competencia, dia_envio)
            periodo_parcial = (
                periodo_inicio > periodo_padrao_inicio
                or periodo_fim < periodo_padrao_fim
            )

            if valor_diaria:
                valor_bruto_por_cliente = valor_diaria * dias_cobrados
            elif periodo_parcial:
                valor_bruto_por_cliente = (
                    valor_mensal / Decimal('30')
                    * Decimal(dias_cobrados)
                ).quantize(Decimal('0.01'))
            else:
                valor_bruto_por_cliente = valor_mensal
            # A pré-fatura guarda sempre o bruto proporcional/integral.
            if not clientes.exists():
                raise ValueError(
                    'Nenhuma pré-fatura gerada: o acordo de faturamento não '
                    'tem cliente(s) vinculado(s). Vincule ao menos um cliente '
                    'antes de pré-faturar.'
                )

            if acordo_faturamento.modo_fatura == 'CO':
                total_bruto = valor_bruto_por_cliente * clientes.count()
                cliente_names = "; ".join(
                    [cliente.nome for cliente in clientes])

                pre_fatura = PreFatura(
                    estabelecimento=acordo_faturamento.estabelecimento,
                    dt_registro=timezone.now(),
                    us_registro=request.user,
                    status='A',
                    acordo_faturamento=acordo_faturamento,
                    cliente=cliente_names,
                    nr_contrato=acordo_faturamento.nr_contrato,
                    nr_aditivo=acordo_faturamento.nr_aditivo,
                    empenho=acordo_faturamento.empenho_global,
                    dia_envio=acordo_faturamento.dia_envio,
                    dias_pagamento=acordo_faturamento.dias_pagamento,
                    competencia=competencia,
                    pagador_pj=acordo_faturamento.pagador_pj,
                    pagador_pf=acordo_faturamento.pagador_pf,
                    valor=total_bruto,
                    dt_vencimento=competencia +
                    timedelta(days=acordo_faturamento.dias_pagamento)
                )
                pre_fatura.save()
                quantidade_gerada += 1
            else:
                for cliente in clientes:
                    pre_fatura = PreFatura(
                        estabelecimento=acordo_faturamento.estabelecimento,
                        dt_registro=timezone.now(),
                        us_registro=request.user,
                        status='A',
                        acordo_faturamento=acordo_faturamento,
                        cliente=cliente.nome,
                        nr_contrato=acordo_faturamento.nr_contrato,
                        nr_aditivo=acordo_faturamento.nr_aditivo,
                        empenho=acordo_faturamento.empenho_global,
                        dia_envio=acordo_faturamento.dia_envio,
                        dias_pagamento=acordo_faturamento.dias_pagamento,
                        competencia=competencia,
                        pagador_pj=acordo_faturamento.pagador_pj,
                        pagador_pf=acordo_faturamento.pagador_pf,
                        valor=valor_bruto_por_cliente,
                        dt_vencimento=competencia +
                        timedelta(days=acordo_faturamento.dias_pagamento)
                    )
                    pre_fatura.save()
                    quantidade_gerada += 1

        # Só marca como pré-faturado quando PELO MENOS uma pré-fatura foi
        # gerada; caso contrário o botão "Pré-faturar" continua disponível.
        if quantidade_gerada <= 0:
            raise ValueError(
                'Nenhuma pré-fatura foi gerada para este acordo. Verifique o '
                'dia de envio, a vigência e os clientes vinculados; o acordo '
                'não foi marcado como pré-faturado.'
            )

        acordo_faturamento.pre_faturado = True
        acordo_faturamento.save()
        return quantidade_gerada


class SaldoFilter(admin.SimpleListFilter):
    title = _('Saldo')
    parameter_name = 'saldo'

    def lookups(self, request, model_admin):
        return (
            ('positive', _('Saldo positivo')),
            ('negative', _('Saldo negativo')),
            ('zero', _('Saldo zero')),
            ('all', _('Todos')),  # Adiciona opção para exibir todos
        )

    def queryset(self, request, queryset):
        value = self.value()
        if value == 'positive':
            return queryset.filter(valor_saldo__gt=0)
        if value == 'negative':
            return queryset.filter(valor_saldo__lt=0)
        if value == 'zero':
            return queryset.filter(valor_saldo=0)
        return queryset


class FaturadoStatusFilter(admin.SimpleListFilter):
    title = 'Faturamento'
    parameter_name = 'faturado_status'

    def lookups(self, request, model_admin):
        return (('sim', 'Faturadas'), ('nao', 'Não faturadas'))

    def queryset(self, request, queryset):
        if self.value() == 'sim':
            return queryset.filter(faturado=True)
        if self.value() == 'nao':
            return queryset.filter(faturado=False)
        return queryset
class ArquivoNotaFiscalFilter(admin.SimpleListFilter):
    title = 'Anexo NF'
    parameter_name = 'anexo_nf_status'

    def lookups(self, request, model_admin):
        return (('com', 'Com anexo'), ('sem', 'Sem anexo'))

    def queryset(self, request, queryset):
        if self.value() == 'com':
            return queryset.exclude(anexo_nf__isnull=True).exclude(anexo_nf='')
        if self.value() == 'sem':
            from django.db.models import Q
            return queryset.filter(Q(anexo_nf__isnull=True) | Q(anexo_nf=''))
        return queryset
class NotaFiscalFilter(admin.SimpleListFilter):
    title = 'Nota Fiscal'
    parameter_name = 'nota_fiscal_status'

    def lookups(self, request, model_admin):
        return (('com', 'Com NF'), ('sem', 'Sem NF'))

    def queryset(self, request, queryset):
        from django.db.models import Q
        if self.value() == 'com':
            return queryset.exclude(nr_nota_fiscal__isnull=True).exclude(
                nr_nota_fiscal__in=('', 'N/A'))
        if self.value() == 'sem':
            return queryset.filter(
                Q(nr_nota_fiscal__isnull=True)
                | Q(nr_nota_fiscal__in=('', 'N/A'))
            )
        return queryset


class BaixaFaturaInline(admin.TabularInline):
    """Baixas (recebimentos) da fatura, dentro do formulário da FATURA.

    Uma fatura tem VÁRIAS baixas: aqui o usuário registra/edita os
    recebimentos parciais sem sair da tela da fatura. O `fatura_baixada`
    (M2M) não aparece no inline: é justamente o vínculo com a fatura aberta,
    fixado pelo `save_formset` de quem hospeda o inline.
    """

    model = BaixaFatura
    form = BaixaFaturaForm
    # A baixa tem MAIS DE UM vínculo com Fatura (parent link `fatura_ptr` +
    # o M2M `fatura_baixada`): sem dizer qual, o formset não sabe a FK.
    fk_name = 'fatura_ptr'
    extra = 0
    can_delete = True
    show_change_link = True
    fields = ('valor_baixa', 'dt_recebimento', 'transacao_financeira',
              'competencia_bancaria', 'observacao')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'transacao_financeira', 'competencia_bancaria')

    def get_formset(self, request, obj=None, **kwargs):
        """O form do inline conhece a fatura (cópia herdada/telas)."""
        base = super().get_formset(request, obj, **kwargs)
        FormOriginal = base.form

        # O queryset do formset filtra pelo parent link (`fatura_ptr`) — mas
        # cada baixa tem o PRÓPRIO retrato (linha pai criada no save), então
        # as baixas da fatura aberta NÃO estão lá. O vínculo real é o M2M
        # `fatura_baixada`: filtra por ele (e o `fk_name` continua o
        # `fatura_ptr`, que é o que o formset usa para ligar novas linhas).
        class FormSetComM2M(base):
            def get_queryset(self):
                if self.instance is not None and self.instance.pk:
                    # SUBSTITUI o queryset (não acrescenta filtro): o base
                    # já vem com `fatura_ptr = fatura aberta` — mas cada baixa
                    # tem o PRÓPRIO retrato (linha pai criada no save), então
                    # nenhuma baixa tem esse parent link e o filtro do base
                    # devolveria sempre vazio. O vínculo real é o M2M.
                    return BaixaFatura.objects.filter(
                        fatura_baixada__in=[self.instance.pk]
                    ).order_by('-dt_recebimento')
                return super().get_queryset()

            def add_fields(self, form, index):
                # O fk (`fatura_ptr`) É a pk da baixa: o Django já trata este
                # caso (`self._pk_field == self.fk` → InlineForeignKeyField
                # pk_field=True). Só que o `initial` dele é a pk da INSTÂNCIA
                # DO FORMSET (a fatura aberta) — e aqui cada baixa tem o
                # PRÓPRIO retrato (pk diferente). Corrige por linha: o valor
                # hidden tem de ser a pk DA BAIXA (que é o fatura_ptr dela).
                super().add_fields(form, index)
                campo = form.fields.get('fatura_ptr')
                if campo is not None:
                    # O fk (`fatura_ptr`) É a pk da baixa — e cada baixa tem o
                    # PRÓPRIO retrato. O campo precisa EXISTIR (o
                    # `_construct_form` do base o exige), mas como
                    # IntegerField opcional: o `construct_instance` IGNORA
                    # (o campo do modelo é auto_created, editable=False) e o
                    # `InlineForeignKeyField` (que validaria contra a fatura
                    # aberta) sai. O valor real vai no hidden `pk_linha`,
                    # usado pelo `_construct_form` abaixo.
                    from django import forms as _forms
                    form.fields['fatura_ptr'] = _forms.IntegerField(
                        required=False, widget=_forms.HiddenInput)
                    form.fields['pk_linha'] = _forms.IntegerField(
                        required=False, widget=_forms.HiddenInput)
                    if form.instance is not None and form.instance.pk:
                        form.fields['pk_linha'].initial = form.instance.pk

            def _construct_form(self, i, **kwargs):
                form = super()._construct_form(i, **kwargs)
                # Reaponta a instância do form para a baixa REAL da linha (a
                # pk vem do hidden `pk_linha` no POST; no GET, do queryset).
                pk_linha = None
                if form.is_bound:
                    try:
                        pk_linha = int(form.data.get(
                            form.add_prefix('pk_linha')) or 0)
                    except (TypeError, ValueError):
                        pk_linha = None
                else:
                    pk_linha = form.instance.pk
                if pk_linha and pk_linha != form.instance.pk:
                    obj = BaixaFatura.objects.filter(pk=pk_linha).first()
                    if obj is not None:
                        form.instance = obj
                return form

        FormSetComM2M.__name__ = base.__name__
        FormSetComM2M.__qualname__ = base.__qualname__
        base = FormSetComM2M

        class FormComFatura(FormOriginal):
            def __init__(self, *args, **form_kwargs):
                if obj is not None:
                    form_kwargs.setdefault('fatura_origem', obj)
                super().__init__(*args, **form_kwargs)

        FormComFatura.__name__ = FormOriginal.__name__
        FormComFatura.__qualname__ = FormOriginal.__qualname__
        base.form = FormComFatura
        return base


class FaturaAdmin(BotaoExcluirLinhaMixin, EdicaoComRegrasMixin, ExclusaoEmLoteComRegrasMixin, AdminEstabelecimentoPadraoMixin, FaturasDashboardMixin, Select2AdminModelAdminMixin, ExportToXLSWithAttachmentsMixin, admin.ModelAdmin):
    export_xls_attachment_fields = ('anexo_nf',)
    dashboard_competencia_field = 'competencia'
    dashboard_vencimento_field = 'dt_vencimento'
    dashboard_valor_field = 'valor_fatura'
    dashboard_saldo_field = 'valor_saldo'
    dashboard_enable_faturado_shortcuts = False
    # `faturado` deixa de ser editado pelo checkbox da linha: é o botão
    # "Finalizar fatura", que faz POST na própria fatura (ver
    # `finalizar_fatura_view`). O checkbox continua disponível para a ação
    # em lote "Finalizar faturas selecionadas".
    selecao_desabilitada = False
    # Filtros da changelist em que o botão "Finalizar fatura" aparece: pares
    # (parâmetro, valor). Fora deles (ex.: "Fatura Finalizada") a linha só
    # exibe o check — finalizar não faz sentido e o botão faria a linha
    # desaparecer do recorte. Vazio = botão em todas as linhas abertas.
    # (O botão fica sempre visível na fatura ABERTA, em qualquer recorte: o
    # ✓ só aparece quando a fatura está de fato finalizada.)
    finalizar_fatura_apenas_com_filtro = ()

    def get_top_filter_presets(self, request):
        # Presets de competência e vencimento iguais aos da pré-fatura.
        return PreFaturaAdmin.get_top_filter_presets(self, request)

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                '<path:object_id>/finalizar/',
                self.admin_site.admin_view(self.finalizar_fatura_view),
                name='admin_faturas_fatura_finalizar',
            ),
            # GESTÃO DE BAIXAS em modal: listar/criar/excluir por fatura.
            path(
                '<path:object_id>/baixas/',
                self.admin_site.admin_view(self.baixas_da_fatura_view),
                name='admin_faturas_fatura_baixas',
            ),
            path(
                '<path:object_id>/anexo-nf/',
                self.admin_site.admin_view(self.anexo_nf_view),
                name='admin_faturas_fatura_anexo_nf',
            ),
        ]
        return custom_urls + urls

    def anexo_nf_view(self, request, object_id):
        from django.template.response import TemplateResponse

        from dominios.breadcrumbs import breadcrumbs_context

        fatura = get_object_or_404(self.get_queryset(request), pk=object_id)
        if not self.has_change_permission(request, fatura):
            messages.error(
                request, 'Você não tem permissão para anexar arquivos a esta '
                'fatura.')
            return redirect('admin:admin_faturas_fatura_changelist')
        if fatura.anexo_nf:
            messages.warning(
                request, 'Esta fatura já tem uma Nota Fiscal anexada. O '
                'arquivo existente não foi alterado.')
            return redirect('admin:admin_faturas_fatura_changelist')

        form = FaturaAnexoUploadForm(
            request.POST or None, request.FILES or None)
        if request.method == 'POST' and form.is_valid():
            try:
                with transaction.atomic():
                    arquivo = form.cleaned_data['arquivo']
                    fatura.anexo_nf.save(arquivo.name, arquivo, save=False)
                    nome_arquivo = fatura.anexo_nf.name
                    fatura.us_atualizacao = request.user
                    fatura.dt_atualizacao = timezone.now()
                    fatura.save(update_fields=[
                        'anexo_nf', 'us_atualizacao', 'dt_atualizacao'])
            except (OSError, ValidationError, IntegrityError, ValueError):
                nome_arquivo = getattr(fatura.anexo_nf, 'name', '')
                if nome_arquivo:
                    try:
                        fatura.anexo_nf.storage.delete(nome_arquivo)
                    except OSError:
                        logger.exception(
                            'Falha ao remover anexo após salvar fatura %s',
                            fatura.pk)
                fatura.refresh_from_db()
                form.add_error(
                    None, 'Não foi possível salvar a Nota Fiscal. Confira o '
                    'arquivo e tente novamente.')
                logger.exception(
                    'Falha ao anexar Nota Fiscal à fatura %s', fatura.pk)
            else:
                messages.success(
                    request, f'Nota Fiscal anexada à fatura {fatura.pk}.')
                return redirect('admin:admin_faturas_fatura_changelist')

        contexto = dict(self.admin_site.each_context(request))
        contexto.update(breadcrumbs_context(
            self.admin_site, request, self.model._meta.app_label,
            modelo_nome='Anexar Nota Fiscal',
            modelo_url=reverse(
                'admin:admin_faturas_fatura_changelist')))
        contexto.update({
            'title': 'Anexar Nota Fiscal',
            'opts': self.model._meta,
            'fatura': fatura,
            'form': form,
        })
        return TemplateResponse(
            request, 'admin_faturas/anexar_arquivo.html', contexto)

    # ------------------------------------------------------------------
    # GESTÃO DE BAIXAS (modal na tela da fatura)
    # ------------------------------------------------------------------
    def _resumo_baixas(self, fatura):
        """Valores do resumo (sempre recalculados do banco)."""
        from django.db.models import Sum
        # Saldo SEMPRE lido do banco: o objeto em memória pode estar com o
        # valor de antes da operação (ex.: uma baixa acabou de ser lançada).
        fatura = Fatura.objects.get(pk=fatura.pk)
        agregado = fatura.baixas_registradas().aggregate(
            s=Sum('valor_baixa'), ad=Sum('valor_adicional'))
        recebido = agregado['s'] or 0
        adicional = agregado['ad'] or 0
        valor_fatura = fatura.valor_fatura or 0
        saldo = fatura.valor_saldo
        if saldo is None:
            saldo = valor_fatura - recebido
        return {
            'valor_fatura': valor_fatura,
            'soma_baixas': recebido,
            'valor_adicional': adicional,
            'saldo': saldo,
            'qtd': fatura.baixas_registradas().count(),
        }

    def baixas_da_fatura_view(self, request, object_id):
        """Modal de gestão das baixas de UMA fatura.

        GET  → tabela das baixas + resumo (valor da fatura, soma das baixas,
                saldo) e o formulário para lançar uma nova baixa.
        POST → lança (`acao=lancar`) ou exclui (`acao=excluir`) uma baixa,
                recusando pelas MESMAS regras da tela de exclusão.

        REGRA: só existe baixa de fatura FINALIZADA (`faturado=True`) — a
        fatura aberta ainda não é conta a receber. A recusa vira mensagem.
        """
        from urllib.parse import unquote
        from django.db import transaction
        from django.template.response import TemplateResponse

        fatura = get_object_or_404(
            Fatura, pk=unquote(str(object_id)))

        if not fatura.faturado:
            messages.warning(
                request,
                f'A fatura {fatura.pk} está ABERTA e ainda não pode receber '
                'baixas. Finalize a fatura primeiro (botão “Finalizar '
                'fatura”) e depois lance a baixa.')
            return redirect(
                reverse('admin:admin_faturas_fatura_changelist'))

        if request.method == 'POST':
            acao = request.POST.get('acao') or 'lancar'
            if acao == 'excluir':
                baixa = BaixaFatura.objects.filter(
                    pk=request.POST.get('baixa_id')).first()
                if baixa is None:
                    messages.warning(request, 'Baixa não encontrada.')
                else:
                    motivo = baixa.motivo_recusa_exclusao()
                    if motivo:
                        messages.error(request, motivo)
                    else:
                        pk = baixa.pk
                        try:
                            motivo = baixa.excluir_com_movimento()
                        except Exception as erro:
                            motivo = f'falha ao excluir ({erro})'
                        if motivo:
                            messages.error(request, motivo)
                        else:
                            messages.success(
                                request,
                                f'Baixa {pk} excluída e o valor devolvido ao '
                                'saldo da fatura.')
            else:
                form = self._form_nova_baixa(request, fatura)
                if form.is_valid():
                    try:
                        with transaction.atomic():
                            obj = form.save(commit=False)
                            object.__setattr__(
                                obj, 'fatura_baixada_ids', [fatura.pk])
                            obj.estabelecimento_baixa = fatura.estabelecimento
                            obj.us_registro_baixa = request.user
                            obj.status = 'A'
                            obj.save()
                        messages.success(
                            request,
                            f'Baixa registrada: {obj.valor_baixa}. Saldo '
                            'atualizado.')
                    except ValidationError as erro:
                        form.add_error(None, erro.messages)
                    except Exception as erro:
                        form.add_error(None, f'Não foi possível salvar: {erro}')

        contexto = dict(self.admin_site.each_context(request))
        contexto.update({
            'title': 'Baixas da fatura',
            'fatura': fatura,
            'baixas': fatura.baixas_registradas().order_by(
                '-dt_recebimento', '-pk'),
            'resumo': self._resumo_baixas(fatura),
            'form_baixa': self._form_nova_baixa(request, fatura),
            'opts': self.model._meta,
            'model_admin': self,
        })
        return TemplateResponse(
            request, 'admin_faturas/baixas_da_fatura.html', contexto)

    def _form_nova_baixa(self, request, fatura):
        """Form de lançamento (valores do POST quando houver)."""
        dados = request.POST if request.method == 'POST' and \
            (request.POST.get('acao') or 'lancar') == 'lancar' else None
        form = BaixaFaturaForm(dados or None, fatura_origem=fatura)
        form.fields['fatura_baixada'].required = False
        # Recortes (transação bancária / competência aberta).
        form.fields['transacao_financeira'].queryset = (
            TransacaoFinanceira.objects.filter(
                tipo='entrada', movimento='banco', status='A'))
        form.fields['competencia_bancaria'].queryset = (
            CompetenciaBancaria.objects.filter(
                dt_fechamento_competencia__isnull=True, status='A'))
        return form

    def baixas_button(self, obj):
        """Botão do modal de baixas — só em fatura FINALIZADA.

        Fatura ABERTA ainda não é conta a receber: o botão saí CINZA com a
        razão no `title` (o servidor também recusa, ver `baixas_da_fatura_view`).
        """
        if not obj.faturado:
            return format_html(
                '<span title="A fatura está ABERTA: finalize a fatura antes '
                'de lançar baixas." style="color:#9ca3af; '
                'cursor:not-allowed;">Baixas</span>')
        url = reverse('admin:admin_faturas_fatura_baixas', args=[obj.pk])
        qtd = obj.baixas_registradas().count()
        return format_html(
            '<button type="button" class="button js-baixas-modal" '
            'data-url="{}">Baixas ({})</button>', url, qtd)
    baixas_button.short_description = 'Baixas'
    baixas_button.allow_tags = True
    def finalizar_fatura_view(self, request, object_id):
        """Alterna SOMENTE o campo `faturado` da fatura clicada.

        Os demais campos não são tocados (nada de serialize de formset, logo
        as outras linhas e seus ids ficam como estão) e os filtros da
        listagem voltam pela `return_to`.
        """
        if request.method != 'POST':
            return HttpResponseRedirect(
                reverse('admin:admin_faturas_fatura_changelist'))

        fatura = get_object_or_404(Fatura, pk=object_id)
        # REABRIR uma fatura COM BAIXA é recusado: desfaria o recebimento
        # sem devolver o valor ao saldo. Primeiro se exclui a baixa.
        if fatura.faturado and fatura.baixas_registradas().exists():
            messages.error(
                request,
                f'A fatura {fatura.pk} tem baixa registrada e não pode ser '
                'reaberta. Exclua primeiro a BAIXA, em “4. Baixa de Faturas” '
                '(o valor volta ao saldo), e depois reabra.')
            return_to = request.POST.get('return_to', '')
            if not url_has_allowed_host_and_scheme(
                    return_to, allowed_hosts={request.get_host()},
                    require_https=request.is_secure()):
                return_to = reverse('admin:admin_faturas_fatura_changelist')
            return redirect(return_to)

        fatura.faturado = not fatura.faturado
        fatura.us_atualizacao = request.user
        fatura.dt_atualizacao = timezone.now()
        fatura.save(update_fields=['faturado', 'us_atualizacao',
                                   'dt_atualizacao'])
        estado = 'faturada' if fatura.faturado else 'reaberta'
        messages.success(
            request, f'Fatura {fatura.pk} marcada como {estado}.')

        return_to = request.POST.get('return_to', '')
        if not url_has_allowed_host_and_scheme(
                return_to, allowed_hosts={request.get_host()},
                require_https=request.is_secure()):
            return_to = reverse('admin:admin_faturas_fatura_changelist')
        return redirect(return_to)

    def filtro_fatura_aberta_ativo(self, request):
        """A listagem está recortada em "Fatura Aberta" (faturado="nao")?"""
        return (request.GET.get('faturado_status') == 'nao'
                or request.GET.get('faturado__exact') == 'False')

    def botao_finalizar_visivel(self, request):
        """Aplica `finalizar_fatura_apenas_com_filtro` à listagem atual."""
        exigidos = self.finalizar_fatura_apenas_com_filtro
        if not exigidos:
            return True
        if self.filtro_fatura_aberta_ativo(request):
            return True
        return any(request.GET.get(chave) == valor for chave, valor in exigidos)

    def finalizar_fatura_button(self, obj):
        """Botão da FATURA: ABERTA mostra "Finalizar fatura"; FINALIZADA
        mostra "Reabrir" — mas só se NÃO houver baixa registrada (a
        reabertura desfaria o recebimento)."""
        request = self._current_request
        if obj.faturado:
            com_baixa = obj.baixas_registradas().exists()
            if com_baixa:
                return format_html(
                    '<span title="Fatura FINALIZADA com baixa registrada. '
                    'Exclua primeiro a BAIXA (em “4. Baixa de Faturas”) e '
                    'depois reabra." style="color:#9ca3af; font-weight:bold;'
                    '">&#128274; Finalizada</span>')
            url = reverse(
                'admin:admin_faturas_fatura_finalizar', args=[obj.pk])
            csrf_token = get_token(request)
            return format_html(
                '<button type="button" class="button js-faturar-prefatura" '
                'data-url="{}" data-csrf="{}" title="Fatura finalizada — '
                'clique para REABRIR e editar">'
                '<span style="color:#198754;font-weight:bold;">&#10003;</span>'
                ' Reabrir</button>', url, csrf_token)
        url = reverse('admin:admin_faturas_fatura_finalizar', args=[obj.pk])
        csrf_token = get_token(request)
        # Os filtros da listagem seguem na query string do POST (ver o script
        # de change_list_results_editavel.html), então a linha volta no mesmo
        # recorte e o Django preserva todos os filtros aplicados.
        return format_html(
            '<button type="button" class="button js-faturar-prefatura" '
            'data-url="{}" data-csrf="{}">Finalizar fatura</button>',
            url, csrf_token)
    finalizar_fatura_button.short_description = 'Finalizar / Reabrir'
    finalizar_fatura_button.allow_tags = True
    def changelist_view(self, request, extra_context=None):
        self._current_request = request
        # Edição em linha de linhas TRAVADAS pelo fluxo: recusa com mensagem.
        if request.method == 'POST' and '_save' in request.POST:
            self._recusar_edicoes_em_linha(request)
        return super().changelist_view(request, extra_context=extra_context)

    def get_list_display(self, request):
        self._current_request = request
        return super().get_list_display(request)

    # Listagem editável com TODAS as colunas do list_display (ver
    # admin_faturas/changelist_editavel.py).
    def get_changelist(self, request, **kwargs):
        from .changelist_editavel import ChangeListEditavel
        return ChangeListEditavel

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        valor = (request.GET.get('acordo_faturamento_pagador')
                 or request.GET.get('AcordoFaturamento_pagador'))
        if valor:
            from .dashboard import filtrar_por_acordo_pagador
            queryset = filtrar_por_acordo_pagador(queryset, valor)
        return queryset

    actions = ['export_as_xls', 'finalizar_faturas_em_lote',
               'abrir_faturas_em_lote',
               'excluir_selecionados']

    @admin.action(description='Finalizar faturas selecionadas')
    def finalizar_faturas_em_lote(self, request, queryset):
        """Marca `faturado=True` apenas nas faturas selecionadas.

        As já faturadas são ignoradas e cada linha é atualizada em sua própria
        transação, então uma falha não desfaz as demais. Só o campo `faturado`
        (e a auditoria) é gravado.
        """
        agora = timezone.now()
        finalizadas = 0
        ja_faturadas = 0
        erros = 0
        for fatura in queryset:
            if fatura.faturado:
                ja_faturadas += 1
                continue
            try:
                with transaction.atomic():
                    fatura.faturado = True
                    fatura.us_atualizacao = request.user
                    fatura.dt_atualizacao = agora
                    fatura.save(update_fields=[
                        'faturado', 'us_atualizacao', 'dt_atualizacao',
                    ])
                finalizadas += 1
            except Exception:
                erros += 1
        if finalizadas:
            self.message_user(
                request, f'{finalizadas} fatura(s) finalizada(s) com sucesso.',
                level=messages.SUCCESS)
        if ja_faturadas:
            self.message_user(
                request, f'{ja_faturadas} fatura(s) já estavam finalizadas; '
                'foram ignoradas.', level=messages.WARNING)
        if erros:
            self.message_user(
                request, f'Falha ao finalizar {erros} fatura(s). '
                'As outras selecionadas foram processadas normalmente.',
                level=messages.ERROR)

    @admin.action(description='Abrir faturas selecionadas (reabrir para edição)')
    def abrir_faturas_em_lote(self, request, queryset):
        """DESFECHA (`faturado=False`) as faturas selecionadas.

        A fatura FINALIZADA não pode ser editada nem excluída — a única forma
        de voltar é reabri-la. Mas a reabertura é o desfazer do RECEBIMENTO:
        por isso **fatura com baixa não pode ser reaberta** (primeiro se
        excluem as baixas, em “4. Baixa de Faturas”, cada uma devolvendo o
        valor ao saldo).

        As já abertas são ignoradas e cada linha é atualizada em sua própria
        transação. Só o campo `faturado` (e a auditoria) é gravado.
        """
        agora = timezone.now()
        abertas = 0
        ja_abertas = 0
        com_baixa = 0
        erros = 0
        for fatura in queryset:
            if not fatura.faturado:
                ja_abertas += 1
                continue
            if fatura.baixas_registradas().exists():
                com_baixa += 1
                continue
            try:
                with transaction.atomic():
                    fatura.faturado = False
                    fatura.us_atualizacao = request.user
                    fatura.dt_atualizacao = agora
                    fatura.save(update_fields=[
                        'faturado', 'us_atualizacao', 'dt_atualizacao',
                    ])
                abertas += 1
            except Exception:
                erros += 1
        if abertas:
            self.message_user(
                request,
                f'{abertas} fatura(s) reaberta(s) para edição.',
                level=messages.SUCCESS)
        if com_baixa:
            self.message_user(
                request,
                f'{com_baixa} fatura(s) NÃO foram reabertas: têm baixa '
                'registrada. Exclua primeiro a BAIXA, em “4. Baixa de '
                'Faturas” (o valor volta ao saldo), e depois reabra.',
                level=messages.WARNING)
        if ja_abertas:
            self.message_user(
                request, f'{ja_abertas} fatura(s) já estavam abertas; '
                'foram ignoradas.', level=messages.WARNING)
        if erros:
            self.message_user(
                request, f'Falha ao reabrir {erros} fatura(s). '
                'As outras selecionadas foram processadas normalmente.',
                level=messages.ERROR)

    readonly_fields = ['us_registro', 'dt_registro',
                       'us_atualizacao', 'dt_atualizacao', 'pre_faturado',
                       'faturado']

    # As baixas são geridas em MODAL (botão "Baixas" na linha e na tela da
    # fatura) — ver `baixas_da_fatura_view`. Sem inline: o `fk_name`/M2M não
    # fecha no formulário e a tela ficava sem as baixas.
    inlines = []

    def save_formset(self, request, form, formset, change):
        """Amarra cada baixa do inline à fatura que está sendo editada."""
        instancias = formset.save(commit=False)
        for instancia in instancias:
            if isinstance(instancia, BaixaFatura):
                if instancia._state.adding:
                    instancia.us_registro_baixa = request.user
                    instancia.status = 'A'
                    # O `save_new` do formset apontou o parent link para a
                    # fatura aberta (`fatura_ptr_id = 102`): como a pk da
                    # baixa É o parent link, gravar faria UPDATE da baixa
                    # herdada de mesma pk. Zera: o `save()` do modelo cria o
                    # retrato próprio.
                    instancia.fatura_ptr_id = None
                    instancia.pk = None
                else:
                    instancia.us_atualizacao_baixa = request.user
                instancia.fatura = form.instance
                # Baixa NOVA: a cópia herdada (NOT NULL) é preenchida a partir
                # da fatura aberta, no save() do modelo.
                instancia._herdados_congelados = not instancia._state.adding
                instancia.save()
                # Garante o vínculo M2M com a fatura aberta.
                if instancia.pk_fatura_baixada() != form.instance.pk:
                    instancia.fatura_baixada.set([form.instance])
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()

    list_display_links = ('id',)

    search_fields = ('cliente__nome', 'id')

    form = FaturaForm

    def get_pagador(self, obj):
        if obj.pagador_pj:
            return obj.pagador_pj.empresa
        if obj.pagador_pf:
            return obj.pagador_pf.nome
        return "-"
    get_pagador.short_description = "Pagador"

    # ORDEM: id → botões personalizados → dados.
    list_display = ['id', 'finalizar_fatura_button', 'baixas_button',
                    'excluir_linha', 'get_pagador', 'cliente',
                    'periodo_tratamento', 'competencia', 'dia_envio',
                    'dt_vencimento', 'valor', 'valor_fatura', 'valor_saldo',
                    'dt_liquidacao', 'descricao', 'nr_nota_fiscal',
                    'anexo_nf_link', 'estabelecimento', 'status']
    list_editable_sempre = ['valor_fatura', 'descricao', 'nr_nota_fiscal',
                            'status']
    list_editable = list_editable_sempre

    def anexo_nf_link(self, obj):
        if obj.anexo_nf:
            try:
                return format_html(
                    '<a href="{}" target="_blank" rel="noopener noreferrer">'
                    'Ver NF</a>',
                    obj.anexo_nf.url)
            except Exception:
                return format_html(
                    '<span title="Arquivo indisponível no armazenamento">Ver NF</span>')
        url = reverse(
            'admin:admin_faturas_fatura_anexo_nf', args=[obj.pk])
        return format_html('<a href="{}">Anexar NF</a>', url)
    anexo_nf_link.short_description = 'Anexo NF'

    def get_linhas_nao_editaveis(self, request):
        """Faturas TRAVADAS na listagem: só texto, sem edição em linha.

        Trava quando (mesma régua da tela de alteração/exclusão):
        - está FINALIZADA (`faturado=True`) — só pode ser desfechada pelo
          botão "Finalizar fatura" e depois editada/excluída; ou
        - já tem BAIXA registrada (`motivo_recusa_edicao` da fatura).
        """
        from admin_faturas.models import BaixaFatura as _BF
        pks = set(Fatura.objects.filter(
            faturado=True).values_list('pk', flat=True))
        pks.update(_BF.objects.filter(
            fatura_baixada__isnull=False).values_list(
            'fatura_baixada__pk', flat=True))
        return {str(pk) for pk in pks}
    search_fields = ['pagador_pj__empresa', 'pagador_pf__nome',
                     'nr_contrato', 'nr_aditivo', 'descricao', 'nr_nota_fiscal']
    list_filter = [AcordoFaturamentoPagadorFilter, FaturadoStatusFilter,
                   NotaFiscalFilter, ArquivoNotaFiscalFilter,
                   SaldoFilter, StatusFilterAdminMixin,
                   EstabelecimentoFilterAdminMixin,
                   'cliente', 'dia_envio', CustomDateFilter]
    ordering = ['competencia', 'cliente',
                'nr_contrato', 'nr_aditivo', 'valor', 'dia_envio', 'faturado', 'id']
    list_per_page = 99

    # ------------------------------------------------------------------
    # DASHBOARD DE FATURAS
    # ------------------------------------------------------------------
    def get_dashboard_kpis(self, request, queryset):
        from django.db.models import Sum
        hoje = timezone.localdate()
        total = queryset.aggregate(t=Sum('valor_fatura'))['t'] or 0
        saldo = queryset.aggregate(t=Sum('valor_saldo'))['t'] or 0
        recebido = total - saldo
        em_aberto = queryset.filter(valor_saldo__gt=0).aggregate(
            t=Sum('valor_saldo'))['t'] or 0
        vencidas = queryset.filter(
            valor_saldo__gt=0, dt_vencimento__lt=hoje).aggregate(
            t=Sum('valor_saldo'))['t'] or 0

        return [
            {
                'title': 'Faturas',
                'value': _qtd(queryset.count()),
                'subtitle': f"{_qtd(queryset.filter(faturado=True).count())} faturadas",
                'color_class': 'kpi-blue',
                'icon': 'fa-file-invoice',
            },
            {
                'title': 'Valor das Faturas',
                'value': _money(total),
                'subtitle': 'Soma do valor das faturas',
                'color_class': 'kpi-teal',
                'icon': 'fa-money-bill-wave',
            },
            {
                'title': 'Recebido',
                'value': _money(recebido),
                'subtitle': 'Faturado menos saldo em aberto',
                'color_class': 'kpi-green',
                'icon': 'fa-circle-check',
            },
            {
                'title': 'Total Saldo em Aberto',
                'value': _money(em_aberto),
                'subtitle': f"{_qtd(queryset.filter(valor_saldo__gt=0).count())} com saldo",
                'color_class': 'kpi-orange',
                'icon': 'fa-sack-dollar',
            },
            {
                'title': 'Saldo Vencido em Aberto',
                'value': _money(vencidas),
                'subtitle': f'Vencimento anterior a {hoje:%d/%m/%Y}',
                'color_class': 'kpi-red',
                'icon': 'fa-triangle-exclamation',
            },
        ]

    def get_top_extra_filters(self, request):
        faturado = request.GET.get('faturado_status')
        nf_status = request.GET.get('nota_fiscal_status')
        anexo_status = request.GET.get('anexo_nf_status')
        filtros = [
            self.filtro_todos_status(request, (
                'status', 'faturado_status', 'faturado',
                'nota_fiscal_status', 'anexo_nf_status', 'saldo',
                'valor_saldo__gt', 'valor_saldo__lte')),
            {
                'label': 'Fatura Finalizada',
                'url': self._url_com(request, faturado_status='sim'),
                'active': faturado == 'sim',
                'icon': '🧾',
            },
            {
                'label': 'Fatura Aberta',
                'url': self._url_com(request, faturado_status='nao'),
                'active': faturado == 'nao',
                'icon': '➕',
            },
        ]
        filtros += [
            {
                'label': 'Com NF',
                'url': self._url_com(request, nota_fiscal_status='com'),
                'active': nf_status == 'com',
                'icon': '📄',
            },
            {
                'label': 'Sem NF',
                'url': self._url_com(request, nota_fiscal_status='sem'),
                'active': nf_status == 'sem',
                'icon': '📄',
            },
            {
                'label': 'Com anexo',
                'url': self._url_com(request, anexo_nf_status='com'),
                'active': anexo_status == 'com',
                'icon': '📎',
            },
            {
                'label': 'Sem anexo',
                'url': self._url_com(request, anexo_nf_status='sem'),
                'active': anexo_status == 'sem',
                'icon': '📎',
            },
        ]
        return filtros
    top_extra_filter_label = 'Faturamento, NF & Anexo'

    def get_readonly_fields(self, request, obj=None):
        if obj:  # Se o objeto já existir (change)
            return self.readonly_fields  # Não altera o comportamento padrão
        else:  # Se for uma nova instância (add)
            # Converter para lista para permitir a concatenação
            return self.readonly_fields + ['status']

    def save_model(self, request, obj, form, change):
        if not change:
            obj.us_registro = request.user
            obj.dt_registro = timezone.now()
            obj.valor_saldo = obj.valor_fatura
        else:
            obj.us_atualizacao = request.user
            obj.dt_atualizacao = timezone.now()
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        """Além da permissão do usuário, a FATURA FINALIZADA ou COM MOVIMENTO
        não pode ser excluída (a aberta e sem movimento pode). A checagem
        genérica (`obj=None`) vale a permissão `delete`."""
        if not super().has_delete_permission(request, obj):
            return False
        if obj is not None:
            motivo = obj.motivo_recusa_exclusao()
            if motivo:
                messages.error(request, motivo)
                return False
        return True

    def delete_queryset(self, request, queryset):
        """Exclui só as faturas SEM impedimento (aberta e sem movimento); as
        demais ficam com mensagem amigável."""
        if not self.has_delete_permission(request):
            messages.error(
                request, "Não é possível excluir registros deste tipo.")
            return
        excluidas = 0
        for obj in list(queryset):
            motivo = obj.motivo_recusa_exclusao()
            if motivo:
                messages.warning(request, motivo)
                continue
            super().delete_model(request, obj)
            excluidas += 1
        if excluidas:
            messages.success(
                request, f'{excluidas} fatura(s) excluída(s) com sucesso.')

    def delete_model(self, request, obj):
        """Exclusão de uma fatura: só se estiver ABERTA e SEM movimento."""
        if not self.has_delete_permission(request, obj):
            messages.error(
                request, "Não é possível excluir este objeto.")
            return
        motivo = obj.motivo_recusa_exclusao()
        if motivo:
            messages.error(request, motivo)
            return
        super().delete_model(request, obj)


    def get_documento_pagador(self, obj):
        """
        Retorna CNPJ se Pagador PJ
        Retorna CPF se Pagador PF
        """
        if obj.pagador_pj and hasattr(obj.pagador_pj, 'cnpj'):
            return obj.pagador_pj.cnpj

        if obj.pagador_pf and hasattr(obj.pagador_pf, 'cpf'):
            return obj.pagador_pf.cpf

        return "-"

        get_documento_pagador.short_description = "CNPJ / CPF"

    # Este nao pode utilizar AdminEstabelecimentoMixin porque tem outros filtros associados ao get_form

# TODO: APOS IMPLANTAR O CAIXA, FIELD COMPETENCIA_CAIXA NA TRANSACAO_FINANCEIRA DE MOVIMENTO IGUAL CAIXA


class SaldoFaturaFilter(SaldoFilter):
    """Saldo da fatura listada: em aberto, baixada (liquidada) ou ambas.

    A listagem é de FATURAS: o mesmo filtro de saldo da listagem de baixas,
    reaproveitado — o título fica o da listagem de baixas."""
    title = 'Saldo'
    parameter_name = 'saldo'

    def lookups(self, request, model_admin):
        return (
            ('aberto', 'Com saldo (em aberto)'),
            ('zero', 'Sem saldo (baixada)'),
        )

    def queryset(self, request, queryset):
        valor = self.value()
        # A listagem editável monta os `used_parameters` como lista.
        if isinstance(valor, (list, tuple)):
            valor = valor[0] if valor else None
        if valor == 'aberto':
            return queryset.filter(valor_saldo__gt=0)
        if valor == 'zero':
            return queryset.filter(valor_saldo__lte=0)
        return queryset


class DataRecebimentoFilter(admin.SimpleListFilter):
    """Data de recebimento das baixas já registradas da fatura.

    A listagem é de FATURAS: o filtro entra pelas baixas ligadas a ela
    (M2M `fatura_baixada`)."""
    title = 'Data de Recebimento'
    parameter_name = 'dt_recebimento'

    def lookups(self, request, model_admin):
        return (
            ('hoje', 'Hoje'),
            ('mes', 'Neste mês'),
            ('nao', 'Sem recebimento'),
        )

    def queryset(self, request, queryset):
        valor = self.value()
        if isinstance(valor, (list, tuple)):
            valor = valor[0] if valor else None
        hoje = timezone.localdate()
        if valor == 'hoje':
            return queryset.filter(
                baixas__dt_recebimento=hoje).distinct()
        if valor == 'mes':
            return queryset.filter(
                baixas__dt_recebimento__year=hoje.year,
                baixas__dt_recebimento__month=hoje.month).distinct()
        if valor == 'nao':
            return queryset.exclude(baixas__isnull=False).distinct()
        return queryset


class CompetenciaBancariaFilter(admin.SimpleListFilter):
    """Competência bancária das baixas ligadas à fatura listada."""
    title = 'Competência Bancária'
    parameter_name = 'competencia_bancaria'

    def lookups(self, request, model_admin):
        return (
            ('aberta', 'Competência aberta'),
            ('fechada', 'Competência fechada'),
            ('sem', 'Sem competência'),
        )

    def queryset(self, request, queryset):
        valor = self.value()
        if isinstance(valor, (list, tuple)):
            valor = valor[0] if valor else None
        if valor == 'aberta':
            return queryset.filter(
                baixas__competencia_bancaria__dt_fechamento_competencia=None,
                baixas__competencia_bancaria__isnull=False,
            ).distinct()
        if valor == 'fechada':
            return queryset.filter(
                baixas__competencia_bancaria__dt_fechamento_competencia=None,
            ).exclude(
                baixas__competencia_bancaria=None,
            ).distinct()
        if valor == 'sem':
            return queryset.exclude(baixas__competencia_bancaria=None) \
                .exclude(baixas__isnull=False).distinct()
        return queryset


class ClienteFaturaFilter(admin.SimpleListFilter):
    """Cliente (campo texto livre da fatura) — busca por início do nome."""
    title = 'Cliente'
    parameter_name = 'cliente_filtro'

    def lookups(self, request, model_admin):
        clientes = (Fatura.objects.filter(faturado=True, status='A')
                    .exclude(cliente__isnull=True).exclude(cliente='')
                    .values_list('cliente', flat=True).distinct())
        # O campo `cliente` acumula VÁRIOS nomes separados por ';': a opção
        # lista os PRIMEIROS nomes distintos (até 30) para não virar lista
        # infinita.
        nomes = {}
        for valor in clientes:
            for parte in str(valor).split(';'):
                parte = parte.strip()
                if parte and parte not in nomes:
                    nomes[parte] = len(nomes) + 1
                if len(nomes) >= 30:
                    break
            if len(nomes) >= 30:
                break
        return [(f'c{chave}', nome) for nome, chave in sorted(
            nomes.items(), key=lambda item: item[1])]

    def queryset(self, request, queryset):
        valor = self.value()
        if isinstance(valor, (list, tuple)):
            valor = valor[0] if valor else None
        if not valor or not valor.startswith('c'):
            return queryset
        indice = int(valor[1:]) - 1
        clientes = (Fatura.objects.filter(faturado=True, status='A')
                    .exclude(cliente__isnull=True).exclude(cliente='')
                    .values_list('cliente', flat=True).distinct())
        nomes = []
        for valor_cliente in clientes:
            for parte in str(valor_cliente).split(';'):
                parte = parte.strip()
                if parte and parte not in nomes:
                    nomes.append(parte)
        if indice < len(nomes):
            return queryset.filter(cliente__icontains=nomes[indice]) \
                .distinct()
        return queryset


class VencimentoDateFilter(CustomDateFilter):
    """Filtro de data da barra lateral para o VENCIMENTO da fatura listada.

    O `CustomDateFilter` (competência) serve de base: só troca o campo e o
    parâmetro — o `<input type="date">` e a leitura da URL são os mesmos."""
    title = _('Vencimento')
    parameter_name = 'dt_vencimento'

    def queryset(self, request, queryset):
        valor = self.value()
        if isinstance(valor, (list, tuple)):
            valor = valor[0] if valor else None
        if valor:
            try:
                date_obj = datetime.strptime(valor, '%Y-%m-%d')
                return queryset.filter(dt_vencimento=date_obj)
            except (ValueError, TypeError):
                return queryset
        return queryset


class BaixaFaturaAdmin(BotaoExcluirLinhaMixin, EdicaoComRegrasMixin, ExclusaoEmLoteComRegrasMixin, AdminEstabelecimentoPadraoMixin, FaturasDashboardMixin, Select2AdminModelAdminMixin, ExportToXLSMixin, admin.ModelAdmin):
    form = BaixaFaturaForm

    # Baixa não tem competência/vencimento próprios: o período é o recebimento.
    dashboard_competencia_field = 'dt_recebimento'
    dashboard_vencimento_field = 'dt_recebimento'
    dashboard_valor_field = 'valor_baixa'

    # Listagem com o cabeçalho padrão de cada ModelAdmin (ver
    # admin_faturas/changelist_editavel.py): sem este `get_changelist` o template
    # de listagem editável não é usado e o <thead> fica sem o checkbox
    # "selecionar todos". A edição em linha continua desligada.
    def get_changelist(self, request, **kwargs):
        from .changelist_editavel import ChangeListBaixaFatura
        return ChangeListBaixaFatura

    actions = ['export_as_xls', 'excluir_selecionados']

    # Recorte da BUSCA do select2 de transação: baixa de fatura é ENTRADA NO
    # BANCO (o queryset do form já recorta; isto recorta a busca do widget).
    select2_querysets = {
        'transacao_financeira': TransacaoFinanceira.objects.filter(
            tipo='entrada', movimento='banco', status='A')}

    # O template da listagem editável lê este atributo.
    selecao_desabilitada = False

    def get_documento_pagador(self, obj):
        """
        Retorna CNPJ se Pagador PJ
        Retorna CPF se Pagador PF
        """
        if obj.pagador_pj and hasattr(obj.pagador_pj, 'cnpj'):
            return obj.pagador_pj.cnpj

        if obj.pagador_pf and hasattr(obj.pagador_pf, 'cpf'):
            return obj.pagador_pf.cpf

        return "-"

    get_documento_pagador.short_description = "CNPJ / CPF"

    # A listagem é das FATURAS finalizadas em aberto (contas a receber).
    # Colunas de identificação vêm da fatura; só os campos exclusivos da
    # baixa são editáveis.
    list_display = (
        'id', 'get_documento_pagador', 'cliente', 'competencia', 'dt_vencimento',
        'valor_fatura', 'valor_saldo', 'estabelecimento',
        'valor_baixa', 'valor_adicional', 'valor_total_empacotado',
        'dt_recebimento', 'transacao_financeira',
        'competencia_bancaria', 'observacao', 'excluir_button',
        'excluir_linha',
    )

    list_editable_sempre = [
        'valor_baixa', 'valor_adicional', 'dt_recebimento',
        'transacao_financeira', 'competencia_bancaria', 'observacao',
    ]
    list_editable = list_editable_sempre

    def get_linhas_nao_editaveis(self, request):
        """A grade é de FATURAS: a fatura COM BAIXA fica só leitura.

        Mesma regra da tela de alteração (`Fatura.motivo_recusa_edicao`).
        """
        from admin_faturas.models import BaixaFatura as _BF
        return {str(pk) for pk in _BF.objects.filter(
            fatura_baixada__isnull=False).values_list(
            'fatura_baixada__pk', flat=True)}

    list_display_links = ['id']

    def excluir_button(self, obj):
        """Botão de EXCLUIR a baixa registrada (na listagem de contas a
        receber, cada linha é uma FATURA: a baixa dela é procurada pelo vínculo).

        O botão só aparece quando a baixa existe e o bloqueio (se houver) sai
        na dica de tela — a ação padrão "Excluir" não estava disponível aqui.
        """
        if isinstance(obj, BaixaFatura):
            baixa = obj
        else:
            baixa = BaixaFatura.objects.filter(
                fatura_baixada__in=[obj.pk]).first()
        if baixa is None:
            return '-'
        motivo = baixa.motivo_recusa_exclusao()
        if motivo:
            return format_html(
                '<span title="{}" style="color:#9ca3af; cursor:not-allowed;"'
                '>Excluir</span>', motivo)
        url = reverse('admin:admin_faturas_baixafatura_delete',
                      args=[baixa.pk])
        return format_html(
            '<a class="button" style="padding:2px 8px; background:#b91c1c; '
            'color:#fff;" href="{}" title="Excluir a baixa {} (devolve o '
            'valor ao saldo da fatura)">Excluir</a>', url, baixa.pk)
    excluir_button.short_description = 'Excluir baixa'
    excluir_button.allow_tags = True

    search_fields = ('id', 'cliente',
                     'nr_nota_fiscal', 'pagador_pj__empresa',
                     'pagador_pf__nome')

    readonly_fields = ['us_registro', 'dt_registro',
                       'us_atualizacao', 'dt_atualizacao']

    # O form do admin edita SÓ os campos próprios da baixa: os HERDADOS são
    # cópia do estado da fatura no recebimento (preenchidos pelo
    # `save()`/`_post_clean` do form) — exibi-los editáveis gravaria valores
    # dessincronizados com a fatura.
    fields = ('fatura_baixada', 'valor_baixa', 'valor_adicional',
              'baixas_empacotadas', 'dt_recebimento',
              'transacao_financeira', 'competencia_bancaria', 'observacao')

    list_filter = [VencimentoDateFilter, CustomDateFilter,
                   SaldoFaturaFilter,
                   StatusFilterAdminMixin, EstabelecimentoFilterAdminMixin,
                   ClienteFaturaFilter, DataRecebimentoFilter,
                   CompetenciaBancariaFilter,
                   'pagador_pj', 'pagador_pf']

    # A ordenação padrão do modelo (`-dt_recebimento`) não existe na fatura
    # listada: as contas a receber saem por vencimento.
    ordering = ['dt_vencimento', 'id']

    list_per_page = 99

    # ------------------------------------------------------------------
    # CONJUNTO DE TRABALHO: faturas finalizadas com saldo
    # ------------------------------------------------------------------
    def faturas_pendentes(self, request):
        """Faturas finalizadas, ativas, do estabelecimento da sessão.

        É a base da listagem: cada linha é uma fatura em que o usuário pode
        lançar a baixa. O padrão recorta pelo VENCIMENTO DO MÊS ATUAL (a
        conta a receber do mês); os filtros laterais/da barra superior podem
        ampliar (vencidas, a vencer, outros meses) — e o filtro "Saldo"
        decide entre com/sem saldo (o padrão traz AMBAS: uma fatura já
        parcialmente baixada ainda pode receber outra baixa).
        """
        hoje = timezone.localdate()
        base = {'faturado': True}
        # O status 'A' é o PADRÃO: vale enquanto o filtro lateral de status
        # não pedir outro ('I' = inativas; aí a base não força e o filtro
        # aplica a escolha do usuário).
        if not any(chave.startswith('status') for chave in request.GET):
            base['status'] = 'A'
        # O recorte "vencimento do mês atual" é o PADRÃO: vale enquanto o
        # usuário não pedir outro vencimento/competência (aí os filtros da
        # URL mandam — inclusive "Todos", que limpa o recorte do mês).
        filtro_periodo = any(chave.startswith(('dt_vencimento', 'competencia'))
                             for chave in request.GET)
        if not filtro_periodo:
            base['dt_vencimento__year'] = hoje.year
            base['dt_vencimento__month'] = hoje.month
        faturas = Fatura.objects.filter(
            **base).select_related('estabelecimento')

        perfil = getattr(request.user, 'perfil', None)
        if perfil is not None:
            estabelecimento, liberado = self._estabelecimento_da_sessao(
                request, perfil)
            # O estabelecimento da sessão é o PADRÃO: quando o usuário filtra
            # por outro (dropdown do topo / filtro lateral), a base NÃO
            # restringe — o filtro escolhido prevalece. O recorte de segurança
            # (só estabelecimentos liberados no perfil) fica no filtro.
            filtro_estab = any(
                chave.startswith('estabelecimento') for chave in request.GET)
            if not filtro_estab:
                if estabelecimento is not None and liberado:
                    faturas = faturas.filter(estabelecimento=estabelecimento)
                else:
                    faturas = faturas.filter(
                        estabelecimento__in=perfil.estabelecimento.all())
        return faturas

    def get_list_select_related(self, request):
        return []

    # ------------------------------------------------------------------
    # DASHBOARD DE BAIXAS DE FATURA
    # ------------------------------------------------------------------
    def get_dashboard_kpis(self, request, queryset):
        from django.db.models import Sum
        hoje = timezone.localdate()
        total = queryset.aggregate(t=Sum('valor_baixa'))['t'] or 0
        mes = queryset.filter(
            dt_recebimento__year=hoje.year, dt_recebimento__month=hoje.month
        ).aggregate(t=Sum('valor_baixa'))['t'] or 0
        # M2M: a fatura baixada está no vínculo, não numa coluna da baixa.
        faturas = queryset.values('fatura_baixada').distinct().count()

        return [
            {
                'title': 'Baixas',
                'value': _qtd(queryset.count()),
                'subtitle': 'Recebimentos no filtro',
                'color_class': 'kpi-blue',
                'icon': 'fa-file-invoice',
            },
            {
                'title': 'Valor Recebido',
                'value': _money(total),
                'subtitle': 'Soma das baixas',
                'color_class': 'kpi-green',
                'icon': 'fa-money-bill-wave',
            },
            {
                'title': f'Recebido em {hoje:%m/%Y}',
                'value': _money(mes),
                'subtitle': 'Baixas do mês atual',
                'color_class': 'kpi-teal',
                'icon': 'fa-calendar-days',
            },
            {
                'title': 'Faturas Baixadas',
                'value': _qtd(faturas),
                'subtitle': 'Faturas distintas',
                'color_class': 'kpi-purple',
                'icon': 'fa-receipt',
            },
        ]
        queryset, use_distinct = super().get_search_results(request, queryset, search_term)

        if 'HTTP_REFERER' in request.META:
            # HTTP_HOST pode estar ausente (ex.: alguns clientes ajax) — não
            # pode derrubar a busca; deriva o path direto do referer.
            from urllib.parse import urlparse
            referer_path = urlparse(request.META['HTTP_REFERER']).path
            if '/add/' in referer_path or '/change/' in referer_path:
                queryset = queryset.filter(status='A')

        return queryset, use_distinct

    def get_top_dropdown_subfilters(self, request):
        """Select de ESTABELECIMENTO no topo: o padrão é o estabelecimento da
        sessão (ou os do perfil); aqui o usuário pode trocar/recortar mais."""
        from admin_cadastros.models import Estabelecimento
        perfil = getattr(request.user, 'perfil', None)
        if perfil is None:
            estabelecimentos = Estabelecimento.objects.filter(status='A')
        else:
            estabelecimentos = perfil.estabelecimento.filter(status='A')
        opcoes = [(str(e.pk), str(e)) for e in estabelecimentos]
        if not opcoes:
            return []
        atual = request.GET.get('estabelecimento__id__exact') or \
            request.GET.get('estabelecimento')
        return [{
            'label': 'Estabelecimento',
            'name': 'estabelecimento',
            'value': atual or '',
            'options': [{'value': '', 'label': 'Todos os meus'}] + [
                {'value': valor, 'label': rotulo} for valor, rotulo in opcoes],
        }]

    def get_top_filter_presets(self, request):
        """Presets da barra superior: VENCIMENTO (padrão = mês atual) e
        competência. O "Venc. mês atual" é o padrão da listagem — quando nada
        é filtrado, a base (`faturas_pendentes`) já recorta o mês."""
        hoje = timezone.localdate()
        ano, mes = hoje.year, hoje.month
        if mes == 1:
            mes_anterior = date(ano - 1, 12, 1)
        else:
            mes_anterior = date(ano, mes - 1, 1)
        if mes == 12:
            mes_proximo = date(ano + 1, 1, 1)
        else:
            mes_proximo = date(ano, mes + 1, 1)

        def url_venc(**filtros):
            params = self._query_params(request)
            for chave in list(params.keys()):
                if chave.startswith(('dt_vencimento__', 'competencia__')):
                    params.pop(chave, None)
            params.update(filtros)
            query = params.urlencode()
            return f'{request.path}?{query}' if query else request.path

        def ativo(**filtros):
            return all(request.GET.get(chave) == str(valor)
                       for chave, valor in filtros.items())

        sem_periodo = not any(
            chave.startswith(('dt_vencimento', 'competencia'))
            for chave in request.GET)
        return [
            {'label': f'Venc. {mes:02d}/{ano} (mês atual)',
             'url': url_venc(),
             'active': sem_periodo},
            {'label': f'Venc. {mes_anterior:%m/%Y}',
             'url': url_venc(dt_vencimento__year=mes_anterior.year,
                             dt_vencimento__month=mes_anterior.month),
             'active': ativo(dt_vencimento__year=mes_anterior.year,
                             dt_vencimento__month=mes_anterior.month)},
            {'label': f'Venc. {mes_proximo:%m/%Y}',
             'url': url_venc(dt_vencimento__year=mes_proximo.year,
                             dt_vencimento__month=mes_proximo.month),
             'active': ativo(dt_vencimento__year=mes_proximo.year,
                             dt_vencimento__month=mes_proximo.month)},
            {'label': 'Vencidas',
             'url': url_venc(dt_vencimento__lt=hoje.isoformat()),
             'active': request.GET.get('dt_vencimento__lt') == hoje.isoformat()},
            {'label': 'A vencer',
             'url': url_venc(dt_vencimento__gte=hoje.isoformat()),
             'active': request.GET.get('dt_vencimento__gte') == hoje.isoformat()},
            {'label': f'Competência {mes:02d}/{ano}',
             'url': url_venc(competencia__year=ano, competencia__month=mes),
             'active': ativo(competencia__year=ano, competencia__month=mes)},
            {'label': 'Competência anterior',
             'url': url_venc(competencia__year=mes_anterior.year,
                             competencia__month=mes_anterior.month),
             'active': ativo(competencia__year=mes_anterior.year,
                             competencia__month=mes_anterior.month)},
        ]

    def get_top_extra_filters(self, request):
        """Atalhos de SALDO: o padrão traz com e sem saldo; os atalhos
        restringem a contas em aberto (a receber) ou já baixadas."""
        return [
            {
                'label': 'Em aberto',
                'url': self._url_com(request, saldo='aberto'),
                'active': request.GET.get('saldo') == 'aberto',
                'icon': 'fa-hourglass-half',
            },
            {
                'label': 'Baixadas',
                'url': self._url_com(request, saldo='zero'),
                'active': request.GET.get('saldo') == 'zero',
                'icon': 'fa-circle-check',
            },
        ]

    top_extra_filter_label = 'Saldo'

    def get_form(self, request, obj=None, **kwargs):
        # O super() já inclui a filtragem/inicialização de 'estabelecimento'
        # feita pelo AdminEstabelecimentoPadraoMixin.
        form = super().get_form(request, obj, **kwargs)

        def form_init(form_instance, *args, **kwargs):
            perfil_usuario = getattr(request.user, 'perfil', None)
            if not perfil_usuario:
                return

            estabelecimentos_permitidos = perfil_usuario.estabelecimento.all()

            # `fatura_baixada` é M2M: o queryset recorta as opções do campo.
            # A fatura da própria baixa (ao editar) sai do recorte de saldo,
            # senão o valor atual desapareceria da listagem. O campo do form
            # é CLONE por instância (ver `BaixaFaturaForm.__init__`), então
            # este recorte vale só para este form.
            from django.db.models import Q
            campo_fatura = form_instance.fields.get('fatura_baixada')
            if campo_fatura is not None:
                fatura_ids = [obj.pk_fatura_baixada()] if obj is not None else []
                campo_fatura.queryset = Fatura.objects.filter(
                    Q(valor_saldo__gt=0, status='A', faturado=True,
                      estabelecimento__in=estabelecimentos_permitidos)
                    | Q(pk__in=fatura_ids)
                ).distinct()
                # A fatura da própria baixa pode estar fora do recorte de
                # saldo (já liquidada): mantê-la válida, senão o campo
                # desabilitado falha com "não é uma das escolhas".
                from admin_faturas.models import BaixaFatura as _BF
                campo_fatura.queryset = _BF.queryset_faturas_baixadas(
                    campo_fatura.queryset)

            # Baixa de fatura é sempre uma ENTRADA NO BANCO: transações de
            # caixa (ou 'nenhum') não entram no recorte.
            form_instance.fields['transacao_financeira'].queryset = (
                TransacaoFinanceira.objects.filter(
                    tipo='entrada', movimento='banco', status='A'))

            form_instance.fields['competencia_bancaria'].queryset = CompetenciaBancaria.objects.filter(
                dt_fechamento_competencia__isnull=True, status='A'
            )

        # Encadeia em vez de substituir o __init__ aplicado pelo mixin.
        chain_form_init(form, form_init)

        return form

    # ------------------------------------------------------------------
    # LISTAGEM EDITÁVEL: um form de baixa (nova) por fatura listada
    # ------------------------------------------------------------------
    def get_changelist_form(self, request, **kwargs):
        """Form de cada linha da listagem.

        A listagem mostra faturas ainda não baixadas: cada linha CRIA uma
        baixa, então o form é sempre um `BaixaFatura` novo apontando para a
        fatura da linha (montado em `ChangeListBaixaFatura`).

        Usa o próprio `BaixaFaturaForm`: o form genérico do changelist
        (`modelform_factory` sobre `get_fields()`) desabilita a cópia da
        fatura mas ela ainda apareceria como obrigatória no formset.
        """
        return BaixaFaturaForm

    def _changelist_baixas(self, request):
        """ChangeList da listagem atual (para reaproveitar os forms)."""
        from .changelist_editavel import ChangeListBaixaFatura

        list_display = self.get_list_display(request)
        return ChangeListBaixaFatura(
            request, self.model, list_display,
            self.get_list_display_links(request, list_display),
            self.get_list_filter(request), self.date_hierarchy,
            self.get_search_fields(request), self.get_list_select_related(request),
            self.list_per_page, self.list_max_show_all,
            tuple(self.list_editable), self, self.get_sortable_by(request),
            self.search_help_text)

    def salvar_baixas_da_listagem(self, request):
        """Cria a baixa de cada linha preenchida. Retorna os forms inválidos."""
        if request.method != 'POST' or '_save' not in request.POST:
            return []

        changelist = self._changelist_baixas(request)
        forms = changelist.forms_das_faturas()

        # Só a linha efetivamente ALTERADA pelo usuário é validada/salva — o
        # restante do POST (todas as demais linhas da listagem) é ignorado:
        # `has_changed()` do Django compara o POST com o `initial` de cada
        # form, então só a linha digitada entra no loop.
        preenchidos = [(form, fatura)
                       for form, fatura in zip(forms,
                                               changelist.faturas_pendentes())
                       if form.has_changed()]

        invalidos = []
        criadas = 0
        for form, fatura in preenchidos:
            if not form.is_valid():
                invalidos.append(form)
                continue

            # A fatura vem do form (`_post_clean`); as demais colunas da
            # baixa que não estão na listagem são completadas aqui.
            obj = form.save(commit=False)
            object.__setattr__(obj, 'fatura_baixada_ids', [fatura.pk])
            obj.estabelecimento_baixa = fatura.estabelecimento
            obj.us_registro_baixa = request.user
            obj.status = 'A'
            try:
                obj.save()
            except ValidationError as erro:
                # Validação do MODELO (ex.: valor da baixa acima do saldo):
                # vira erro da linha (o form fica destacado), não um 500.
                if hasattr(erro, 'message_dict'):
                    for campo, msgs in erro.message_dict.items():
                        if campo in form.fields:
                            form.add_error(campo, msgs)
                        else:
                            form.add_error(None, msgs)
                else:
                    form.add_error(None, erro.messages)
                invalidos.append(form)
                continue
            criadas += 1

        if criadas:
            messages.success(
                request, f'{criadas} baixa(s) registrada(s) com sucesso.')
        if invalidos:
            messages.error(
                request, f'{len(invalidos)} linha(s) com erro. Corrija os '
                         'campos destacados e salve novamente.')
        return invalidos

    def changelist_view(self, request, extra_context=None):
        extra_context = dict(extra_context or {})
        # Só é POST de EDIÇÃO EM LINHA quando '_save' está no POST (o botão
        # "Salvar" da listagem). POST de AÇÃO em lote (`action`) e de busca
        # avançada seguem o fluxo normal do Django (aqui um redirect cedo
        # desviava as ações em lote — elas nunca eram executadas).
        if request.method == 'POST' and '_save' in request.POST:
            extra_context['baixa_forms_com_erro'] = \
                self.salvar_baixas_da_listagem(request)
            # Depois de salvar, recarrega a lista (as baixas feitas saem dela).
            if not extra_context['baixa_forms_com_erro']:
                return redirect(request.get_full_path())
        return super().changelist_view(request, extra_context)

    def has_delete_permission(self, request, obj=None):
        """A baixa pode ser excluída quando o MOVIMENTO dela já saiu (a tela
        de confirmação aparece e o valor volta ao saldo da fatura).

        Com o movimento ainda vinculado a exclusão é RECUSADA com mensagem
        amigável — nunca com a tela de erro de permissão (`PermissionDenied`).
        """
        if not super().has_delete_permission(request, obj):
            return False
        # Com ou sem impedimento a confirmação aparece: `delete_view`/`delete_model`
        # é que recusam (com mensagem), em vez de derrubar a tela.
        return True

    def delete_view(self, request, object_id, extra_context=None):
        """Tela de confirmação/exclusão da baixa, com a regra do registro.

        Implementada aqui (em vez de delegar ao `super()`) porque o wrapper
        da classe pode ficar no caminho: resolve a baixa pela pk da BAIXA ou
        da FATURA (linha da listagem de contas a receber) e, no POST, exclui
        devolvendo o valor ao saldo da fatura.
        """
        from urllib.parse import unquote
        from django.http import HttpResponseRedirect
        from django.template.response import TemplateResponse

        obj = self.get_object(request, unquote(str(object_id)))
        motivo = obj.motivo_recusa_exclusao()
        if motivo:
            messages.error(request, motivo)
            return redirect(
                reverse('admin:admin_faturas_baixafatura_changelist'))

        if request.method == 'POST':
            # A pk é anulada pelo `delete()`: guarde o número ANTES.
            baixa_pk = obj.pk
            self.delete_model(request, obj)
            if not BaixaFatura.objects.filter(pk=baixa_pk).exists():
                messages.success(
                    request,
                    f'Baixa {baixa_pk} excluída e o valor devolvido ao saldo '
                    'da fatura.')
            opts = self.model._meta
            return HttpResponseRedirect(reverse(
                f'admin:{opts.app_label}_{opts.model_name}_changelist'))

        # GET: confirmação (sem objetos protegidos — a regra já foi checada).
        contexto = dict(self.admin_site.each_context(request))
        contexto.update(extra_context or {})
        contexto.update({
            'title': 'Excluir baixa de fatura',
            'object': obj,
            'object_name': self.model._meta.verbose_name,
            'opts': self.model._meta,
            'app_label': self.model._meta.app_label,
            'protected': [],
            'deleted_objects': [],
            'perms_lacking': [],
            'model_admin': self,
        })
        return TemplateResponse(
            request, 'admin/delete_confirmation.html', contexto,
            status=200)

    def _motivo_recusa_exclusao(self, obj):
        """Regra da baixa: só a COMPETÊNCIA BANCÁRIA fecha a exclusão.

        Movimento e baixa são concomitantes (o movimento sai junto), então
        baixa com movimento é excluível — quem decide é a competência.
        """
        return obj.motivo_recusa_exclusao()

    def get_object(self, request, object_id, from_field=None):
        """Objeto da tela de exclusão.

        Na listagem de contas a receber cada linha é uma FATURA: o link
        "Excluir baixa" pode apontar para pks de FATURA, e aqui o objeto vira
        a BAIXA registrada dela (a exclusão em si é da baixa).
        """
        from urllib.parse import unquote
        from django.http import Http404

        pk = self.model._meta.pk.to_python(unquote(str(object_id)))
        baixa = BaixaFatura.objects.filter(pk=pk).first()
        if baixa is None:
            baixa = BaixaFatura.objects.filter(fatura_baixada__in=[pk]).first()
        if baixa is None:
            messages.error(
                request,
                'Este registro não tem baixa de fatura registrada; não há o '
                'que excluir aqui.')
            raise Http404
        # `delete_view` busca SEMPRE a pk da baixa.
        return baixa

    def delete_model(self, request, obj):
        """Exclui a baixa E os MOVIMENTOS dela (concomitantes), devolvendo o
        valor ao saldo da fatura (sem a devolução a fatura ficaria “paga” sem
        recebimento)."""
        motivo = obj.motivo_recusa_exclusao()
        if motivo:
            messages.error(request, motivo)
            return
        pk = obj.pk
        try:
            motivo = obj.excluir_com_movimento()
            if motivo:
                messages.error(request, motivo)
                return
        except Exception as erro:
            messages.error(
                request, f'Não foi possível excluir a baixa: {erro}')
            return
        if '_save' in (request.POST or {}):
            messages.success(
                request,
                f'Baixa {pk} excluída e o valor devolvido ao saldo da fatura.')

    def save_model(self, request, obj, form, change):
        """
        Define os campos de auditoria e salva o objeto com as informações
        de registro e atualização de usuários e datas.
        """
        if not change:
            obj.us_registro = request.user
            obj.dt_registro = timezone.now()
        else:
            obj.us_atualizacao = request.user
            obj.dt_atualizacao = timezone.now()

        fatura = form.cleaned_data.get('fatura_baixada') \
            if hasattr(form, 'cleaned_data') else None
        if fatura:
            # O vínculo (`fatura_baixada_ids`) é gravado pelo
            # `BaixaFatura.save()` — a FK herdada `fatura` SÓ é usada pelo
            # `__setattr__` para espelhar o vínculo.
            obj.fatura = fatura[0]
            obj.estabelecimento_baixa = fatura[0].estabelecimento

        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        """Grava o vínculo M2M (`fatura_baixada`) junto com a baixa.

        O `save_m2m()` do ModelForm tentaria gravar o vínculo com a instância
        SEM pk (`save_model` grava via `save(commit=False)`) — e levantaria
        "Cannot add ... the value for field 'fatura' is None". O vínculo já
        foi gravado no `BaixaFatura.save()` (via `fatura_baixada_ids`),
        então aqui só REAFIRMA (agora com a baixa já no banco).
        """
        # O `save_m2m()` gerado pelo ModelForm chama
        # `fatura_baixada.set(None)` para instâncias novas — com a baixa sem
        # pk, isso explode. Neutraliza (o vínculo já está no banco, gravado
        # pelo `BaixaFatura.save()`).
        def _save_m2m_seguro():
            if form.instance.pk:
                faturas = (form.cleaned_data or {}).get('fatura_baixada')
                if faturas:
                    # Através de PKs: a PK da Fatura é o parent link
                    # `prefatura_ptr` (OneToOneField) e o `get_foreign_
                    # related_value` do through devolve None para instâncias
                    # em memória (o `fatura` FK herdado não existe na fatura).
                    form.instance.fatura_baixada.set(
                        [f.pk for f in faturas])
        form.save_m2m = _save_m2m_seguro
        super().save_related(request, form, formsets, change)
        _save_m2m_seguro()


# Registro dos admins no Django
admin.site.register(PreFatura, PreFaturaAdmin)
admin.site.register(AcordoFaturamento, AcordoFaturamentoAdmin)
admin.site.register(Fatura, FaturaAdmin)
# BaixaFatura NÃO tem mais tela própria (item “4. Baixas”): a gestão é feita
# pelo MODAL “Baixas (n)” na listagem da fatura — ver `baixas_da_fatura_view`.
# A administração continua registrada apenas nos Livros de Recibos/contas a
# receber, onde a baixa é lançada como linha da fatura.


# ----------------------------------------------------------------------
# OFÍCIO DE RENOVAÇÃO — helpers (texto + PDF)
# ----------------------------------------------------------------------
def _emails_da_empresa(valor_email):
    """Normaliza o campo e-mail (aceita vários separados por , ou ;) para
    a lista do mailto: separada por vírgulas, sem espaços.

    Retorna '' quando não há e-mails.
    """
    if not valor_email:
        return ''
    itens = [e.strip() for e in re.split(r'[,;]', valor_email) if e.strip()]
    return ','.join(itens)


def _estabelecimento_do_request(request):
    """Estabelecimento da sessão (ou padrão do perfil do usuário)."""
    from admin_cadastros.models import Estabelecimento
    estabelecimento_id = request.session.get('estabelecimento_id')
    if estabelecimento_id:
        return Estabelecimento.objects.filter(
            pk=estabelecimento_id).select_related('empresa').first()
    return None


def _texto_oficio_renovacao(acordo, empresa, cnpj_empresa):
    """Monta o texto do ofício com os dados do acordo e da remetente.

    Retorna HTML com <p>/<br/> — mesmo formato que o campo de evolução
    usa — para que o PDF oficial (via ``genParagrafosRel`` →
    ``_build_html_flowables``) mantenha as quebras de parágrafo e a lista
    de dados do contrato bem apresentada.
    """
    def _p(conteudo):
        return f'<p>{conteudo}</p>'
    def _data(valor):
        return valor.strftime('%d/%m/%Y') if valor else '____/____/______'

    def _cnpj_formatado(cnpj):
        """00.000.000/0000-00 quando tiver 14 dígitos."""
        digitos = re.sub(r'\D', '', cnpj or '')
        if len(digitos) == 14:
            return (f'{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/'
                    f'{digitos[8:12]}-{digitos[12:]}')
        return cnpj or '—'

    # Pagador PJ (Empresa) — prioridade; se PF, usa o nome/cpf da pessoa
    pagador_pj = acordo.pagador_pj
    if pagador_pj:
        nome_pagador = pagador_pj.razao_social or pagador_pj.empresa or ''
        cnpj_pagador = _cnpj_formatado(pagador_pj.cnpj)
    else:
        pagador_pf = acordo.pagador_pf
        nome_pagador = str(pagador_pf) if pagador_pf else '—'
        cnpj_pagador = getattr(pagador_pf, 'cpf', '—') if pagador_pf else '—'

    # Clientes (ManyToMany Pessoa) — lista os primeiros nomes
    clientes = list(acordo.cliente.all()[:3])
    nomes_clientes = ', '.join(
        getattr(cl, 'razao_social', '') or getattr(cl, 'nome', '') or str(cl)
        for cl in clientes) or '—'

    nome_empresa = empresa.razao_social or empresa.empresa
    contrato = f'nº {acordo.nr_contrato}' if acordo.nr_contrato else '—'
    aditivo = f'nº {acordo.nr_aditivo}' if acordo.nr_aditivo else 'não se aplica'
    vigencia = f'{_data(acordo.inicio_vigencia)} a {_data(acordo.final_vigencia)}'

    return (
        _p('OFÍCIO – SOLICITAÇÃO DE RENOVAÇÃO CONTRATUAL E REAJUSTE DE VALORES')
        + _p(f'À<br/>{nome_pagador}<br/>CNPJ: {cnpj_pagador}')
        + _p(f'Assunto: Solicitação de renovação contratual e reajuste de '
             f'valores – Contrato {contrato}.')
        + _p('Prezados Senhores,')
        + _p(
            f'A {nome_empresa}, inscrita no CNPJ sob o nº '
            f'{_cnpj_formatado(cnpj_empresa)}, por meio deste ofício, vem '
            f'SOLICITAR A RENOVAÇÃO DO CONTRATO {contrato}, cuja vigência '
            f'atual compreende o período de {vigencia}, bem como o REAJUSTE '
            f'DOS VALORES CONTRATUAIS, com base no IPCA acumulado do período, '
            f'conforme previsto nas cláusulas contratuais.')
        + _p('Para fins de identificação, seguem os dados do contrato:')
        + _p(
            f'Contrato: {contrato};<br/>'
            f'Aditivo: {aditivo};<br/>'
            f'Vigência atual: {vigencia};<br/>'
            f'Contratada: {nome_empresa};<br/>'
            f'CNPJ da contratada: {_cnpj_formatado(cnpj_empresa)};\n'
            f'Cliente vinculado: {nomes_clientes}.')
        + _p(
            'Diante do exposto, solicitamos a análise e as providências '
            'necessárias para formalização da renovação contratual, bem como '
            'a aplicação do reajuste previsto, a fim de assegurar a '
            'continuidade da prestação dos serviços assistenciais.')
        + _p(
            'Colocamo-nos à disposição para quaisquer esclarecimentos e para '
            'a realização dos ajustes contratuais necessários.')
        + _p('Atenciosamente,')
        + _p(f'{nome_empresa.upper()}<br/>'
             f'CNPJ: {_cnpj_formatado(cnpj_empresa)}')
    )


def _pdf_oficio_renovacao(texto):
    """Gera o PDF (A4 retrato, corpo em Helvetica 11) e devolve os bytes."""
    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buffer = BytesIO()
    documento = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=25 * mm, rightMargin=25 * mm,
        topMargin=25 * mm, bottomMargin=25 * mm,
        title='Ofício de Renovação Contratual')
    estilo = ParagraphStyle(
        'CorpoOficio', fontName='Helvetica', fontSize=11, leading=16)
    historia = []
    for bloco in texto.split('\n\n'):
        bloco_seguro = bloco.replace('&', '&amp;').replace('<', '&lt;') \
            .replace('>', '&gt;').replace('\n', '<br/>')
        historia.append(Paragraph(bloco_seguro, estilo))
        historia.append(Spacer(1, 3 * mm))
    documento.build(historia)
    return buffer.getvalue()
