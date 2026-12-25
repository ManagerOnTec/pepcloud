# admin_estoques — instruções

## Fluxo de negócio
1. Tipos de Produto classificam Grupos; Grupos classificam Produtos.
2. Produtos também podem ser classificados por Classe, Subclasse, Categoria e Via de Administração.
3. O admin oferece filtros superiores combináveis para Tipo, Grupo, Classe, Via, Medicamento, Prescritível e Princípio ativo.

## Regras obrigatórias (invariantes)
- Medicamento é uma classificação do Grupo (`Grupo.grupo_de_medicamento`), não um campo de Produto.
- Prescritível quando o grupo libera (`Grupo.pode_ser_prescrito`) ou o próprio produto tem a exceção (`Produto.pode_ser_prescrito`).
- As queries dos filtros do topo precisam preservar os filtros nativos do admin e poder ser combinadas.
- A listagem de Produtos deve aceitar `?all=1` para montar a tabela com todos os registros do recorte atual, sem o limite padrão do Django.
- Admins seguem o padrão obrigatório dos admins do `AGENTS.md`.

## Menu e telas
- 1. Tipos de Produtos · 2. Grupos · 3. Classes · 4. Sub Classes · 5. Categorias · 6. Unidades de Medidas · 7. Vias de Administração · 8. Produtos.
- As telas de Grupo e Produto exibem KPIs e filtros superiores.

## Validações
- Filtros inválidos não devem derrubar a listagem.
- O filtro de prescritibilidade considera tanto o Grupo quanto a exceção do Produto.

## Não fazer
- Não filtrar medicamentos por um campo inexistente em Produto.
- Não substituir o queryset do ChangeList por uma query que perca os filtros nativos.

## Como testar
- Testar a listagem real do admin autenticada e verificar os registros retornados pelos filtros do topo.
- Cobrir os filtros combinados de Tipo, Medicamento e Prescritível.
- Rodar `manage.py check` antes de concluir.
