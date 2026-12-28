from django.core.files.storage import default_storage
from django.forms import formset_factory
from dominios.utils import FilterByStatusMixin, calcular_idade
from django.utils.decorators import method_decorator
from django.template.loader import render_to_string
from django.utils.encoding import smart_str
from django.views.generic import View
from django.shortcuts import get_object_or_404
from django.db.models.functions import ExtractDay, ExtractMonth, ExtractYear
from django.core.serializers.json import DjangoJSONEncoder
from urllib.parse import urlencode
from atendimentos.forms import PessoaForm
from admin_cadastros.forms import PessoaDetailForm
from admin_cadastros.models import Pessoa, Estabelecimento
from django.db import models
from django.db.models.deletion import ProtectedError
from django.db.models import ProtectedError
from django.utils import timezone
from django.db.models import Q
from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
import json
from datetime import datetime, time, date
from django.utils import timezone
from http.client import HTTPResponse
from smtplib import SMTPResponseException
from django.http import HttpResponseRedirect
from braces.views import GroupRequiredMixin
from django.contrib import auth, messages
from django.contrib.auth import (authenticate, login, logout,
                                 update_session_auth_hash)
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import (AuthenticationForm, PasswordChangeForm,
                                       UserCreationForm)
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.core.validators import validate_email
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.generic import DetailView, ListView, TemplateView
from django.views.generic.edit import CreateView, DeleteView, UpdateView
from .forms import (
    AtendimentoCreateForm, AtendimentoDetailForm, AtendimentoUpdateForm,
)
from .models import Atendimento
from prontuarios.models import Evolucao
from django_select2.forms import Select2Widget
from django.db import IntegrityError
from django.http import HttpResponse
from django.contrib.admin.sites import AdminSite
from django.shortcuts import render
from django.http import JsonResponse
import json
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Q
from django.urls import reverse
from django.http import HttpResponseRedirect
from django.views.generic import ListView
from django.utils.http import urlencode
from datetime import datetime
from .models import Atendimento
from django.http import FileResponse, Http404
from dominios.utils import AccessDenied, FilterObjectsByEstabelecimentoMixin, CustomPermissionRequiredMixin, avisar_filtros_aplicados
from django.db.models import F
from django.conf import settings
from admin_cadastros.forms import TipoAtendimentoOpForm
from django_filters import rest_framework as filters
from admin_cadastros.models import TipoAtendimento, Cidade
from admin_faturas.models import AcordoFaturamento
from dominios.choices import status_choices, entidade_encaminha_choices
from django import forms
import django_filters
from django_filters import DateFromToRangeFilter
from django_filters.widgets import RangeWidget
from django_select2.forms import Select2Widget
from dominios.choices import carater_atendimento_choices
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


class AtendimentoFilter(filters.FilterSet):
    id = filters.NumberFilter()
    pessoa = filters.CharFilter(
        field_name='pessoa__nome', lookup_expr='icontains', label='Pessoa'
    )
    tipo_atendimento = filters.ModelChoiceFilter(
        field_name='tipo_atendimento__tipo_atendimento',
        queryset=TipoAtendimento.objects.filter(status='A'), label='Tipo de Atendimento'
    )

    carater_atendimento = django_filters.ChoiceFilter(
        choices=carater_atendimento_choices)

    cidade_encaminhamento = filters.ModelChoiceFilter(
        # Especifique o campo do encaminhamento que deseja filtrar
        field_name='cidade_encaminhamento__cidade',
        queryset=Cidade.objects.all(),
        label='Cidade do Encaminhamento',)

    entidade_encaminhamento = django_filters.ChoiceFilter(
        choices=entidade_encaminha_choices, label='Entidade')

    acordo_faturamento = filters.ModelChoiceFilter(
        # Especifique o campo da empresa que deseja filtrar
        field_name='acordo_faturamento__acordo_faturamento',
        queryset=AcordoFaturamento.objects.all(), label="Acordo de Faturamento",)

    dt_alta = django_filters.BooleanFilter(
        method='filter_by_dt_alta',
        widget=forms.CheckboxInput(
            attrs={'class': 'form-check-input filter-toggle-input'}),
        label='Listar as altas?')

    dt_atendimento = DateFromToRangeFilter(
        widget=RangeWidget(attrs={'type': 'date', 'class': 'datepicker rounded p-3', 'style': 'width: 100%; height: 42px'}), label='Dt.Atendimento De/Até')

    dt_registro = django_filters.DateFilter(method='filter_by_date', widget=forms.DateInput(
        attrs={'type': 'date', 'class': 'datepicker'}))
    dt_atualizacao = django_filters.DateFilter(method='filter_by_date', widget=forms.DateInput(
        attrs={'type': 'date', 'class': 'datepicker'}))

    us_registro = django_filters.ModelChoiceFilter(queryset=User.objects.all())
    us_atualizacao = django_filters.ModelChoiceFilter(
        queryset=User.objects.all())
    status = django_filters.ChoiceFilter(choices=status_choices)

    class Meta:
        model = Atendimento
        fields = ['id', 'pessoa', 'tipo_atendimento', 'dt_alta', 'us_registro', 'dt_registro',
                  'us_atualizacao', 'dt_atualizacao', 'status', 'dt_atendimento',]

    def filter_by_dt_alta(self, queryset, name, value):
        if value:
            return queryset.exclude(dt_alta__isnull=True)
        return queryset.filter(dt_alta__isnull=True)

    def filter_by_date(self, queryset, name, value):
        if isinstance(value, slice):
            # value can be a slice when using DateFromToRangeFilter
            start_date, stop_date = value.start, value.stop

            if start_date and stop_date:
                start_day = datetime.combine(start_date, datetime.min.time())
                start_day = timezone.make_aware(start_day)

                end_day = datetime.combine(stop_date, datetime.max.time())
                end_day = timezone.make_aware(end_day)

                return queryset.filter(**{f'{name}__range': (start_day, end_day)})
        else:
            start_day = datetime.combine(value, datetime.min.time())
            start_day = timezone.make_aware(start_day)

            end_day = datetime.combine(value, datetime.max.time())
            end_day = timezone.make_aware(end_day)

            return queryset.filter(**{f'{name}__range': (start_day, end_day)})


class AtendimentoListView(LoginRequiredMixin, CustomPermissionRequiredMixin, FilterObjectsByEstabelecimentoMixin, ListView):
    permission_required = 'atendimentos.view_atendimento'
    template_name = "atendimentos/atendimento_listar.html"
    model = Atendimento
    context_object_name = "atendimento_listar"
    paginate_by = 15

    def get_queryset(self):
        queryset = super().get_queryset()
        params = self.request.GET.copy()

        limpar_clicado = 'limpar' in params
        params.pop('limpar', None)
        if limpar_clicado:
            # Limpar volta ao filtro padrao: descarta tambem os campos que
            # vieram junto (a tela reenvia os valores atuais do formulario),
            # deixando apenas os defaults aplicados logo abaixo (ex.: status='A').
            params.clear()
            self.request.session.pop('atendimento_filters', None)
        elif any(field in params for field in AtendimentoFilter.Meta.fields):
            self.request.session['atendimento_filters'] = params
        elif 'atendimento_filters' in self.request.session:
            params.update(self.request.session['atendimento_filters'])

        # Definir valor padrão 'A' para o filtro de status
        params.setdefault('status', 'A')
        # Remover parâmetro dt_alta se não estiver definido
        if 'dt_alta' in params and not params['dt_alta']:
            params.pop('dt_alta')

        self.filter = AtendimentoFilter(params, queryset=queryset)
        # UI/UX: avisa que a listagem está recortada pelos filtros aplicados
        # (status padrão 'A' sozinho não é recorte escolhido pelo usuário).
        _ativos = {
            k: v for k, v in params.items()
            if k not in ('status', 'limpar', 'page') and v
        }
        if _ativos:
            avisar_filtros_aplicados(self.request, _ativos)
        return self.filter.qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['titulo'] = 'Atendimentos'
        context['title'] = 'atendimento_listar'

        estabelecimento_id = self.request.session.get("estabelecimento_id")
        if estabelecimento_id:
            context["estabelecimento"] = Estabelecimento.objects.get(
                pk=estabelecimento_id)
        else:
            context["estabelecimento"] = None

        context['cad_index'] = reverse_lazy('cadastros_index')
        context['list_index'] = reverse_lazy('atendimento_listar')
        context['filter'] = self.filter

        context['is_paginated'] = True

        # PESSOAS SEM ATENDIMENTO: pessoas do tipo PACIENTE que NÃO têm
        # atendimento aberto (status='A' SEM dt_alta) no estabelecimento da
        # sessão — modal do menul; o clique gera o novo atendimento já com a
        # pessoa carregada.
        em_aberto = Atendimento.objects.filter(
            status='A', dt_alta__isnull=True,
            estabelecimento_id=estabelecimento_id,
        ).values_list('pessoa_id', flat=True)
        context['pessoas_sem_atendimento'] = Pessoa.objects.filter(
            status='A', classificacao_pessoa='paciente',
        ).exclude(pk__in=em_aberto).order_by('nome')[:100]

        return context


class AtendimentoCreateView(LoginRequiredMixin, CustomPermissionRequiredMixin, FilterObjectsByEstabelecimentoMixin, CreateView):
    permission_required = 'atendimentos.add_atendimento'
    template_name = "atendimentos/atendimento_cadastrar.html"
    form_class = AtendimentoCreateForm
    success_url = reverse_lazy("atendimento_listar")
    login_url = reverse_lazy('login')
    context_object_name = "atendimento_cadastrar"

    def get_initial(self):
        initial = super().get_initial()

        # verifica se o parâmetro success existe na URL
        success = self.request.GET.get('success')
        if success == '1':
            ultima_pessoa = Pessoa.objects.order_by('-id').first()
            if ultima_pessoa:
                initial['pessoa'] = ultima_pessoa.id

        # PRÉ-CARGA: pessoa clicada no modal “Pessoas sem Atendimento”.
        pessoa_id = self.request.GET.get('pessoa')
        if pessoa_id:
            pessoa = Pessoa.objects.filter(
                pk=pessoa_id, classificacao_pessoa='paciente',
                status='A').first()
            if pessoa:
                initial['pessoa'] = pessoa.pk
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['titulo'] = "Atendimentos"
        context['title'] = 'atendimento_cadastrar'

        estabelecimento_id = self.request.session.get("estabelecimento_id")
        if estabelecimento_id:
            context["estabelecimento"] = Estabelecimento.objects.get(
                pk=estabelecimento_id)
        else:
            context["estabelecimento"] = None

        context['cad_index'] = reverse_lazy('cadastros_index')
        context['list_index'] = reverse_lazy('atendimento_listar')
        # Estados para o SELETOR do modal de cidade (criação inline).
        from admin_cadastros.models import Estado
        context['estados_inline'] = Estado.objects.filter(
            status='A').order_by('uf')

        return context

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['usuario'] = self.request.user
        # Estabelecimento da sessão (regras de duplicidade do form).
        kwargs['estabelecimento_id'] = self.request.session.get(
            'estabelecimento_id')
        return kwargs

    def form_valid(self, form):
        if not self.request.user.is_authenticated:
            messages.warning(
                self.request, "Sua sessão expirou. Por favor, faça login novamente.")
            # Substitua 'login' pela sua URL de login
            return HttpResponseRedirect(reverse('login'))

        estabelecimento_id = self.request.session.get("estabelecimento_id")
        if estabelecimento_id:
            estabelecimento = Estabelecimento.objects.get(
                id=estabelecimento_id)
            form.instance.estabelecimento = estabelecimento
        else:
            messages.error(
                self.request, "Selecione um estabelecimento antes de criar um atendimento.")
            return self.form_invalid(form)

        # Duplicidade: só bloqueia atendimento aberto no MESMO estabelecimento
        # (a regra é por estabelecimento, como no clean do form).
        if Atendimento.objects.filter(
                pessoa=form.cleaned_data['pessoa'],
                estabelecimento_id=estabelecimento.id,
                dt_alta=None, status='A').exists():
            messages.error(
                self.request,
                'Registro não realizado, para novo atendimento gere alta no '
                'atendimento anterior')
            return self.form_invalid(form)

        try:
            # Salva o objeto Atendimento sem commit
            self.object = form.save(commit=False)
            self.object.us_registro = self.request.user  # Atribui o usuário da sessão
            self.object.save()  # Faz o commit no banco de dados
            form.save_m2m()  # Salva as relações ManyToMany

            messages.success(self.request, settings.MSG_ADD)
            # Redireciona para a URL de sucesso após salvar corretamente
            return HttpResponseRedirect(self.get_success_url())
        except IntegrityError as e:
            messages.error(
                self.request, 'Registro não realizado, já existe registro desta pessoa')
            return self.form_invalid(form)


class AtendimentoDetailView(LoginRequiredMixin, CustomPermissionRequiredMixin, FilterObjectsByEstabelecimentoMixin, DetailView):
    permission_required = 'atendimentos.view_atendimento'
    model = Atendimento
    template_name = "atendimentos/atendimento_detalhe.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'atendimento_detalhe'

        # Recupere o objeto Pessoa associado ao Atendimento
        pessoa = self.object.pessoa

        estabelecimento_id = self.request.session.get("estabelecimento_id")
        if estabelecimento_id:
            context["estabelecimento"] = Estabelecimento.objects.get(
                pk=estabelecimento_id)
        else:
            context["estabelecimento"] = None

        context['form'] = AtendimentoDetailForm(instance=self.object)
        context['titulo'] = "Atendimentos"
        context['pessoa_form'] = PessoaDetailForm(instance=pessoa)

        context['idade'] = calcular_idade(
            pessoa.dt_nascimento) if pessoa.dt_nascimento else ' '

        context['cad_index'] = reverse_lazy('cadastros_index')
        context['list_index'] = reverse_lazy('atendimento_listar')

        # Obter os parâmetros de filtro salvos na sessão
        saved_filters = self.request.session.get('atendimento_filters', {})

        if saved_filters:
            # Aplicar o filtro ao queryset de Atendimento
            atendimentos = AtendimentoFilter(
                saved_filters, queryset=Atendimento.objects.filter(estabelecimento_id=estabelecimento_id)).qs
        else:
            # Se não tiver filtro, use o critério do estabelecimento e do status
            atendimentos = Atendimento.objects.filter(
                estabelecimento_id=estabelecimento_id, status='A', dt_alta__isnull=True)

        ##################

        # Obter IDs para botoes anterior e proximo na navegacao do detalhe
        ids_a = list(atendimentos.values_list('id', flat=True))

        # O atendimento atual pode não estar no recorte filtrado (ex.: alta já
        # registrada, status inativo, filtro de sessão). Nesse caso não há
        # navegação anterior/próximo — nunca deixar `list.index` derrubar a tela.
        try:
            index = ids_a.index(self.object.id)
        except ValueError:
            index = None

        if index is None:
            proximo_id = None
            objeto_anterior_id = None
        else:
            # Obter o ID do próximo objeto
            proximo_id = ids_a[index + 1] if index < len(ids_a) - 1 else None
            # Obter o ID do objeto anterior
            objeto_anterior_id = ids_a[index - 1] if index > 0 else None

        # Obter o próximo objeto ou None se não existir
        proximo_objeto = Atendimento.objects.filter(
            id=proximo_id).first() if proximo_id else None

        # Obter o objeto anterior ou None se não existir
        objeto_anterior = Atendimento.objects.filter(
            id=objeto_anterior_id).first() if objeto_anterior_id else None

        context['proximo_objeto'] = proximo_objeto
        context['objeto_anterior'] = objeto_anterior
        # fim navegacao detalhe
        # Verificar se os arquivos existem no storage sem derrubar a tela
        # quando um anexo está ausente ou o storage está indisponível.
        def _anexo_existe(campo):
            if not campo:
                return False
            try:
                return default_storage.exists(str(campo))
            except Exception:
                return False

        context['anexo_um_exists'] = _anexo_existe(self.object.anexo_um)
        context['anexo_dois_exists'] = _anexo_existe(self.object.anexo_dois)
        context['anexo_tres_exists'] = _anexo_existe(self.object.anexo_tres)

        for numero, chave in ((1, 'um'), (2, 'dois'), (3, 'tres')):
            campo = getattr(self.object, f'anexo_{chave}', None)
            context[f'anexo_{chave}_url'] = (
                reverse('atendimento_anexo', args=[self.object.pk, numero])
                if campo and getattr(campo, 'name', None) else '')

        context['diagnostico_encaminhamento'] = self.object.diagnostico_encaminhamento.all()

        return context

    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            messages.error(
                self.request, 'Usuário não liberado para acessar registro de outro estabelecimento')
            return HttpResponseRedirect(reverse_lazy('prontuario_listar'))
        else:
            messages.warning(
                self.request, "Sua sessão expirou. Por favor, faça login novamente.")
            return redirect_to_login(self.request.get_full_path(), 'login')

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.warning(
                request, "Sua sessão expirou. Por favor, faça login novamente.")
            return redirect_to_login(self.request.get_full_path(), 'login')

        try:
            return super().dispatch(request, *args, **kwargs)
        except PermissionDenied:
            return self.handle_no_permission()


class AtendimentoUpdateView(LoginRequiredMixin, CustomPermissionRequiredMixin, FilterObjectsByEstabelecimentoMixin, UpdateView):
    permission_required = 'atendimentos.change_atendimento'
    model = Atendimento
    form_class = AtendimentoUpdateForm
    template_name = "atendimentos/atendimento_editar.html"
    success_url = reverse_lazy("atendimento_listar")
    context_object_name = "atendimento_editar"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['titulo'] = "Atendimentos"
        context['title'] = 'atendimento_editar'

        context['titulo'] = "Atendimentos"
        context['title'] = 'atendimento_editar'

        pessoa = self.object.pessoa

        estabelecimento_id = self.request.session.get("estabelecimento_id")
        if estabelecimento_id:
            context["estabelecimento"] = Estabelecimento.objects.get(
                pk=estabelecimento_id)
        else:
            context["estabelecimento"] = None
        context['cad_index'] = reverse_lazy('cadastros_index')
        context['list_index'] = reverse_lazy('atendimento_listar')
        context['pessoa_form'] = PessoaDetailForm(instance=pessoa)

        # URLs dos anexos calculadas de forma segura: um arquivo ausente ou
        # storage privado/indisponível não pode derrubar a edição com 500.
        for numero, chave in ((1, 'um'), (2, 'dois'), (3, 'tres')):
            campo = getattr(self.object, f'anexo_{chave}', None)
            context[f'anexo_{chave}_url'] = (
                reverse('atendimento_anexo', args=[self.object.pk, numero])
                if campo and getattr(campo, 'name', None) else '')

        return context

    def form_valid(self, form):

        if form.is_valid():
            form.instance.us_atualizacao = self.request.user
            form.instance.dt_atualizacao = timezone.now()
            response = super().form_valid(form)

            messages.success(self.request, settings.MSG_EDIT)
            return response
        else:
            # Se o formulário for inválido, retorne a resposta adequada aqui, como renderizar o template novamente com os erros.
            return self.form_invalid(form)


class AtendimentoAnexoView(
        LoginRequiredMixin, CustomPermissionRequiredMixin,
        FilterObjectsByEstabelecimentoMixin, View):
    """Serve o anexo do atendimento diretamente pelo storage.

    Evita depender da URL assinada do bucket (que pode falhar por permissão/
    credenciais) e funciona tanto em disco local quanto no GCS.
    """

    permission_required = 'atendimentos.view_atendimento'

    CAMPOS = {1: 'anexo_um', 2: 'anexo_dois', 3: 'anexo_tres'}

    def get(self, request, pk, numero):
        nome_campo = self.CAMPOS.get(numero)
        if not nome_campo:
            raise Http404('Anexo inexistente.')
        atendimento = get_object_or_404(
            Atendimento, pk=pk,
            estabelecimento_id=request.session.get('estabelecimento_id'))
        campo = getattr(atendimento, nome_campo, None)
        if not campo or not campo.name:
            raise Http404('Anexo inexistente.')
        try:
            from dominios.utils import abrir_anexo_seguro
            arquivo = abrir_anexo_seguro(campo)
            if not arquivo:
                raise Http404('Anexo indisponível no armazenamento.')
            return FileResponse(
                arquivo, as_attachment=False,
                filename=campo.name.rsplit('/', 1)[-1])
        except Http404:
            raise
        except Exception:
            raise Http404('Anexo indisponível no armazenamento.')


class AtendimentoDeleteView(LoginRequiredMixin, FilterObjectsByEstabelecimentoMixin, CustomPermissionRequiredMixin, DeleteView):
    permission_required = 'atendimentos.delete_atendimento'
    model = Atendimento
    template_name = "atendimentos/atendimento_excluir.html"
    success_url = reverse_lazy("atendimento_listar")

    def post(self, request, *args, **kwargs):
        atendimento = self.get_object()

        if not request.user.is_authenticated:
            messages.warning(
                request, "Sua sessão expirou. Por favor, faça login novamente.")
            return HttpResponseRedirect(reverse('login'))

        try:
            response = super().post(request, *args, **kwargs)
            messages.success(
                request, f"Atendimento {atendimento.id} excluído com sucesso.")
            return redirect('atendimento_listar')
        except ProtectedError:
            messages.error(
                request, f"Erro ao excluir o atendimento '{atendimento.id}'. O atendimento está protegido por referências a outros objetos.")
            return redirect('atendimento_listar')
        except Exception as e:
            messages.error(
                request, f"Erro ao excluir o atendimento '{atendimento.id}': {str(e)}")
            return redirect('atendimento_listar')


class PessoaCreateView(LoginRequiredMixin, FilterObjectsByEstabelecimentoMixin, CustomPermissionRequiredMixin, CreateView):
    permission_required = ['atendimentos.add_atendimento']
    template_name = "cadastros/pessoa_cadastrar.html"
    form_class = PessoaForm
    success_url = reverse_lazy("atendimento_cadastrar")
    login_url = reverse_lazy('login')
    context_object_name = "pessoa_cadastrar"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['titulo'] = 'Pessoas'
        context['title'] = 'pessoa_cadastrar'

        estabelecimento_id = self.request.session.get("estabelecimento_id")
        if estabelecimento_id:
            context["estabelecimento"] = Estabelecimento.objects.get(
                pk=estabelecimento_id)
        else:
            context["estabelecimento"] = None

        context['cad_index'] = reverse_lazy('cadastros_index')
        context['list_index'] = reverse_lazy('atendimento_listar')
        # Estados para o SELETOR do modal de cidade (criação inline).
        from admin_cadastros.models import Estado
        context['estados_inline'] = Estado.objects.filter(
            status='A').order_by('uf')

        return context

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['usuario'] = self.request.user
        return kwargs

    # Sobrescreve form_valid para tratar o formulário válido.
    def form_valid(self, form):

        # Salvando o objeto Pessoa sem commit para adicionar informações adicionais.
        us = self.request.user

        pessoa = form.save(commit=False)

        pessoa.us_registro = self.request.user

        try:
            pessoa.save()  # Tentativa de salvar o objeto no banco de dados.
            # Mensagem de sucesso se a operação for bem-sucedida.
        except Exception as e:
            # Mensagem de erro se a operação falhar.
            messages.error(self.request, f"Erro ao salvar: {e}")
            return self.form_invalid(form)

        self.success_url = reverse_lazy('atendimento_cadastrar') + '?success=1'
        messages.success(self.request, settings.MSG_ADD)
        return super().form_valid(form)

    def form_invalid(self, form):
        # Exibindo erros do formulário no console para depuração.
        print("Erros do formulário:", form.errors)

        # Você também pode adicionar esses erros como mensagens para o usuário.
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(self.request, f"{field}: {error}")

        return super().form_invalid(form)


def obter_cidades(request):
    estado_id = request.GET.get('estado_id')
    cidades = Cidade.objects.filter(estado_id=estado_id).values('id', 'cidade')
    return JsonResponse({'cidades': list(cidades)})


# ---------------------------------------------------------------------------
# CRIAÇÃO INLINE (AJAX) — pessoa, CID e cidade, a partir da tela de
# atendimento. Quem tem permissão de ATENDIMENTO já está liberado (mesma
# permissão dos cadastros, revisada no AGENTS.md).
# ---------------------------------------------------------------------------
from django.http import JsonResponse
from django.views.decorators.http import require_POST


class InlinePessoaCreateView(LoginRequiredMixin, View):
    """Cria uma PESSOA via AJAX e devolve JSON {id, texto}.

    `classificacao` define o tipo: 'paciente' (campo pessoa do atendimento)
    ou 'familiar' (pessoa_entrega_documentos). A permissão é a do
    ATENDIMENTO (quem cadastra atendimento pode cadastrar a pessoa).
    """

    def post(self, request):
        if not request.user.has_perm('atendimentos.add_atendimento'):
            return JsonResponse({'erro': 'Sem permissão.'}, status=403)
        nome = (request.POST.get('nome') or '').strip()
        classificacao = request.POST.get('classificacao') or 'paciente'
        if classificacao not in ('paciente', 'responsavel'):
            classificacao = 'paciente'
        if not nome:
            return JsonResponse({'erro': 'Informe o nome da pessoa.'},
                                status=400)
        cpf = (request.POST.get('cpf') or '').strip()
        duplicada = Pessoa.objects.filter(
            status='A', classificacao_pessoa=classificacao, nome__iexact=nome)
        if cpf:
            duplicada = duplicada.filter(cpf=cpf)
        pessoa = duplicada.first()
        if pessoa is None:
            # A Pessoa NÃO tem estabelecimento (é global). Os campos de DATA
            # do model têm `default=''` (bugado): precisam vir EXPLICITAMENTE
            # como None, senão o INSERT tenta gravar '' numa DateField.
            pessoa = Pessoa(
                nome=nome,
                cpf=cpf or None,
                # RG tem unique=True: vazio deve ser NULL (duas pessoas com
                # rg='' violariam a constraint).
                rg=None,
                classificacao_pessoa=classificacao,
                sexo=request.POST.get('sexo') or 'f',
                nacionalidade='b',
                alergico='N',
                dt_nascimento=None,
                us_registro_id=request.user.pk,
                dt_registro=timezone.now(),
                status='A',
            )
            pessoa.full_clean()
            pessoa.save()
        return JsonResponse({'id': pessoa.pk,
                             'texto': f'{pessoa.nome}'
                                      + (f' (CPF {pessoa.cpf})'
                                         if pessoa.cpf else '')})


class InlineCidCreateView(LoginRequiredMixin, View):
    """Cria um CID/diagnóstico via AJAX (mesma permissão do atendimento)."""

    def post(self, request):
        if not request.user.has_perm('atendimentos.add_atendimento'):
            return JsonResponse({'erro': 'Sem permissão.'}, status=403)
        from admin_cadastros_assistenciais.models import CID
        codigo = (request.POST.get('codigo') or '').strip()
        descricao = (request.POST.get('descricao') or '').strip()
        if not codigo or not descricao:
            return JsonResponse(
                {'erro': 'Informe o código e a descrição do CID.'},
                status=400)
        cid = CID.objects.filter(codigo__iexact=codigo).first()
        if cid is None:
            cid = CID.objects.create(codigo=codigo, descricao=descricao,
                                     us_registro_id=request.user.pk,
                                     status='A')
        return JsonResponse({'id': cid.pk,
                             'texto': f'{cid.codigo} — {cid.descricao}'})


class InlineCidadeCreateView(LoginRequiredMixin, View):
    def get(self, request):
        """Lista de estados para o SELETOR do modal (opção “novo estado”
        entra como uf=NOVO)."""
        if not request.user.has_perm('atendimentos.add_atendimento'):
            return JsonResponse({'erro': 'Sem permissão.'}, status=403)
        from admin_cadastros.models import Estado
        estados = [{'id': e.pk, 'uf': e.uf, 'nome': e.estado}
                   for e in Estado.objects.filter(status='A').order_by('uf')]
        return JsonResponse({'estados': estados})
    """Cria CIDADE via AJAX; se o estado não existir, cria o ESTADO antes
    (mesma permissão do atendimento)."""

    def post(self, request):
        if not request.user.has_perm('atendimentos.add_atendimento'):
            return JsonResponse({'erro': 'Sem permissão.'}, status=403)
        from admin_cadastros.models import Cidade, Estado
        cidade_nome = (request.POST.get('cidade') or '').strip()
        estado_pk = request.POST.get('estado_pk')
        uf = (request.POST.get('uf') or '').strip().upper()
        estado_nome = (request.POST.get('estado') or '').strip()
        if not cidade_nome:
            return JsonResponse({'erro': 'Informe a cidade.'}, status=400)
        estado = None
        if estado_pk and estado_pk != '__novo__':
            estado = Estado.objects.filter(pk=estado_pk).first()
        if estado is None:
            if not uf:
                return JsonResponse(
                    {'erro': 'Informe a UF do novo estado.'}, status=400)
            estado = Estado.objects.filter(uf__iexact=uf).first()
            if estado is None:
                if not estado_nome:
                    return JsonResponse(
                        {'erro': 'Estado não existe: informe o nome do '
                                 'estado para cadastrá-lo junto.'},
                        status=400)
                estado = Estado.objects.create(
                    uf=uf, estado=estado_nome,
                    us_registro_id=request.user.pk, status='A')
        cidade = Cidade.objects.filter(
            cidade__iexact=cidade_nome, estado=estado).first()
        if cidade is None:
            cidade = Cidade.objects.create(cidade=cidade_nome, estado=estado,
                                           us_registro_id=request.user.pk,
                                           status='A')
        return JsonResponse({'id': cidade.pk,
                             'texto': f'{cidade.cidade} — {estado.uf}'})
