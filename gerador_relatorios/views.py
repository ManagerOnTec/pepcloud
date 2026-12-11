"""Telas PRÓPRIAS do Gerador de Relatórios (cadindex — sem Admin).

Fluxo: ``relatorios_listar`` (cartões + cadastrar) → ``relatorio_cadastrar``
(modelo de origem selecionável) → ``relatorio_montar`` (tudo selecionável:
campos, campo da FK, filtros com operador escolhido, exclusões com valores
carregados do banco, operações, aparência) → ``relatorio_gerar`` (PDF).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
import json

from admin_cadastros.models import Estabelecimento
from dominios.utils import avisar_filtros_aplicados
from .forms import RelatorioForm
from .models import RelatorioPersonalizado
from .services import (
    gerar_pdf, introspeccao_modelo, modelos_disponiveis)


def _contexto_base(request, titulo):
    """Contexto PADRÃO das CBVs (equivalente ao ``get_context_data`` do
    atendimento_listar): título, estabelecimento da sessão (exibido no
    header e no nav), e os índices usados pelo menul/base:

    - ``cad_index`` — volta ao cadindex (botão superior esquerdo, "Fechar");
    - ``list_index`` — volta à listagem da função ("Lista de Relatórios").
    """
    estabelecimento_id = request.session.get('estabelecimento_id')
    return {
        # IMPORTANTE: 'title'/'titulo' = nome da TELA (cabeçalho/h1);
        # 'func' = nome FIXO do módulo exibido no func-menu (_nav.html) —
        # sempre "Gerador de Relatórios", em listar/novo/montar/editar.
        # NÃO definir 'mostrar_nav' — o nav aparece quando "not mostrar_nav".
        'title': titulo,
        'titulo': titulo,
        'func': 'Gerador de Relatórios',
        'breadcrumb': [('Início', '/'), ('Gerador de Relatórios', None)],
        'estabelecimento': (
            Estabelecimento.objects.filter(pk=estabelecimento_id).first()
            if estabelecimento_id else None),
        'cad_index': reverse_lazy('cadastros_index'),
        'list_index': reverse('relatorios_listar'),
    }


@login_required
def relatorios_listar(request):
    """Listagem padrão: menul com filtro por nome (sessão), Filtrar/Limpar.

    Padrão ``atendimento_listar``: filtros na sessão, ``limpar`` reseta,
    contexto com estabelecimento e links do módulo.
    """
    params = request.GET.copy()
    if 'limpar' in params:
        request.session.pop('gerador_relatorios_filters', None)
        params = {}
    elif params:
        request.session['gerador_relatorios_filters'] = {
            k: v for k, v in params.items() if k != 'limpar'}
    elif 'gerador_relatorios_filters' in request.session:
        params = request.session['gerador_relatorios_filters'].copy()

    relatorios = RelatorioPersonalizado.objects.all().order_by('nome')
    busca = (params.get('busca') or '').strip()
    if busca:
        relatorios = relatorios.filter(nome__icontains=busca)
        # UI/UX: avisa que a listagem está recortada pelos filtros aplicados.
        avisar_filtros_aplicados(request, {'busca': busca})

    contexto = _contexto_base(request, 'Lista de Relatórios')
    estabelecimento_id = request.session.get('estabelecimento_id')
    contexto.update({
        'relatorios': relatorios,
        'busca': busca,
    })
    return render(request, 'gerador_relatorios/relatorios_listar.html',
                  contexto)


@login_required
def relatorio_cadastrar(request):
    if request.method == 'POST':
        form = RelatorioForm(request.POST, request.FILES)
        if form.is_valid():
            relatorio = form.save(commit=False)
            relatorio.us_registro = request.user
            relatorio.save()
            messages.success(
                request, f'Relatório “{relatorio.nome}” criado. Agora '
                'monte as colunas, filtros e a aparência.')
            return redirect('relatorio_montar', pk=relatorio.pk)
    else:
        form = RelatorioForm()
    contexto = _contexto_base(request, 'Novo Relatório')
    contexto.update({
        'form': form,
        'apps': [app for app in __import__(
            'gerador_relatorios.services', fromlist=['apps_disponiveis'])
            .apps_disponiveis()],
    })
    return render(request, 'gerador_relatorios/relatorio_form.html', contexto)


@login_required
def relatorio_editar(request, pk):
    relatorio = get_object_or_404(RelatorioPersonalizado, pk=pk)
    if request.method == 'POST':
        form = RelatorioForm(request.POST, request.FILES, instance=relatorio)
        if form.is_valid():
            relatorio = form.save(commit=False)
            relatorio.us_atualizacao = request.user
            relatorio.save()
            messages.success(request, 'Relatório atualizado.')
            return redirect('relatorio_montar', pk=relatorio.pk)
    else:
        form = RelatorioForm(instance=relatorio)
    contexto = _contexto_base(request, f'Editar: {relatorio.nome}')
    contexto.update({'form': form, 'relatorio': relatorio})
    return render(request, 'gerador_relatorios/relatorio_form.html', contexto)


@login_required
def relatorio_excluir(request, pk):
    relatorio = get_object_or_404(RelatorioPersonalizado, pk=pk)
    if request.method == 'POST':
        nome = relatorio.nome
        relatorio.delete()
        messages.success(
            request, f'Relatório “{nome}” excluído.')
    return redirect('relatorios_listar')


@login_required
def modelos_do_app(request, app):
    """JSON para o select de MODELO carregar ao trocar o módulo."""
    return JsonResponse({'modelos': modelos_disponiveis(app)})


@login_required
def introspeccao(request, pk):
    """JSON do modelo: campos, FKs (+opções da FK), numéricos, excluíveis."""
    relatorio = get_object_or_404(RelatorioPersonalizado, pk=pk)
    return JsonResponse(introspeccao_modelo(relatorio.modelo))


@login_required
def relatorio_montar(request, pk):
    """Montador 100% por seleção: campos/FKs/filtros/exclusões/operações."""
    relatorio = get_object_or_404(RelatorioPersonalizado, pk=pk)
    if request.method == 'POST':
        return _salvar_montador(request, relatorio)
    contexto = _contexto_base(request, f'Montar: {relatorio.nome}')
    # Configuração JÁ salva — o montador inicia com ela (para parecer salva).
    configuracao = {
        'campos': [
            {'campo': i.campo, 'rotulo': i.rotulo, 'fk_campo': i.fk_campo,
             'totalizar': i.totalizar}
            for i in relatorio.campos_rel.all()],
        'filtros': [
            {'campo': f.campo, 'operador': f.operador, 'valor': f.valor}
            for f in relatorio.filtros_rel.all()],
        'operacoes': [
            {'nome': o.nome, 'rotulo': o.rotulo, 'formula': o.formula,
             'totalizar': o.totalizar}
            for o in relatorio.operacoes_rel.all()],
        'exclusoes': [
            {'campo': e.campo, 'valor': e.valor}
            for e in relatorio.exclusoes_rel.all()],
    }
    contexto.update({
        'relatorio': relatorio,
        'introspeccao': introspeccao_modelo(relatorio.modelo),
        # JSON válido (aspas duplas) para o JSON.parse do montador
        'introspeccao_json': json.dumps(
            introspeccao_modelo(relatorio.modelo)),
        'configuracao_json': json.dumps(configuracao),
    })
    return render(request, 'gerador_relatorios/relatorio_montar.html',
                  contexto)


def _salvar_montador(request, relatorio):
    """Grava a configuração vinda do montador (POST normal ou fetch)."""
    acao = request.POST.get('acao', 'salvar')

    # O montador envia os nomes COM sufixo [] (ex.: 'rotulo[]'). Aceitar as
    # duas formas — com e sem colchetes — e sempre do MESMO jeito, para que
    # os índices batam entre as listas paralelas.
    def coletar(prefixo):
        valores = request.POST.getlist(f'{prefixo}[]')
        if not valores:
            valores = request.POST.getlist(prefixo)
        return valores

    def valor_em(prefixo, indice):
        """Valor i-ésimo da lista paralela (com ou sem []), ou ''."""
        valores = coletar(prefixo)
        return valores[indice] if indice < len(valores) else ''

    try:
        # ---- colunas --------------------------------------------------
        relatorio.campos_rel.all().delete()
        for i, campo in enumerate(coletar('campo')):
            relatorio.campos_rel.create(
                campo=campo,
                rotulo=valor_em('rotulo', i) or campo,
                fk_campo=valor_em('fk_campo', i) or '',
                totalizar=valor_em('totalizar', i) == '1',
                ordem=i)
        # ---- filtros --------------------------------------------------
        relatorio.filtros_rel.all().delete()
        for i, campo in enumerate(coletar('f_campo')):
            if campo:
                relatorio.filtros_rel.create(
                    campo=campo,
                    operador=valor_em('f_operador', i) or '=',
                    valor=valor_em('f_valor', i) or '')
        # ---- operações -------------------------------------------------
        relatorio.operacoes_rel.all().delete()
        for i, nome in enumerate(coletar('op_nome')):
            formula = valor_em('op_formula', i)
            if nome and formula:
                relatorio.operacoes_rel.create(
                    nome=nome,
                    rotulo=valor_em('op_rotulo', i) or nome,
                    formula=formula,
                    totalizar=valor_em('op_totalizar', i) == '1',
                    ordem=i)
        # ---- exclusões --------------------------------------------------
        relatorio.exclusoes_rel.all().delete()
        for i, campo in enumerate(coletar('ex_campo')):
            valor = valor_em('ex_valor', i)
            if campo and valor:
                relatorio.exclusoes_rel.create(campo=campo, valor=valor)
    except Exception as erro:
        # Erro SEMPRE com mensagem amigável — nunca 500 nem JSON cru na tela.
        messages.error(
            request, f'Não foi possível salvar a configuração: {erro}. '
            'Revise as seleções do montador e tente novamente.')
        return redirect('relatorio_montar', pk=relatorio.pk)
    messages.success(request, 'Configuração salva. Gere o PDF na listagem.')
    return redirect('relatorios_listar')


@login_required
def relatorio_gerar(request, pk):
    relatorio = get_object_or_404(RelatorioPersonalizado, pk=pk)
    resposta = HttpResponse(content_type='application/pdf')
    resposta['Content-Disposition'] = (
        f'inline; filename="{relatorio.nome}.pdf"')
    try:
        return gerar_pdf(relatorio, resposta)
    except Exception as erro:
        messages.error(
            request, f'Não foi possível gerar o PDF: {erro}. Revise a '
            'configuração do relatório e tente novamente.')
        return redirect('relatorio_montar', pk=relatorio.pk)
