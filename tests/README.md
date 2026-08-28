# Testes — GESTÃO A VISTA

## Rodar

```bat
pip install -r requirements-dev.txt
pytest
```

Da raiz do projeto (`RESERVA`). Leva menos de 2 segundos e não toca em nenhum
dado real: todo teste usa banco temporário que o pytest apaga no fim.

Comandos úteis:

```bat
pytest -v                      :: nome de cada teste
pytest tests/test_reservas.py  :: só um arquivo
pytest -k hash                 :: só testes com "hash" no nome
pytest --lf                    :: só os que falharam da última vez
```

## O que estes testes são — e o que não são

São **testes de caracterização**: travam o comportamento *atual* do sistema, que
está em produção e funciona. Não afirmam qual seria o comportamento *ideal*.

A diferença importa na hora que um quebra. Quebrou significa **"você mudou um
comportamento — foi de propósito?"**, não necessariamente "você errou".

- Foi de propósito? Atualize o teste no mesmo commit e escreva no comentário
  por quê. O teste vira o registro da decisão.
- Não foi? Você acabou de evitar um bug que iria para produção em silêncio.

Os valores esperados foram obtidos **executando** as funções contra o código
atual, nunca escritos de cabeça. Se adicionar casos, faça igual: rode a função,
veja o que ela devolve, e só então escreva a asserção. Teste escrito de memória
codifica o seu palpite, não o sistema.

## Cobertura atual: 93 testes

| Arquivo | O que protege |
|:--|:--|
| `test_chaves.py` | `hash_venda`, `normalizar_num_contrato`, `normalizar_empenho_ne`, `normalizar_uf` — as chaves que decidem se duas linhas são a mesma coisa |
| `test_parsers.py` | datas, valores em real, extração de empenho/modalidade/contrato da observação da NF |
| `test_reservas.py` | `recalcular_reservas` — a regra de negócio mais delicada do sistema |
| `test_database.py` | resolução do caminho do banco, schema, busca por termo |

## Estes testes pegam bugs de verdade?

Sim — verificado reintroduzindo cada bug real numa cópia do projeto e
confirmando que a suíte fica vermelha:

| Bug reintroduzido | Resultado |
|:--|:--|
| Tokenizer FTS `unicode61` (semântica de palavra, não substring) | 6 testes falham |
| Índice `idx_vendas_hash` deixa de ser UNIQUE | 1 teste falha |
| `QTD` e `STATUS` entram na identidade da reserva | 3 testes falham |
| `EMPENHO` sai da identidade da reserva | 1 teste falha |
| Parser de observação com semântica trocada | 1 teste falha |

Um teste que passa não prova nada — prova é ele **falhar** quando devia.
Ao escrever teste novo, quebre o código de propósito uma vez e confirme que ele
acusa. Se não acusar, o teste não protege nada.

## O que ainda NÃO tem teste

Registrado para ninguém confundir "suíte verde" com "sistema testado":

- **Rotas da API** — nenhuma. O próximo passo mais valioso: `TestClient` do
  FastAPI cobrindo login, permissão de admin e as rotas de importação.
- **`views/main_window.py`** — 5.814 linhas de interface, zero cobertura.
  Interface é caro de testar; a lógica de negócio que estiver lá dentro
  deveria sair para `services/` e ser testada lá.
- **Importação de planilha ponta a ponta** — daria para fazer com um `.xlsx`
  pequeno versionado junto, como fixture.
- **Integrações externas** (Outlook, PNCP, MobileLink) — dependem de rede e de
  máquina Windows. O caminho é isolar a leitura por trás de uma interface e
  testar o processamento com dado gravado.

## Onde colocar teste novo

Função pura em `services/utils.py` → o arquivo correspondente aqui.
Comportamento de banco → `test_database.py`, sempre com a fixture `db_vazio`.
Nunca aponte teste para `dados.db`: além do risco de escrita, o resultado
passaria a depender do estado da produção e falharia de forma aleatória.
