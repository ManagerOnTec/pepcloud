import os
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4

from io import BytesIO

from admin_relatorios.rel_header import genHeaderRel
from admin_relatorios.rel_dados_pessoais import genDadosPessoaisRel
from admin_relatorios.rel_paragrafos import genParagrafosRel
from admin_relatorios.rel_assinatura import genAssinaturaRel
from admin_relatorios.rel_footer import genFooterRel
from admin_relatorios.rel_usuario import genDadosUsuarioRel
from admin_relatorios.rel_dados_obj import genDadosObjRel

from pepcloud import settings
from atendimentos.models import Atendimento
from contas.models import Perfil

from reportlab.lib.units import mm, cm
from reportlab.lib import colors
from reportlab.platypus import Table, TableStyle, SimpleDocTemplate, Frame, PageTemplate, Image
from admin_relatorios.utils import assinar_pdf
from admin_cadastros.utils import extrair_iniciais
from admin_cadastros_assistenciais.utils import get_dados_profissional
import html
import re
from admin_relatorios.models import GerenciadorRelatorioGeral, GerenciadorRelatorioPersonalizado

from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph
from django.utils import timezone

from prontuarios.models import ProdutoPrescricao, Adep
from django.db.models import Q


INLINE_REPORT_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png'}
REPORT_IMAGE_FIELDS = {
    'evolucao': 'anexo_evolucao',
    'exame': 'anexo_exame',
    'atas': 'anexo',
    'oficios': 'anexo',
    'orcamentos': 'anexo',
}

# Mapeia o nome da classe do modelo para a chave usada em
# GerenciadorRelatorioPersonalizado.relatorio (dominios.choices.relatorios_choices).
# Sem isso, obj.__class__.__name__.lower() gera 'sinaisvitais', 'planocuidados' e
# 'perdasganhos', que nunca casam com as opções 'sinais_vitais', 'plano_cuidados'
# e 'perdas_ganhos' do gerenciador personalizado - e o PDF caía no relatório geral.
RELATORIO_CHAVE_POR_MODELO = {
    'sinaisvitais': 'sinais_vitais',
    'planocuidados': 'plano_cuidados',
    'perdasganhos': 'perdas_ganhos',
}


def _chave_relatorio_personalizado(nome_modelo):
    """Chave de GerenciadorRelatorioPersonalizado.relatorio para o modelo."""
    return RELATORIO_CHAVE_POR_MODELO.get(nome_modelo, nome_modelo)


def _is_supported_report_image(file_name):
    if not file_name:
        return False

    return os.path.splitext(str(file_name).lower())[1] in INLINE_REPORT_IMAGE_EXTENSIONS


def _resolve_report_image_path(obj, nome_modelo):
    """Retorna um stream com a imagem anexada (bytes do storage).

    Funciona em disco local e no GCS/Cloud Run, onde `.path` não existe.
    """
    from io import BytesIO

    field_name = REPORT_IMAGE_FIELDS.get(nome_modelo)
    if not field_name:
        return None

    file_field = getattr(obj, field_name, None)
    if not file_field or not getattr(file_field, 'name', None):
        return None

    if not _is_supported_report_image(file_field.name):
        return None

    try:
        with file_field.open('rb') as arquivo:
            dados = arquivo.read()
        if not dados:
            return None
        return BytesIO(dados)
    except Exception:
        return None


def _montar_texto_exame(vardin):
    tipo_exame = str(vardin.tipo_exame)
    partes = [f'Tipo de exame: {tipo_exame}', html.unescape(vardin.solicitacao or '')]

    for resultado in vardin.resultados.filter(status='A').order_by('data_resultado'):
        partes.extend([
            f'Resultado em {resultado.data_resultado:%d/%m/%Y}',
            html.unescape(resultado.anotacoes or ''),
            'Anexos: ' + ', '.join(
                arquivo.name for arquivo in
                (resultado.anexo_1, resultado.anexo_2, resultado.anexo_3)
                if arquivo and arquivo.name),
        ])

    return '\n'.join(parte.replace('\r\n', '\n').replace('\r', '\n')
                     for parte in partes if parte)


def gerar_pdf_prontuario(obj, user, assinar=False, assinatura_texto=None):
    # buffer e nao pdf
    buffer = BytesIO()

    # gerar o pdf só que em buffer
    p = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    #########################################
    # Dados do objeto
    nome_modelo = obj.__class__.__name__.lower()
    vardin = obj
    vardinpk = str(obj.pk)
    usuario_registro = obj.us_registro
    estabelecimento_id = vardin.estabelecimento_id
    dt_registro_local = timezone.localtime(
        vardin.dt_registro) if vardin.dt_registro else None
    dt_registro = dt_registro_local.strftime(
        '%d/%m/%Y %H:%M') if dt_registro_local else 'Data não disponível'
    # Fim dados objeto
    ########################################

    ############################################
    # propriedades do PDF
    titulo = f'{nome_modelo}'
    autor = 'PEP Cloud'
    try:
        perfil = getattr(user, 'perfil', None)
        pessoa_perfil = getattr(perfil, 'pessoa', None) if perfil else None
        if pessoa_perfil and getattr(pessoa_perfil, 'nome', None):
            autor = pessoa_perfil.nome
        elif user:
            autor = user.get_full_name() or user.username or autor
    except Exception:
        pass
    assunto = f'{titulo}_{vardin.pk}'
    p.setTitle(titulo)
    p.setAuthor(autor)
    p.setSubject(assunto)
    # fim propriedades
    ############################################

    ############################################
    # Inicializado variaveis
    iniciais = False
    logo_path = None
    header_data = None
    right_data = None
    footer_data = None
    ############################################

    ##############################################
    # parametros dos gerenciadores de relatorio
    gerenciador_personalizado = GerenciadorRelatorioPersonalizado.objects.filter(
        relatorio=_chave_relatorio_personalizado(nome_modelo),
        estabelecimento_id=estabelecimento_id, status='A').first()

    gerenciador_geral = GerenciadorRelatorioGeral.objects.filter(
        estabelecimento_id=estabelecimento_id, status='A').first()
    # fim dados gerenciadores de relatorio
    ############################################################################

    #####################################################################
    # Objeto evolucao - de acordo com o tipo de evolucao e configuração do gerenciador pode obter apenas as iniciais
    if nome_modelo == 'exame':
        iniciais = vardin.tipo_exame.iniciais_nome
        tipo_exame = str(vardin.tipo_exame)
        texto_parag = _montar_texto_exame(vardin)
        gerenciador_personalizado = GerenciadorRelatorioPersonalizado.objects.filter(
            relatorio='exame', estabelecimento_id=estabelecimento_id,
            tipo_exame_id=vardin.tipo_exame_id, status='A').first() or gerenciador_personalizado
    if nome_modelo == 'evolucao':
        iniciais = vardin.tipo_evolucao.iniciais_nome
        texto_parag = html.unescape(vardin.evolucao or '')
        tipo_evolucao_id = vardin.tipo_evolucao_id

        if gerenciador_personalizado:
            # Refina o personalizado para o tipo de evolução. Se não houver um
            # especifico para o tipo, mantém o personalizado já encontrado; só
            # cai para o geral quando não existe nenhum personalizado de evolução.
            gerenciador_personalizado = GerenciadorRelatorioPersonalizado.objects.filter(
                relatorio=_chave_relatorio_personalizado(nome_modelo),
                estabelecimento_id=estabelecimento_id,
                tipo_evolucao_id=tipo_evolucao_id, status='A').first() or gerenciador_personalizado
    #########################################################################

    ###############################
    # Dados Prescrição e Adep
    if nome_modelo == 'prescricao':

        prescricao = obj.pk

        produtos = ProdutoPrescricao.objects.filter(
            prescricao_id=prescricao)

        # Filtra os objetos Adep
        adeps_a = Adep.objects.filter(
            prescricao_id=prescricao,
            us_adep=user,
            fase_adep__in=['A'],
            assinar=True,
            pdf=False
        )

        adeps_n = Adep.objects.filter(
            prescricao_id=prescricao,
            us_adep=user,
            fase_adep__in=['N'],
            assinar=True,
            pdf=False
        )

        adeps = Adep.objects.filter(
            prescricao_id=prescricao,
            us_adep=user,
            fase_adep__in=['A', 'N'],
            assinar=True,
            pdf=False
        )

        texto_produtos = ""
        # Adiciona cabeçalhos das colunas
        inicio = obj.dt_inicio.strftime('%d/%m/%Y') if obj.dt_inicio else ' '
        final = timezone.localtime(obj.dt_final).strftime(
            '%d/%m/%Y %H:%M') if obj.dt_final else ' '
        texto_cabecalho = ""
        texto_produtos += texto_cabecalho
        dt_ah = None
        dt_nh = None

        if adeps.exists() and produtos.exists():

            texto_cabecalho = f"Vigência: {inicio} à {final}\tIntervalos\tSN\tÚnica\tAdm. Enfermagem\tNão administrados\n"
            texto_produtos += texto_cabecalho

            # Antes do loop dos produtos, inicialize as variáveis para coletar as datas
            datas_administrados = {}
            datas_nao_administrados = {}

            # Durante a iteração de adeps_a e adeps_n, colete as datas
            for adepa in adeps_a:
                dt_a = timezone.localtime(
                    adepa.data_hora).strftime('%d/%m/%Y %H:%M')
                if adepa.produto_prescricao_id not in datas_administrados:
                    datas_administrados[adepa.produto_prescricao_id] = []
                datas_administrados[adepa.produto_prescricao_id].append(dt_a)

            for adepn in adeps_n:
                dt_n = timezone.localtime(
                    adepn.data_hora).strftime('%d/%m/%Y %H:%M')
                if adepn.produto_prescricao_id not in datas_nao_administrados:
                    datas_nao_administrados[adepn.produto_prescricao_id] = []
                datas_nao_administrados[adepn.produto_prescricao_id].append(
                    dt_n)

            # Durante a geração do texto do produto, inclua as datas de administração e não administração.
            #
            # Importante: no PDF de ADEP só devem entrar os itens que possuem
            # marcação de administrado ou não administrado. Produtos sem
            # nenhuma dessas marcações são ignorados para não ocupar linhas
            # (e páginas) desnecessárias no relatório assinado.
            for produto_prescricao in produtos:
                produto_prescricao_id = produto_prescricao.id
                datas_do_produto = datas_administrados.get(
                    produto_prescricao_id) or []
                datas_do_produto_n = datas_nao_administrados.get(
                    produto_prescricao_id) or []

                # Só compõe o ADEP se houver ao menos uma marcação
                # (administrado ou não administrado) para este produto.
                if not datas_do_produto and not datas_do_produto_n:
                    continue

                # Coluna 1 = produto (única coluna que pode quebrar em várias
                # linhas). As demais colunas são dados curtos, sempre em linha.
                # Usamos '<br/>' internamente para separar descrição/unidade/via
                # dentro da própria célula do produto.
                produto_str = produto_prescricao.produto.descricao
                # Primeira coluna: exibir sempre a DESCRIÇÃO da unidade de medida
                # e da via de administração (nunca a abreviação/código).
                um = produto_prescricao.produto.unidade_medida.descricao
                via = produto_prescricao.produto.via.descricao
                intervalo_horas_display = produto_prescricao.intervalo_horas.get_intervalo_horas_display()

                # Datas efetivamente marcadas (uma por linha dentro da célula).
                dt_ah = '<br/>'.join(datas_do_produto) if datas_do_produto else ' '
                dt_nh = '<br/>'.join(datas_do_produto_n) if datas_do_produto_n else ' '

                # Gere o texto do produto incluindo todas as datas relevantes.
                # A primeira célula concentra todo o medicamento (pode estourar
                # em múltiplas linhas); as colunas de administração e não
                # administração quebram em uma linha por data/hora registrada.
                texto_produto = f"{produto_str}<br/>{um} - {via}\t" \
                                f"{intervalo_horas_display}\t" \
                                f"{'SN' if produto_prescricao.se_necessario else ' '}\t" \
                                f"{'Sim' if produto_prescricao.dose_unica else ' '}\t" \
                                f"{dt_ah}\t" \
                                f"{dt_nh}\n"

                texto_produtos += texto_produto

            Adep.objects.filter(id__in=[adep.id for adep in adeps_a] +
                                [adep.id for adep in adeps_n], pdf=False).update(pdf=True)

            nome_modelo = 'adep'

            if nome_modelo == 'adep':
                gerenciador_personalizado = GerenciadorRelatorioPersonalizado.objects.filter(
                    relatorio=_chave_relatorio_personalizado(nome_modelo),
                    estabelecimento_id=estabelecimento_id, status='A').first()

                usuario_registro = user

            else:
                gerenciador_geral = GerenciadorRelatorioGeral.objects.filter(
                    estabelecimento_id=estabelecimento_id, status='A').first()

        elif produtos.exists() and not adeps:
            # Adiciona o cabeçalho das colunas para produtos sem registros de ADEP
            texto_cabecalho = f"Vigência: {inicio} à {final}\tIntervalos\tSN\tÚnica\tObservações\tAdministração de Enfermagem\n"
            texto_produtos += texto_cabecalho

            for produto_prescricao in produtos:
                # Extrai as informações do produto prescrito
                produto_str = produto_prescricao.produto.descricao
                # Primeira coluna: exibir sempre a DESCRIÇÃO da unidade de medida
                # e da via de administração (nunca a abreviação/código).
                um = produto_prescricao.produto.unidade_medida.descricao
                via = produto_prescricao.produto.via.descricao
                intervalo_horas_display = produto_prescricao.intervalo_horas.get_intervalo_horas_display()
                se_necessario = 'SN' if produto_prescricao.se_necessario else ' '
                dose_unica = 'Sim' if produto_prescricao.dose_unica else ' '
                observacao = produto_prescricao.observacao if produto_prescricao.observacao else ' '

                # Coluna 1 = produto (pode quebrar em várias linhas); as demais
                # colunas permanecem em linha única. Mantemos as 6 colunas do
                # cabeçalho (mesmo quando o campo Obs fica vazio) para que a
                # tabela não fique desalinhada em relação ao cabeçalho.
                linha_produto = f"{produto_str}<br/>{um} - {via}\t{intervalo_horas_display}\t{se_necessario}\t{dose_unica}\t{observacao}\t\n"
                texto_produtos += linha_produto
                nome_modelo = 'prescricao'
        else:
            texto_produtos += "Sem dados de produtos\t"

        # Substituir texto_prescricao com texto_produtos no local apropriado
        texto_parag = texto_produtos

    # Fim dados Prescrição e Adep
    #####################################################

    # Inicio relatório Diagnostico ###############################################
    if nome_modelo == 'diagnostico':
        # Assumindo que diagnostico é um ManyToManyField e você deseja todos os diagnósticos
        diagnosticos = obj.diagnostico.all()

        # Inicializa a string para armazenar os nomes dos diagnósticos
        diagnostico_nomes = ""

        # Itera sobre cada objeto CID e adiciona o nome à string, seguido de uma quebra de linha
        for diagnostico in diagnosticos:
            diagnostico_nomes += f"{str(diagnostico)}\n"

        # Pega a observação do objeto e converte para string
        observacao = str(obj.observacoes) if obj.observacoes else ' '

        # Concatena os nomes dos diagnósticos com a observação
        texto_parag = f"{diagnostico_nomes}\n {observacao}"

    # Fim relatório diagnóstico #####################################################

    # Início do relatório Sinais Vitais ###############################################
    if nome_modelo == 'sinaisvitais':
        # Enviado como lista de (rótulo, valor): genParagrafosRel monta a tabela.
        texto_parag = [
            ('Temperatura', f"{obj.temperatura or '-'} °C"),
            ('Pressão Arterial', obj.pressao_arterial or '-'),
            ('Frequência Cardíaca', f"{obj.frequencia_cardiaca or '-'} bpm"),
            ('Frequência Respiratória', f"{obj.frequencia_respiratoria or '-'} rpm"),
            ('Saturação de Oxigênio', f"{obj.saturacao_oxigenio or '-'}%"),
            ('Controle de Glicemia', f"{obj.controle_glicemia or '-'} mg/dL"),
            ('Observações', html.unescape(obj.observacoes or 'Nenhuma observação')),
        ]

    # Fim relatório sinais vitais #####################################################

    # INICIO SAE #######################################################################
    if nome_modelo == 'sae':
        # Enviado como lista de (rótulo, valor): genParagrafosRel monta a tabela.
        evidencias = ', '.join(
            [evidencia.descricao for evidencia in obj.evidencia.all()]) or '-'
        fatores_relacionados = ', '.join(
            [fator.descricao for fator in obj.fator_relacionado.all()]) or '-'
        intervencoes = ', '.join(
            [intervencao.descricao for intervencao in obj.intervencao.all()]) or '-'

        texto_parag = [
            ('Aspecto', obj.aspecto or '-'),
            ('Aspecto Analisado', obj.aspecto_analisado or '-'),
            ('Diagnóstico de Enfermagem', obj.diagnostico_enfermagem or '-'),
            ('Evidências/Características Definidoras', evidencias),
            ('Fatores Relacionados', fatores_relacionados),
            ('Intervenções', intervencoes),
            ('Anotações de Enfermagem', html.unescape(obj.anotacao or 'N/A')),
        ]

    # FIM SAE #######################################################################

    # Início do relatório Plano de Cuidados ###############################################
    if nome_modelo == 'planocuidados':
        # Enviado como lista de (rótulo, valor): genParagrafosRel monta a tabela.
        texto_parag = [
            ('Turnos', obj.turnos.turnos or '-'),
            ('Eliminações Vesicais', 'Sim' if obj.eliminacoes_vesicais else 'Não'),
            ('Eliminações Intestinais', 'Sim' if obj.eliminacoes_intestinais else 'Não'),
            ('Alimentação', 'Sim' if obj.alimentacao else 'Não'),
            ('Hidratação', 'Sim' if obj.hidratacao else 'Não'),
            ('Higiene e Conforto', 'Sim' if obj.higiene_conforto else 'Não'),
            ('Higiene Bucal', 'Sim' if obj.higiene_bucal else 'Não'),
            ('Atividades de Lazer e Recreação', 'Sim' if obj.atividades_lazer else 'Não'),
            ('Terapia Ocupacional', 'Sim' if obj.terapia_ocupacional else 'Não'),
            ('Humor', obj.humor.humor or '-'),
            ('Observações', html.unescape(obj.observacoes or 'Nenhuma observação')),
        ]

    # Fim relatório Plano de Cuidados #####################################################

    # Início do relatório Perdas e Ganhos ###############################################
    if nome_modelo == 'perdasganhos':
        # Enviado como lista de (rótulo, valor): genParagrafosRel monta a tabela.
        texto_parag = [
            ('Peso', f"{obj.peso or '-'} kg"),
            ('Altura', f"{obj.altura or '-'} cm"),
            ('Observações', html.unescape(obj.observacoes or 'Nenhuma observação')),
        ]

    # Fim relatório Perdas e Ganhos #####################################################

    # Documentos que não possuem vínculo com atendimento (Atas/Ofícios/
    # Orçamentos). O bloco anterior era um ``else`` preso ao ``if`` de ofícios,
    # o que fazia Atas/Orçamentos caírem no acesso a ``atendimento`` e quebrava
    # a geração do PDF (AttributeError: 'Atas'/'Orcamentos' object has no
    # attribute 'atendimento').
    if nome_modelo in ('atas', 'orcamentos', 'oficios'):
        if nome_modelo == 'atas':
            texto_parag = obj.ata or ''
        elif nome_modelo == 'orcamentos':
            texto_parag = obj.orcamento or ''
        else:
            texto_parag = obj.oficio or ''
        atendimento = None
        pessoa = None

    else:
        ###########################################################################
        # Obter dados da pessoa / cliente / paciente do objeto
        # Verificar se atendimento existe antes de acessar pessoa
        atendimento = vardin.atendimento if vardin and vardin.atendimento else None
        pessoa = atendimento.pessoa if atendimento and atendimento.pessoa else None

    # pessoa = vardin.atendimento.pessoa if vardin.atendimento.pessoa else None
    # Se o objeto Pessoa estiver presente, recuperamos e concatenamos os dados
    if pessoa:
        atendimento = vardin.atendimento_id if vardin.atendimento else " _________ "
        dt_nascimento = pessoa.dt_nascimento.strftime(
            '%d/%m/%Y') if pessoa.dt_nascimento else " __ /__ /____ "

        if iniciais:
            nome = extrair_iniciais(pessoa.nome)
            cpf = 'Divulgação não autorizada!'
        else:
            nome = pessoa.nome if pessoa.nome else " ___________________________________ "
            cpf = pessoa.cpf if pessoa.cpf else " ___.___.___-__ "
            # Concatenando os dados em uma string
        informacoes_concatenadas = f"Atendimento:{atendimento}.     Paciente:{nome}.<br/>DN:{dt_nascimento}.     CPF:{cpf}."
    else:
        informacoes_concatenadas = " "
    # Nome da pessoa (com fallback para uma mensagem padrão)
    nome_pessoa = informacoes_concatenadas
    # Fim dados da pessoa / cliente / paciente
    ########################################################################

    ####################################################
    # Preparar a string com os dados do profissional
    dados_profissional = get_dados_profissional(usuario_registro)
    if dados_profissional:
        # Combina cada especialidade com seu número RQE correspondente
        especialidades_com_numeros = [
            f"{esp}: {num}" for esp, num in zip(dados_profissional['especialidades'], dados_profissional['numeros_especialidade'])
        ]

        dados_profissionais_str = (
            f"{dados_profissional['nome']} "
            f"{dados_profissional['profissao']} "
            f"{dados_profissional['orgao_regulador']} "
            f"{dados_profissional['numero']} "
            f"{', '.join(especialidades_com_numeros)}"
        )
    else:
        dados_profissionais_str = " "

    # Concatenar as informações de registro
    dados = f"{dados_profissionais_str} {dt_registro}"
    # Fim dados do profissional do registro
    ##########################################################################

    ########################################################################
    # Definindo as alturas para cada seção
    heightList = [
        height * 8 / 100,  # Cabeçalho
        height * 8 / 100,  # Dados Atendimento
        height * 8 / 100,  # Dados Usuario
        height * 3 / 100,  # Dados Objeto
        height * 59 / 100,  # Dados Parágrafos
        height * 7 / 100,  # Assinatura
        height * 7 / 100,  # Rodapé
    ]
    # Fim das alturas da pagina

    ####################################
    # atribuindo os valores do gerenciador ou do modelo para var dos dados principais

    def _logo_stream(logo_field):
        """Lê o logo do storage (disco ou GCS) como BytesIO.

        O `.path` só existe em disco local; no Cloud Run/GCS ele lança
        NotImplementedError e quebrava a geração do PDF. Ler os bytes pelo
        storage funciona nos dois ambientes.
        """
        if not logo_field or not getattr(logo_field, 'name', None):
            return None
        from io import BytesIO as _BytesIO
        try:
            with logo_field.open('rb') as arquivo:
                dados = arquivo.read()
            if dados:
                return _BytesIO(dados)
        except Exception:
            pass
        return None

    if gerenciador_personalizado:
        # header objetos
        logo_path = _logo_stream(gerenciador_personalizado.logo_header)
        header_data = gerenciador_personalizado.dados_header
        right_data = gerenciador_personalizado.dados_right_header
        # footer objeto
        footer_data = gerenciador_personalizado.dados_footer

    elif gerenciador_geral:
        # header objeto
        logo_path = _logo_stream(gerenciador_geral.logo_header)
        header_data = gerenciador_geral.dados_header
        right_data = gerenciador_geral.dados_right_header
        # footer objeto
        footer_data = gerenciador_geral.dados_footer

    if header_data is not None:
        header_data = str(header_data)

    if right_data is not None:
        right_data = str(right_data)

    if footer_data is not None:
        footer_data = str(footer_data)
    # fim dados das variaveis dos gerenciadores para passar aos metodos construtores da tabela
    ################################################################

    left_margin = 12 * mm
    right_margin = 12 * mm
    top_margin = 10 * mm
    bottom_margin = 18 * mm
    footer_draw_y = 6 * mm
    footer_gap = 3 * mm
    signature_bottom = 62
    signature_height = 50
    page_width, page_height = A4
    content_width = page_width - left_margin - right_margin
    reserve_signature_space = bool(assinar or getattr(vardin, 'assinar', False))
    report_image_path = _resolve_report_image_path(vardin, nome_modelo)

    body_flowable = genParagrafosRel(texto_parag, content_width, 0, None, tipo=nome_modelo)
    story = []

    # A imagem anexada (quando existe) abre o corpo do relatório, antes do
    # texto — proporcional e limitada à largura da área útil / altura útil de
    # uma página A4 (nunca estoura a página).
    if report_image_path:
        try:
            anexo_img = Image(report_image_path)
            max_w = content_width / 2
            max_h = (page_height - top_margin - bottom_margin) * 0.15
            escala = min(max_w / anexo_img.drawWidth,
                         max_h / anexo_img.drawHeight, 1)
            anexo_img.drawWidth *= escala
            anexo_img.drawHeight *= escala
            story.append(anexo_img)
            from reportlab.platypus import Spacer
            story.append(Spacer(1, 4 * mm))
        except Exception:
            pass
    if isinstance(body_flowable, list):
        story.extend(body_flowable)
    else:
        story.append(body_flowable)

    canvas_obj = canvas.Canvas(buffer, pagesize=A4)

    def build_fixed_tables():
        return [
            genHeaderRel(logo_path, header_data, right_data, content_width, 22 * mm),
            genDadosPessoaisRel(nome_pessoa, content_width, 10 * mm),
            genDadosUsuarioRel(dados, content_width, 10 * mm),
            genDadosObjRel(vardinpk, content_width, 8 * mm),
        ]

    def draw_fixed_sections():
        page_top = page_height - top_margin - 4 * mm
        y = page_top
        for table in build_fixed_tables():
            _, table_h = table.wrap(content_width, page_height)
            table.drawOn(canvas_obj, left_margin, y - table_h)
            y -= table_h + 2 * mm

        footer_top = 0
        if footer_data:
            footer_table = genFooterRel(footer_data, content_width, 10 * mm)
            _, footer_h = footer_table.wrap(content_width, page_height)
            footer_table.drawOn(canvas_obj, left_margin, footer_draw_y)
            footer_top = footer_draw_y + footer_h

        return y, footer_top

    def get_body_bottom(footer_top):
        reserved_bottom = max(bottom_margin, footer_top + footer_gap)
        if reserve_signature_space:
            reserved_bottom = max(reserved_bottom, signature_bottom + signature_height + footer_gap)
        return reserved_bottom

    current_y, footer_top = draw_fixed_sections()
    body_bottom = get_body_bottom(footer_top)
    page_start_y = current_y

    pending = list(story)
    while pending:
        flowable = pending.pop(0)
        available_height = current_y - body_bottom

        if available_height <= 0:
            canvas_obj.showPage()
            current_y, footer_top = draw_fixed_sections()
            body_bottom = get_body_bottom(footer_top)
            page_start_y = current_y
            available_height = current_y - body_bottom

        _, flowable_h = flowable.wrap(content_width, available_height)

        if 0 < flowable_h <= available_height:
            flowable.drawOn(canvas_obj, left_margin, current_y - flowable_h)
            current_y -= flowable_h
            continue

        pieces = flowable.split(content_width, available_height) if hasattr(flowable, 'split') else []
        if pieces:
            first_piece = pieces[0]
            _, first_piece_h = first_piece.wrap(content_width, available_height)

            if first_piece_h > 0:
                first_piece.drawOn(canvas_obj, left_margin, current_y - first_piece_h)
                current_y -= first_piece_h

            pending = pieces[1:] + pending
            continue

        if current_y < page_start_y:
            canvas_obj.showPage()
            current_y, footer_top = draw_fixed_sections()
            body_bottom = get_body_bottom(footer_top)
            page_start_y = current_y
            pending.insert(0, flowable)
            continue

        if flowable_h > 0:
            flowable.drawOn(canvas_obj, left_margin, current_y - flowable_h)
            current_y = body_bottom

    canvas_obj.save()
    buffer.seek(0)
    return buffer
