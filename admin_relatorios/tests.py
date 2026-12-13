from types import SimpleNamespace
from unittest.mock import Mock

from django.contrib.contenttypes.models import ContentType
from django.test import SimpleTestCase, TestCase

from atendimentos.models import Atendimento
from .admin import RelatorioAdmin
from .models import Relatorio


class RelatorioAdminLinkPdfTests(TestCase):
    def test_link_pdf_is_empty_when_generic_object_was_deleted(self):
        relatorio = Relatorio(
            content_type=ContentType.objects.get_for_model(Atendimento),
            object_id=2147483647,
            tipo='evolucao',
        )

        self.assertEqual(RelatorioAdmin.link_pdf(None, relatorio), '')


class RelatorioAdminMissingFileTests(SimpleTestCase):
    def test_link_pdf_is_empty_when_file_is_missing(self):
        storage = Mock()
        storage.exists.return_value = False
        relatorio = SimpleNamespace(
            content_object=object(),
            relatorio=SimpleNamespace(
                name='relatorios/ausente.pdf',
                storage=storage,
            ),
        )

        self.assertEqual(RelatorioAdmin.link_pdf(None, relatorio), '')
        storage.exists.assert_called_once_with('relatorios/ausente.pdf')
