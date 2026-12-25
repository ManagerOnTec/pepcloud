from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

from django.contrib import admin
from django.contrib.contenttypes.models import ContentType
from django.test import RequestFactory, SimpleTestCase, TestCase

from admin_cadastros.models import Empresa, Estabelecimento, Pessoa
from .admin import FaturaAdmin, PreFaturaAdmin, SaldoFilter
from .dashboard import AcordoFaturamentoPagadorFilter
from .importacao import AcordoImportRowForm
from .models import AcordoFaturamento, Fatura, PreFatura


class AcordoFaturamentoPagadorFilterTests(TestCase):
    def setUp(self):
        self.empresa_pagador = Empresa.objects.create(
            razao_social='Pagador PJ teste', cnpj='11111111111111',
            tipo='convenio')
        self.empresa_estabelecimento = Empresa.objects.create(
            razao_social='Empresa unidade teste', cnpj='22222222222222',
            tipo='estabelecimento')
        self.estabelecimento = Estabelecimento.objects.create(
            estabelecimento='Unidade teste', tipo='M',
            empresa=self.empresa_estabelecimento)
        self.acordo = AcordoFaturamento.objects.create(
            acordo_faturamento='Acordo teste', modalidade_contrato='CO',
            estabelecimento=self.estabelecimento,
            pagador_pj=self.empresa_pagador,
            nr_contrato='TESTE-001', inicio_vigencia=date(2026, 1, 1),
            final_vigencia=date(2026, 12, 31))
        self.prefatura_snapshot = PreFatura.objects.create(
            estabelecimento=self.estabelecimento,
            acordo_faturamento=self.acordo, competencia=date(2026, 1, 1),
            dt_vencimento=date(2026, 2, 1), valor=100,
            pagador_pj=self.empresa_pagador)
        self.prefatura_fallback = PreFatura.objects.create(
            estabelecimento=self.estabelecimento,
            acordo_faturamento=self.acordo, competencia=date(2026, 2, 1),
            dt_vencimento=date(2026, 3, 1), valor=200,
            pagador_pj=None)
        self.prefatura_other = PreFatura.objects.create(
            estabelecimento=self.estabelecimento,
            acordo_faturamento=self.acordo, competencia=date(2026, 3, 1),
            dt_vencimento=date(2026, 4, 1), valor=300,
            pagador_pj=None)
        def criar_fatura(prefatura, valor_fatura, pagador):
            return Fatura.objects.create(
                prefatura_ptr=prefatura,
                estabelecimento=prefatura.estabelecimento,
                acordo_faturamento=prefatura.acordo_faturamento,
                competencia=prefatura.competencia,
                dt_vencimento=prefatura.dt_vencimento,
                valor=prefatura.valor,
                pagador_pj=pagador,
                cliente=prefatura.cliente,
                nr_contrato=prefatura.nr_contrato,
                nr_aditivo=prefatura.nr_aditivo,
                empenho=prefatura.empenho,
                valor_fatura=valor_fatura,
                valor_saldo=valor_fatura)

        self.fatura_snapshot = criar_fatura(
            self.prefatura_snapshot, 100, self.empresa_pagador)
        self.fatura_fallback = criar_fatura(self.prefatura_fallback, 200, None)
        self.fatura_other = criar_fatura(self.prefatura_other, 300, None)
        self.request = RequestFactory().get('/admin/', {
            'acordo_faturamento_pagador': f'pj:{self.empresa_pagador.pk}'})

    def _filtro(self, modelo_admin, modelo):
        return AcordoFaturamentoPagadorFilter(
            self.request, self.request.GET.copy(), modelo, modelo_admin)

    def test_filtra_prefaturas_por_snapshot_ou_fallback_nulo(self):
        filtro = self._filtro(
            PreFaturaAdmin(PreFatura, admin.site), PreFatura)
        resultados = filtro.queryset(self.request, PreFatura.objects.all())

        self.assertSetEqual(
            set(resultados.values_list('pk', flat=True)),
            {self.prefatura_snapshot.pk, self.prefatura_fallback.pk,
             self.prefatura_other.pk})

    def test_filtra_faturas_por_snapshot_ou_fallback_nulo(self):
        filtro = self._filtro(FaturaAdmin(Fatura, admin.site), Fatura)
        resultados = filtro.queryset(self.request, Fatura.objects.all())

        self.assertSetEqual(
            set(resultados.values_list('pk', flat=True)),
            {self.fatura_snapshot.pk, self.fatura_fallback.pk,
             self.fatura_other.pk})

    def test_id_invalido_nao_derruba_a_listagem(self):
        request = RequestFactory().get('/admin/', {
            'acordo_faturamento_pagador': 'pj:nao-inteiro'})
        filtro = AcordoFaturamentoPagadorFilter(
            request, request.GET.copy(), PreFatura, PreFaturaAdmin(PreFatura, admin.site))

        self.assertFalse(filtro.queryset(request, PreFatura.objects.all()).exists())


class FaturaAnexoListDisplayTests(SimpleTestCase):
    def setUp(self):
        self.fatura_admin = FaturaAdmin(Fatura, admin.site)

    def test_fatura_finalizada_sem_anexo_mostra_acao_anexar(self):
        fatura = SimpleNamespace(
            pk=123,
            faturado=True,
            anexo_nf='',
        )

        link = str(self.fatura_admin.anexo_nf_link(fatura))

        self.assertIn('Anexar NF', link)
        self.assertIn('/123/anexo-nf/', link)

    def test_fatura_com_anexo_mostra_link_ver_nf(self):
        fatura = SimpleNamespace(
            pk=123,
            anexo_nf=SimpleNamespace(
                name='anexos/nf/2026/11/nota.pdf',
                url='/media/anexos/nf/2026/11/nota.pdf'),
        )

        link = str(self.fatura_admin.anexo_nf_link(fatura))

        self.assertIn('Ver NF', link)
        self.assertIn('target="_blank"', link)


class FaturaSaldoFilterTests(SimpleTestCase):
    def setUp(self):
        self.fatura_admin = FaturaAdmin(Fatura, admin.site)
        self.request_factory = RequestFactory()

    def test_sem_filtro_de_saldo_mantem_todas_as_faturas(self):
        request = self.request_factory.get('/admin/admin_faturas/fatura/')
        filtro = SaldoFilter(request, {}, Fatura, self.fatura_admin)
        queryset = Mock()

        resultado = filtro.queryset(request, queryset)

        self.assertIs(resultado, queryset)
        queryset.filter.assert_not_called()

    def test_filtro_de_saldo_positivo_aplica_o_recorte_solicitado(self):
        request = self.request_factory.get(
            '/admin/admin_faturas/fatura/', {'saldo': 'positive'})
        filtro = SaldoFilter(
            request, {'saldo': 'positive'}, Fatura, self.fatura_admin)
        queryset = Mock()

        resultado = filtro.queryset(request, queryset)

        queryset.filter.assert_called_once_with(valor_saldo__gt=0)
        self.assertIs(resultado, queryset.filter.return_value)


class AcordoImportRowFormTests(SimpleTestCase):
    def test_modalidade_padrao_e_convenio(self):
        form = AcordoImportRowForm()

        self.assertEqual(form['modo_fatura'].value(), 'CO')

    def test_revisao_normaliza_cnpj_e_aceita_modalidade_convenio(self):
        form = AcordoImportRowForm(data={
            'cidade': 'Itajaí',
            'cidade_rotulo': 'Itajaí - Saúde',
            'cnpj': '11.222.333/0001-44',
            'acordo_faturamento': 'Itajaí / CT 628',
            'nr_contrato': '628/2020',
            'nr_aditivo': '',
            'empenho_global': '2026NE000001',
            'inicio_vigencia': '2026-01-01',
            'final_vigencia': '2026-12-31',
            'dia_envio': '1',
            'dias_pagamento': '30',
            'valor_mensal': '100.00',
            'valor_diaria': '0.00',
            'modo_fatura': 'CO',
            'modalidade_contrato': 'CO',
            'descricao_internacao': 'acolhimento',
            'tx_retencao_nf': '0.00',
            'vl_retencao_nf': '0.00',
            'clientes': 'Maria da Silva | 05/06/2000\nJoão Souza',
        })

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['cnpj'], '11222333000144')
        self.assertEqual(form.cleaned_data['modo_fatura'], 'CO')
        self.assertEqual(form.cleaned_data['clientes'], [
            {'nome': 'Maria da Silva', 'nascimento': date(2000, 6, 5)},
            {'nome': 'João Souza', 'nascimento': None},
        ])

    def test_lista_de_clientes_vazia_permite_excluir_todos(self):
        form = AcordoImportRowForm(data={'clientes': ''})

        form.full_clean()

        self.assertEqual(form.cleaned_data['clientes'], [])
