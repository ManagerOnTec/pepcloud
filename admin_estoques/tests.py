from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from admin_estoques.models import Grupo, Produto, TipoProduto, UnidadeMedida, ViaAdministracao


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class FiltroTopoTest(TestCase):
    """Filtros da barra superior de Produtos e Grupos."""

    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.usuario = user_model.objects.create_user(
            username='consulta_estoques', password='senha', is_staff=True)
        perms = Permission.objects.filter(content_type__app_label='admin_estoques')
        cls.usuario.user_permissions.set(perms)

        cls.tipo_medicamento = TipoProduto.objects.create(descricao='Medicamento')
        cls.tipo_material = TipoProduto.objects.create(descricao='Material')

        cls.grupo_medico = Grupo.objects.create(
            descricao='Medicamentos', tipo_produto=cls.tipo_medicamento,
            grupo_de_medicamento=True, pode_ser_prescrito=True)
        cls.grupo_material = Grupo.objects.create(
            descricao='Materiais', tipo_produto=cls.tipo_material,
            grupo_de_medicamento=False)
        cls.grupo_nao_prescritivel = Grupo.objects.create(
            descricao='Medicamentos controlados',
            tipo_produto=cls.tipo_medicamento, grupo_de_medicamento=True)

        cls.unidade = UnidadeMedida.objects.create(
            unidade_medida='mg', descricao='Miligrama')
        cls.via = ViaAdministracao.objects.create(
            codigo='VO', descricao='Via oral')
        cls.produto_prescricao = Produto.objects.create(
            descricao='Produto prescritível', unidade_medida=cls.unidade,
            via=cls.via, grupo=cls.grupo_medico, principio_ativo=True)
        cls.produto_material = Produto.objects.create(
            descricao='Produto material', unidade_medida=cls.unidade,
            via=cls.via, grupo=cls.grupo_material)
        cls.produto_excecao = Produto.objects.create(
            descricao='Produto exceção', unidade_medida=cls.unidade,
            via=cls.via, grupo=cls.grupo_nao_prescritivel,
            pode_ser_prescrito=True)

    def setUp(self):
        self.client.force_login(self.usuario)

    def _produtos(self, querystring=''):
        response = self.client.get(
            reverse('admin:admin_estoques_produto_changelist') + querystring)
        self.assertEqual(response.status_code, 200)
        return list(response.context['cl'].result_list.values_list('descricao', flat=True))

    def test_tipo_de_produto_filtra_produtos(self):
        self.assertCountEqual(
            self._produtos(f'?tipo_produto={self.tipo_material.pk}'),
            [self.produto_material.descricao])

    def test_medicamento_e_principio_ativo_filtram_produtos(self):
        self.assertCountEqual(
            self._produtos('?medicamento=sim'),
            [self.produto_prescricao.descricao, self.produto_excecao.descricao])
        self.assertEqual(
            self._produtos('?medicamento=nao'), [self.produto_material.descricao])
        self.assertEqual(
            self._produtos('?principio_ativo=sim'),
            [self.produto_prescricao.descricao])

    def test_prescritivel_considera_grupo_e_excecao_do_produto(self):
        self.assertCountEqual(
            self._produtos('?prescritivel=sim'),
            [self.produto_prescricao.descricao, self.produto_excecao.descricao])

    def test_filtros_do_topo_sao_combinaveis(self):
        self.assertCountEqual(
            self._produtos(
                f'?tipo_produto={self.tipo_medicamento.pk}&medicamento=sim&prescritivel=sim'),
            [self.produto_prescricao.descricao, self.produto_excecao.descricao])

    def test_mostrar_todos_monta_tabela_com_todos_os_produtos(self):
        extra = 220 - Produto.objects.count()
        Produto.objects.bulk_create([
            Produto(
                descricao=f'Produto em massa {indice}',
                unidade_medida=self.unidade, via=self.via, grupo=self.grupo_material)
            for indice in range(extra)
        ])
        url = reverse('admin:admin_estoques_produto_changelist')
        response = self.client.get(url + '?all=1')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cl'].result_count, 220)
        self.assertEqual(len(response.context['cl'].result_list), 220)
        self.assertEqual(response.content.count(b'form-row'), 220)

    def test_filtros_do_topo_de_grupo_funcionam(self):
        url = reverse('admin:admin_estoques_grupo_changelist')
        response = self.client.get(
            url + f'?tipo_produto={self.tipo_medicamento.pk}&medicamento=sim')
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(
            response.context['cl'].result_list.values_list('descricao', flat=True),
            [self.grupo_medico.descricao, self.grupo_nao_prescritivel.descricao])
