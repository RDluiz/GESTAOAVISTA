"""Dados abertos dos estados — compras e pagamentos da Saúde de todos os fornecedores.

Primeira entrega (27/10/2026): aba Mercado. Duas fontes:

- PB: API de Dados Abertos da Paraíba (api.dados.pb.gov.br) — notas de empenho
  e autorizações de pagamento da Secretaria de Estado da Saúde. Ver `pb.py`.
- CE: API do Ceará Transparente — contratos da Secretaria da Saúde e dos
  hospitais estaduais. Ver `ce.py`.

Desenho (docs/PLANO_DADOS_PUBLICOS.md):

- Um ADAPTADOR por fonte (`pb.py`, `ce.py`) que conhece endereço, filtros,
  formato de CNPJ, paginação e o que conta como "vazio". Ele devolve linhas
  no modelo comum (`comum.Compra`, `comum.Pagamento`) e um relatório de
  completude por mês.
- `repositorio.py` grava por chave (upsert), registra a coleta de cada mês em
  `dp_coletas` e NUNCA apaga por ausência (regra do silêncio da fonte).
- `consultas.py` lê só o banco local: a tela nunca chama a API.
- `coleta.py` orquestra: rotina diária (mês atual e anterior) e carga de um
  período, com a trava de rotina do sistema.

Armadilhas medidas em 27/10/2026 e cobertas por teste (tests/test_dados_publicos.py):
CNPJ do credor com e sem zero à esquerda conforme o mês (PB); "nada encontrado"
devolvido como 404, com a mensagem em `detail` ou em `message` conforme a
consulta (PB); anulação de empenho registrada como OUTRO documento (PB);
filtros de fornecedor ignorados em silêncio (CE) e página HTML de erro sob
pedidos simultâneos (CE).
"""
