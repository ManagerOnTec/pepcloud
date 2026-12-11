from django.contrib import admin
from django.urls import path, include, reverse_lazy
from django.conf import settings
from django.conf.urls.static import static
from admin_relatorios.views import TextoPadraoFiltradoPorTipoView
from admin_financeiro.conciliacao_view import (
    conciliacao_index, conciliacao_detalhe,
)
from pepcloud.admin_site import get_admin_urls

handler500 = 'pepcloud.error_handling.server_error'
handler404 = 'pepcloud.error_handling.page_not_found'

# Define o destino do link "Ver o site" no Django Admin.
admin.site.site_url = reverse_lazy('select_estabelecimento')

urlpatterns = [
    path('', include('contas.urls')),
    path('admin_cadastros/', include('admin_cadastros.urls')),

    path('admin_cadastros_assistenciais/',
         include('admin_cadastros_assistenciais.urls')),
    path('atendimentos/', include('atendimentos.urls')),
    path('agenda/', include('agenda_pacientes.urls')),
    path('gtd/', include('gestao_tarefas_documentos.urls')),
    path('gp/', include('gestao_pessoas.urls')),
    path('leitos/', include('gestao_leitos.urls')),
    path('prontuarios/', include('prontuarios.urls')),
    path('oficios/', include('oficios.urls')),
    path('orcamentos/', include('orcamentos.urls')),
    path('atas/', include('atas.urls')),
    path('documentos-legais/', include('documentos_legais.urls')),
    path('admin_prescricoes/', include('admin_prescricoes.urls')),
    path('admin_pagamentos/', include('admin_pagamentos.urls')),
    path('relatorios/', include('gerador_relatorios.urls')),

    # Login/logout do admin redirecionam para a tela única do sistema.
    # Ver pepcloud/admin_site.py.
    path('admin/', (get_admin_urls(), 'admin', 'admin')),
    path('admin_estoques/', include('admin_estoques.urls')),

    path('select2/', include('django_select2.urls')),
    path('chaining/', include('smart_selects.urls')),
    # CONCILIAÇÃO BANCÁRIA — tela própria do financeiro (fora da competência)
    path('conciliacao-bancaria/', conciliacao_index,
         name='admin_financeiro_conciliacao'),
    path('conciliacao-bancaria/<int:extrato_id>/', conciliacao_detalhe,
         name='admin_financeiro_conciliacao_detalhe'),
    path(
        'texto-padrao/<str:tipo_documento>/',  # Ex: /texto-padrao/atas/
        TextoPadraoFiltradoPorTipoView.as_view(),
        name='texto_padrao_filtrado_por_tipo'
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL,
                          document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL,
                          document_root=settings.STATIC_ROOT)
