# Documentos legais — instruções

## Fluxo de negócio
- Tipos e modelos ativos definem os termos disponíveis para um atendimento.
- O termo gerado fica vinculado ao atendimento, paciente e estabelecimento e pode guardar aceite, assinatura, fotos e PDF.
- A listagem permite filtrar e baixar PDFs; a exclusão é definitiva.

## Regras obrigatórias (invariantes)
- Preservar o atendimento e o contexto do paciente em todas as telas.
- Não apresentar exclusão como edição: conteúdo, PDF, assinatura e fotos do documento não podem ser alterados pela tela de detalhe.
- Ajustes visuais não alteram filtros, downloads, confirmação ou destino das ações.
- Os anexos de documentos legais são armazenados diretamente pela pasta raiz (`documentos_legais/`), sem subpastas por atendimento, código, mês ou ano.

## Menu e telas
- Listagem, cadastro, prévia de modelo, PDF e exclusão de documento legal.

## Validações
- Manter os avisos de configuração de tipos/modelos e os estados de assinatura e geração do documento.

## Não fazer
- Não mudar views, forms, serviços, modelos ou JavaScript para ajustes de CSS/HTML.
- Não ocultar confirmação nem explicar a exclusão como reversível.

## Como testar
- Conferir navegação contextual pelo atendimento, listagem, prévia e confirmação de exclusão.
- Executar `python manage.py check`.
