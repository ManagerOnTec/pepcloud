from django.db import migrations, models
import django.core.validators

import documentos_legais.models


class Migration(migrations.Migration):

    dependencies = [
        ('documentos_legais', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='documentolegalinternacao',
            name='assinatura_imagem',
            field=models.ImageField(
                blank=True, null=True,
                upload_to=documentos_legais.models.assinatura_upload_path,
                verbose_name='Assinatura Desenhada'),
        ),
        migrations.AlterField(
            model_name='documentolegalinternacao',
            name='foto_documento',
            field=models.ImageField(
                blank=True, null=True,
                upload_to=documentos_legais.models.foto_documento_upload_path,
                validators=[django.core.validators.FileExtensionValidator(
                    ['jpg', 'jpeg', 'png', 'webp'])],
                help_text='Foto do documento de identificação do responsável, capturada junto da selfie.',
                verbose_name='Foto do Documento'),
        ),
        migrations.AlterField(
            model_name='documentolegalinternacao',
            name='selfie',
            field=models.ImageField(
                blank=True, null=True,
                upload_to=documentos_legais.models.selfie_upload_path,
                validators=[django.core.validators.FileExtensionValidator(
                    ['jpg', 'jpeg', 'png', 'webp'])],
                help_text='Foto (selfie) do responsável capturada na validação.',
                verbose_name='Foto do Responsável'),
        ),
        migrations.AlterField(
            model_name='documentolegalinternacao',
            name='pdf_gerado',
            field=models.FileField(
                blank=True, null=True,
                upload_to=documentos_legais.models.pdf_upload_path,
                verbose_name='PDF Gerado'),
        ),
    ]