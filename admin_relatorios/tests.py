import tempfile
from types import SimpleNamespace
from unittest.mock import Mock

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from atendimentos.models import Atendimento
from .admin import RelatorioAdmin
from .models import Relatorio


class RelatorioAdminLinkPdfTests(TestCase):
    def test_link_pdf_is_shown_even_when_generic_object_was_deleted(self):
        storage = Mock()
        relatorio = Relatorio(
            content_type=ContentType.objects.get_for_model(Atendimento),
            object_id=2147483647,
            tipo='evolucao',
        )
        relatorio.relatorio = SimpleNamespace(
            name='relatorios/existente.pdf',
            url='/media/relatorios/existente.pdf',
            storage=storage,
        )

        html = RelatorioAdmin.link_pdf(None, relatorio)
        self.assertIn('/media/relatorios/existente.pdf', html)
        storage.exists.assert_not_called()


class RelatorioAdminMissingFileTests(SimpleTestCase):
    def test_link_pdf_shows_filename_when_url_generation_fails(self):
        storage = Mock()
        storage.exists.return_value = False
        relatorio = SimpleNamespace(
            content_object=object(),
            relatorio=SimpleNamespace(
                name='relatorios/ausente.pdf',
                storage=storage,
            ),
        )

        html = RelatorioAdmin.link_pdf(None, relatorio)
        self.assertIn('ausente.pdf', html)
        storage.exists.assert_not_called()


@override_settings(STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class RelatorioAdminDetailReadOnlyTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(MEDIA_ROOT=self.media_dir.name)
        self.settings_override.enable()
        User = get_user_model()
        self.user = User.objects.create_superuser(
            username='relatorio-admin-test', password='teste',
            email='relatorio@example.com')
        self.client.force_login(self.user)
        self.relatorio = Relatorio(
            content_type=ContentType.objects.get_for_model(User),
            object_id=self.user.pk,
            tipo='evolucao',
        )
        self.relatorio.relatorio.save(
            'relatorios/detalhe-teste.pdf', ContentFile(b'%PDF-teste'))

    def tearDown(self):
        self.settings_override.disable()
        self.media_dir.cleanup()

    def test_id_opens_detail_for_view_only_and_shows_pdf(self):
        url = reverse(
            'admin:admin_relatorios_relatorio_change',
            args=[self.relatorio.pk])
        list_url = reverse('admin:admin_relatorios_relatorio_changelist')
        list_response = self.client.get(list_url)

        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, url)

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'detalhe-teste.pdf')
        self.assertNotContains(response, 'name="_save"')
        self.assertFalse(
            RelatorioAdmin(Relatorio, None).has_change_permission(
                response.wsgi_request, self.relatorio))

    def test_detail_post_cannot_change_report(self):
        url = reverse(
            'admin:admin_relatorios_relatorio_change',
            args=[self.relatorio.pk])
        response = self.client.post(url, {'tipo': 'alterado'})

        self.assertEqual(response.status_code, 403)
        self.relatorio.refresh_from_db()
        self.assertEqual(self.relatorio.tipo, 'evolucao')
