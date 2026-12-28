from django.db import models
from django.core.validators import FileExtensionValidator
from multiupload.fields import MultiFileField
from dominios.utils import validate_anexo_file
from django.utils import timezone
from django.contrib.auth.models import User
from dominios.choices import status_choices
from admin_cadastros.models import Estabelecimento
from dominios.text_validators import validate_evolucao_like_text
# Create your models here.


# Modelo principal para as oficioss
class Oficios(models.Model):

    observacao = models.CharField(max_length=255, verbose_name="Observações")

    oficio = models.TextField(validators=[validate_evolucao_like_text])

    anexo = models.FileField(upload_to='anexos/oficios/', blank=True, null=True, help_text='Adicione arquivos dos formatos PDF, JPG, JPEG, PNG.',
                             validators=[FileExtensionValidator(['pdf', 'jpg', 'jpeg', 'png']), validate_anexo_file])

    # FK OPCIONAL para AcordoFaturamento: diferencie ofícios criados por
    # acordo (botão "Enviar Ofício" na listagem de acordos) e permite
    # recuperar o PDF relacionado lá. Import tardio para evitar ciclo.
    acordo_faturamento = models.ForeignKey(
        'admin_faturas.AcordoFaturamento', on_delete=models.PROTECT,
        blank=True, null=True, related_name='oficios',
        verbose_name='Acordo de Faturamento',
        help_text='Preenchido quando o ofício é gerado por um acordo.')

    estabelecimento = models.ForeignKey(
        Estabelecimento, on_delete=models.PROTECT)

    assinar = models.BooleanField(default=True)

    dt_registro = models.DateTimeField(
        default=timezone.now, null=True, verbose_name='Dt.Registro')
    us_registro = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, related_name='oficios_criado_por', verbose_name='Us.Registro')
    dt_atualizacao = models.DateTimeField(
        blank=True, null=True, default=None, verbose_name='Dt.Atualização')
    us_atualizacao = models.ForeignKey(
        User, on_delete=models.PROTECT, blank=True, null=True, related_name='oficios_atualizado_por', verbose_name='Us.Atualização')
    status = models.CharField(
        max_length=1, choices=status_choices, default='A')

    class Meta:
        verbose_name = "oficios"
        verbose_name_plural = "oficioss"
        ordering = ["-pk"]

    def __str__(self):
        return f"{self.pk}"

    # ------------------------------------------------------------------
    # Link mailto: destinatários vêm da empresa do PAGADOR do ACORDO
    # relacionado (acordo_faturamento.pagador_pj.email — aceita vários
    # separados por ',' ou ';'). Sem acordo/e-mail → mailto simples.
    # ------------------------------------------------------------------
    @property
    def mailto_destinatarios(self):
        """E-mails (vírgula-separados) do pagador do acordo relacionado."""
        if not self.acordo_faturamento_id:
            return ''
        pagador = self.acordo_faturamento.pagador_pj
        valor_email = getattr(pagador, 'email', '') if pagador else ''
        if not valor_email:
            return ''
        import re
        itens = [e.strip() for e in re.split(r'[,;]', valor_email) if e.strip()]
        return ','.join(itens)

    @property
    def mailto_renovacao(self):
        """URL mailto pronta: destinatários (se houver) + assunto + corpo."""
        if self.acordo_faturamento_id:
            from urllib.parse import quote
            base = 'mailto:'
            if self.mailto_destinatarios:
                base += self.mailto_destinatarios + '?'
            else:
                base += '?'
            return (
                f'{base}subject={quote(self.observacao)}'
                f'&body={quote("Segue em anexo o ofício. Atenciosamente,")}'
            )

        from dominios.utils import montar_mailto_documento
        return montar_mailto_documento(
            self.observacao, self.oficio, 'ofício')
