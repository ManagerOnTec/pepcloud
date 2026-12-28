from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib import admin
from django.test import RequestFactory, TestCase
from PIL import Image as PILImage
from reportlab.lib.utils import ImageReader

from admin_relatorios.rel_header import genHeaderRel
from documentos_legais.models import TipoDocumentoLegal, ModeloDocumentoLegal


class StorageIndisponivelDocumentosLegaisTest(TestCase):
    def test_scaled_image_tolera_arquivo_indisponivel(self):
        from documentos_legais.services import _scaled_reportlab_image
        class ArquivoRuim:
            name = 'documentos_legais/foto.png'
            def open(self, mode):
                raise RuntimeError('storage indisponível')

        flowable = _scaled_reportlab_image(ArquivoRuim())
        self.assertIsNotNone(flowable)


class GenHeaderRelTest(TestCase):
    def _logo_bytes(self):
        buffer = BytesIO()
        PILImage.new('RGB', (40, 20), 'red').save(buffer, format='PNG')
        return buffer.getvalue()

    def test_aceita_stream_bytesio(self):
        header = genHeaderRel(BytesIO(self._logo_bytes()), 'Título', 'Direita', 180, 16)
        self.assertIsNotNone(header)

    def test_aceita_image_reader_sem_levantar_type_error(self):
        header = genHeaderRel(
            ImageReader(BytesIO(self._logo_bytes())), 'Título', 'Direita', 180, 16)
        self.assertIsNotNone(header)

    def test_aceita_logo_ausente(self):
        header = genHeaderRel(None, 'Título', None, 180, 16)
        self.assertIsNotNone(header)


class AuditoriaAdminReadonlyTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_superuser(
            'auditoria_admin', 'auditoria@example.com', 'senha')

    def setUp(self):
        self.request = RequestFactory().get('/admin/')
        self.request.user = self.usuario

    def test_tipo_documento_legal_auditoria_somente_leitura(self):
        model_admin = admin.site._registry[TipoDocumentoLegal]
        campos = model_admin.get_readonly_fields(self.request)
        for campo in ('us_registro', 'dt_registro',
                      'us_atualizacao', 'dt_atualizacao'):
            self.assertIn(campo, campos)
        form_class = model_admin.get_form(self.request)
        for campo in ('us_registro', 'dt_registro',
                      'us_atualizacao', 'dt_atualizacao'):
            self.assertNotIn(campo, form_class.base_fields)

    def test_modelo_documento_legal_auditoria_somente_leitura(self):
        model_admin = admin.site._registry[ModeloDocumentoLegal]
        campos = model_admin.get_readonly_fields(self.request)
        for campo in ('us_registro', 'dt_registro',
                      'us_atualizacao', 'dt_atualizacao'):
            self.assertIn(campo, campos)


class TemplateFileUrlSafeTest(TestCase):
    def test_field_file_renderiza_sem_url_assinada(self):
        from django.template.loader import render_to_string
        class ArquivoRuim:
            name = 'docs/x.pdf'
            def __str__(self):
                return 'docs/x.pdf'
            @property
            def url(self):
                raise RuntimeError('GCS sem assinatura')
        from django import forms
        class F(forms.Form):
            anexo = forms.FileField(required=False, widget=forms.ClearableFileInput)
        class FakeInstance:
            pass
        # apenas valida o filtro/template não estoura
        from admin_cadastros.templatetags.templatetags import file_url
        self.assertEqual(file_url(ArquivoRuim()), '')
