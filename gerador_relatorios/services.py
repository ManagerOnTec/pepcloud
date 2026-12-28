"""Introspecção, montagem da query e geração do PDF (tela própria, sem admin).

Tudo é SELECIONÁVEL: ``introspeccao_modelo`` devolve a estrutura consumida
pelo montador (campos, FKs com os campos da FK, campos numéricos, campos
excluíveis e, para exclusões, os VALORES existentes no banco). O usuário
nunca digita nada além de títulos/rodapé/fórmula.
"""
from decimal import Decimal, InvalidOperation
import ast
import operator
import re

from django.db import models as dj
from django.utils import timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table,
    TableStyle)

APP_LABELS_PERMITIDOS = (
    'admin_pagamentos', 'admin_faturas', 'admin_financeiro',
    'admin_tesouraria', 'admin_cadastros', 'admin_cadastros_financeiros',
    'admin_estoques', 'admin_relatorios', 'atendimentos', 'prontuarios',
    'agenda_pacientes', 'gestao_pessoas', 'gestao_leitos',
    'documentos_legais', 'atas', 'oficios', 'orcamentos',
)

OPERADOR_LOOKUP = {'=': 'exact', '!=': 'exact', 'contem': 'icontains'}
OPS_ARITMETICAS = {
    ast.Add: operator.add, ast.Sub: operator.sub,
    ast.Mult: operator.mul, ast.Div: operator.truediv,
}


def apps_disponiveis():
    from django.apps import apps
    lista = []
    for app_label in APP_LABELS_PERMITIDOS:
        try:
            apps.get_app_config(app_label)
        except LookupError:
            continue
        lista.append(app_label)
    return lista


def modelos_disponiveis(app_label):
    from django.apps import apps
    try:
        configuracao = apps.get_app_config(app_label)
    except LookupError:
        return []
    resultado = []
    for modelo in configuracao.get_models():
        if modelo._meta.abstract or modelo._meta.proxy:
            continue
        resultado.append(modelo.__name__)
    return sorted(resultado)


def _tipo_campo(campo):
    if isinstance(campo, (dj.DecimalField, dj.FloatField, dj.IntegerField)):
        return 'numero'
    if isinstance(campo, dj.DateField) and not isinstance(campo, dj.DateTimeField):
        return 'data'
    if isinstance(campo, dj.BooleanField):
        return 'booleano'
    return 'texto'


def introspeccao_modelo(modelo):
    """Estrutura para o montador: tudo selecionável, nada digitado."""
    campos, fks, numericos = [], [], []
    for campo in modelo._meta.get_fields():
        if getattr(campo, 'auto_created', False) and not campo.concrete:
            continue
        if isinstance(campo, dj.ForeignKey):
            opcoes_fk = [
                {'valor': 'pk', 'rotulo': 'Chave (pk)'},
                {'valor': '__str__', 'rotulo': 'Representação (nome)'},
            ]
            for campo_rel in campo.related_model._meta.concrete_fields:
                if campo_rel.primary_key:
                    continue
                opcoes_fk.append(
                    {'valor': campo_rel.name,
                     'rotulo': str(campo_rel.verbose_name)})
            fks.append({
                'campo': campo.name,
                'rotulo': str(campo.verbose_name),
                'modelo_rel': campo.related_model.__name__,
                'opcoes': opcoes_fk,
            })
        elif campo.concrete and not campo.primary_key:
            tipo = _tipo_campo(campo)
            item = {'campo': campo.name, 'rotulo': str(campo.verbose_name),
                    'tipo': tipo}
            campos.append(item)
            if tipo == 'numero':
                numericos.append(item)
    return {'campos': campos, 'fks': fks, 'numericos': numericos,
            'excluiveis': _excluiveis(modelo)}


def _excluiveis(modelo):
    """Campos nos quais itens podem ser EXCLUÍDOS, com os valores existentes.

    Regra do requisito: classe, classificação de pagamento e faturamento
    podem ter itens escolhidos para NÃO compor o relatório.
    """
    resultado = []
    nome = modelo.__name__.lower()
    if 'classepagamento' in nome:
        resultado.append(('descricao', 'Classe de pagamento'))
    elif 'classificacaofornecedor' in nome:
        resultado.append(('descricao', 'Classificação'))
    elif 'fatura' in nome:
        resultado.append(('cliente', 'Cliente'))
    for campo in modelo._meta.get_fields():
        if isinstance(campo, dj.ForeignKey):
            rel = campo.related_model.__name__.lower()
            if 'classepagamento' in rel:
                resultado.append((campo.name, 'Classe de pagamento'))
            elif 'classificacaofornecedor' in rel:
                resultado.append((campo.name, 'Classificação'))
    # Valores existentes (pk + descrição) para o select do montador
    excluiveis = []
    for nome_campo, rotulo in resultado:
        try:
            campo = modelo._meta.get_field(nome_campo)
        except dj.FieldDoesNotExist:
            continue
        if isinstance(campo, dj.ForeignKey):
            queryset = campo.related_model.objects.filter(
                status='A') if hasattr(campo.related_model, 'status') \
                else campo.related_model.objects.all()
            valores = [{'pk': str(obj.pk),
                        'texto': str(obj)[:120]} for obj in queryset[:500]]
        else:
            valores = [{'pk': valor, 'texto': str(valor)} for valor in
                       modelo.objects.order_by().values_list(
                           nome_campo, flat=True).distinct()[:500]
                       if valor not in (None, '')]
        excluiveis.append({'campo': nome_campo, 'rotulo': rotulo,
                           'valores': valores})
    return excluiveis


def _valor_numerico(valor):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal('0')


def _imagem_bytes(arquivo):
    """Lê uma imagem do storage (local/GCS) sem depender de .path;"""
    if not arquivo or not getattr(arquivo, 'name', None):
        return None
    try:
        with arquivo.open('rb') as arq:
            return arq.read()
    except Exception:
        return None


def _avaliar_formula(formula, linha):
    """Fórmula aritmética (+ - * /) avaliada por AST — nunca eval."""
    nomes = re.findall(r'[A-Za-z_][A-Za-z_0-9]*', formula or '')
    ambiente = {nome: _valor_numerico(linha.get(nome, 0)) for nome in nomes}
    arvore = ast.parse(formula or '0', mode='eval')

    def _avaliar(no):
        if isinstance(no, ast.Expression):
            return _avaliar(no.body)
        if isinstance(no, ast.Constant) and isinstance(no.value, (int, float)):
            return Decimal(str(no.value))
        if isinstance(no, ast.BinOp) and type(no.op) in OPS_ARITMETICAS:
            return OPS_ARITMETICAS[type(no.op)](_avaliar(no.left), _avaliar(no.right))
        if isinstance(no, ast.Name):
            return ambiente.get(no.id, Decimal('0'))
        if isinstance(no, ast.UnaryOp) and isinstance(no.op, (ast.UAdd, ast.USub)):
            valor = _avaliar(no.operand)
            return valor if isinstance(no.op, ast.UAdd) else -valor
        raise ValueError(f'Operação não suportada na fórmula: {formula!r}')

    return _avaliar(arvore)


def _campo_legitimo(modelo, campo):
    """True se 'campo' existe no modelo (evita FieldError com valor estranho)."""
    try:
        modelo._meta.get_field(campo)
        return True
    except Exception:
        return False


def gerar_dados(relatorio):
    """Monta colunas/linhas/totais a partir dos MODELS de configuração."""
    modelo = relatorio.modelo
    queryset = modelo.objects.all()

    for filtro in relatorio.filtros_rel.all():
        campo, valor = filtro.campo, (filtro.valor or '').strip()
        if not campo or valor == '' or not _campo_legitimo(modelo, campo):
            continue
        if filtro.operador == 'contem':
            queryset = queryset.filter(**{f'{campo}__icontains': valor})
        elif filtro.operador == '!=':
            queryset = queryset.exclude(**{f'{campo}__exact': valor})
        else:
            lookup = OPERADOR_LOOKUP.get(filtro.operador, 'exact')
            queryset = queryset.filter(**{f'{campo}__{lookup}': valor})

    for exclusao in relatorio.exclusoes_rel.all():
        if exclusao.campo and exclusao.valor:
            queryset = queryset.exclude(
                **{f'{exclusao.campo}__pk': exclusao.valor})

    colunas, anotacoes = [], {}
    for item in relatorio.campos_rel.all():
        nome = item.campo
        fk_campo = item.fk_campo
        if not _campo_legitimo(modelo, nome):
            continue  # campo inexistente no modelo: pula sem quebrar
        if fk_campo and fk_campo not in ('', 'pk'):
            if fk_campo == '__str__':
                colunas.append({'nome': nome, 'rotulo': item.rotulo,
                                'fk': 'str', 'campo_orig': nome,
                                'campo': nome})
            else:
                anotacoes[f'rl_{nome}'] = dj.F(nome + '__' + fk_campo)
                colunas.append({'nome': f'rl_{nome}', 'rotulo': item.rotulo,
                                'fk': 'campo', 'campo_orig': nome,
                                'campo': nome})
        else:
            colunas.append({'nome': nome, 'rotulo': item.rotulo})
    if anotacoes:
        queryset = queryset.annotate(**anotacoes)

    for operacao in relatorio.operacoes_rel.all():
        colunas.append({'nome': operacao.nome,
                        'rotulo': operacao.rotulo or operacao.nome,
                        'formula': operacao.formula})

    linhas = []
    for objeto in queryset:
        linha = {}
        for coluna in colunas:
            if 'formula' in coluna:
                linha[coluna['nome']] = _avaliar_formula(
                    coluna['formula'], linha)
            else:
                valor = getattr(objeto, coluna['campo_orig'], None) \
                    if coluna.get('fk') == 'str' \
                    else getattr(objeto, coluna['nome'], '')
                linha[coluna['nome']] = valor
        linhas.append(linha)

    totalizar = {item.campo for item in relatorio.campos_rel.filter(
        totalizar=True)} | {op.nome for op in
        relatorio.operacoes_rel.filter(totalizar=True)}
    totais = {}
    for coluna in colunas:
        if coluna['nome'] in totalizar:
            totais[coluna['nome']] = sum(
                (_valor_numerico(linha.get(coluna['nome'], 0))
                 for linha in linhas), Decimal('0'))
    return colunas, linhas, totais


# ------------------------------------------------------------------ #
# PDF
# ------------------------------------------------------------------ #
def _formatar(valor):
    if isinstance(valor, Decimal):
        return f'{valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    if hasattr(valor, 'strftime'):
        return valor.strftime('%d/%m/%Y')
    if valor is None:
        return ''
    return str(valor)


def gerar_pdf(relatorio, response):
    """Gera o PDF no ``response`` (HttpHttpResponse-like .write())."""
    orientacao = landscape(A4) if relatorio.orientacao_paisagem else A4
    documento = SimpleDocTemplate(
        response, pagesize=orientacao,
        leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=25 * mm, bottomMargin=22 * mm,
        title=relatorio.titulo or relatorio.nome, author='PEP Cloud')

    estilos = getSampleStyleSheet()
    estilo_titulo = ParagraphStyle(
        'TituloRelatorio', parent=estilos['Heading1'], fontSize=14,
        spaceAfter=6 * mm, alignment=1)
    titulo = relatorio.titulo or relatorio.nome
    historia = [Paragraph(titulo, estilo_titulo)]

    if relatorio.imagem and relatorio.imagem_posicao == 'B':
        try:
            imagem_bytes = _imagem_bytes(relatorio.imagem)
            if imagem_bytes:
                historia.append(
                    RLImage(imagem_bytes, width=60 * mm, height=30 * mm))
                historia.append(Spacer(1, 4 * mm))
        except Exception:
            pass

    colunas, linhas, totais = gerar_dados(relatorio)
    if not colunas:
        raise ValueError(
            'Nenhuma coluna configurada. Abra o relatório em Montar e '
            'adicione pelo menos uma coluna antes de gerar o PDF.')
    dados = [[coluna['rotulo'] for coluna in colunas]]
    for linha in linhas:
        dados.append([_formatar(linha.get(c['nome'], '')) for c in colunas])
    if totais:
        dados.append([
            _formatar(totais[coluna['nome']])
            if coluna['nome'] in totais else ''
            for coluna in colunas])

    tabela = Table(dados, repeatRows=1)
    estilo_tabela = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#34495e')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2),
         [colors.white, colors.HexColor('#f5f6fa')]),
    ]
    if totais:
        estilo_tabela += [
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#e8eaf0')),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ]
    tabela.setStyle(TableStyle(estilo_tabela))
    historia.append(tabela)

    def _cabecalho_rodape(canvas, doc):
        canvas.saveState()
        largura, altura = doc.pagesize
        if relatorio.logo:
            try:
                logo_bytes = _imagem_bytes(relatorio.logo)
                if logo_bytes:
                    canvas.drawImage(logo_bytes, 15 * mm,
                                     altura - 20 * mm, width=22 * mm,
                                     height=12 * mm,
                                     preserveAspectRatio=True)
            except Exception:
                pass
        if relatorio.imagem and relatorio.imagem_posicao == 'F':
            try:
                imagem_bytes = _imagem_bytes(relatorio.imagem)
                if imagem_bytes:
                    canvas.drawImage(imagem_bytes,
                                     largura - 40 * mm, 8 * mm,
                                     width=22 * mm, height=12 * mm,
                                     preserveAspectRatio=True)
            except Exception:
                pass
        canvas.setFont('Helvetica', 7)
        canvas.setFillColor(colors.HexColor('#555555'))
        rodape_y = 10 * mm
        if relatorio.rodape_esquerda:
            canvas.drawString(15 * mm, rodape_y, relatorio.rodape_esquerda)
        if relatorio.rodape_centro:
            canvas.drawCentredString(largura / 2, rodape_y,
                                     relatorio.rodape_centro)
        if relatorio.rodape_direita:
            canvas.drawRightString(largura - 15 * mm, rodape_y,
                                   relatorio.rodape_direita)
        canvas.drawCentredString(
            largura / 2, 6 * mm,
            f'Página {doc.page} — {timezone.localdate().strftime("%d/%m/%Y")}')
        canvas.restoreState()

    documento.build(historia, onFirstPage=_cabecalho_rodape,
                   onLaterPages=_cabecalho_rodape)
    return response
