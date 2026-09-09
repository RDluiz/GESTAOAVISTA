# Decisão (09/09/2026) — regra de dose RECUSADA

**Contexto:** a simulação T4.3 mostrou ruído "CLOBAZAM 20 MG × CLOBAZAM 10 MG"
na amostra. Foi proposta uma regra de dose (molécula com dose × descrição com
dose diferente → não casa). **O Luiz recusou, com motivo.**

## Por quê
1. O ruído veio da ENTRADA DE VOCABULÁRIO "CLOBAZAM 20 MG" — dose no nome do
   princípio ativo. A entrada foi **excluída** (commit e63a61a, via
   `VOCABULARIO_EXCLUIDOS`, nunca DELETE). O problema morreu ali.
2. "CLOBAZAM" (sem dose) × "CLOBAZAM 10MG" casa como 'atual' e **DEVE casar**:
   a pergunta da aba é "quem está comprando a minha molécula", não "quem está
   comprando a minha apresentação". Dose diferente no mesmo órgão é
   inteligência de concorrente, não ruído.
3. Uma regra de dose arriscaria o ganho central da §2.5 — a descrição do PNCP
   quase sempre traz dose e a nossa molécula quase nunca — para resolver algo
   que o cadastro resolve.

## Regra que fica
**Se dose voltar como ruído, a causa é entrada de vocabulário com dose no
nome. Excluir a entrada — nunca mudar a régua.**
