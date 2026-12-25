from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('admin_cadastros', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='ala',
            name='observacao',
            field=models.TextField(blank=True, null=True, verbose_name='Observação'),
        ),
        migrations.AddField(
            model_name='setor',
            name='observacao',
            field=models.TextField(blank=True, null=True, verbose_name='Observação'),
        ),
    ]
