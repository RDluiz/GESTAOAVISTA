# Apresentação para o Business Partner de TI

> Números conferidos no sistema em 04/08/2026. Não invente nenhum — se ele
> pedir para ver, tudo aqui é verificável na tela ou no banco.

---

## A pergunta que ele vai fazer de verdade

Um BP de TI não está avaliando qualidade de código. Ele está respondendo, para
si mesmo: **"isso é shadow IT que eu preciso regularizar, absorver ou
desligar?"**

Sua vantagem é chegar com essa avaliação já feita. Isso te tira do lugar de
"problema a ser administrado" e te põe no de quem trouxe uma proposta.

---

## Abertura (60 segundos)

> "É um sistema que eu construí para resolver [o problema concreto — preencha].
> Hoje ele consolida vendas, contratos, reservas e títulos, e monitora
> licitações públicas no PNCP. São 65 mil vendas e 31 mil linhas de contrato num
> banco de 98 MB.
>
> Construí sozinho, em paralelo com o meu trabalho. Não é produto, é ferramenta
> interna, e eu sei exatamente onde ela é frágil. Queria te mostrar o que faz e
> conversar sobre o que precisaria mudar para ficar dentro das regras de TI."

A última frase é a mais importante. Ela sinaliza que você não está pedindo
permissão nem esperando elogio — está propondo uma conversa técnica de igual
para igual.

---

## Os números (todos conferidos)

| | |
|:--|:--|
| Código | ~25.100 linhas Python, 60 arquivos, + 104 arquivos de front-end |
| Stack | Python 3.10/3.13, FastAPI, SQLite, pandas, React/Vite |
| Dados | 98 MB · 65.692 vendas · 31.500 contratos · 11.021 reservas · 2.159 títulos |
| Usuários | 10 cadastrados no acesso web |
| Testes | 133 automatizados, rodam em 1,4 s |
| Integrações | Outlook (COM), API do PNCP, MobileLink (automação de navegador) |

---

## As quatro perguntas que ele vai fazer

**"Onde ficam os dados?"**
Arquivo SQLite local, na pasta do sistema. Backup é cópia de arquivo. Não há
servidor, não há banco corporativo. Diga isso direto — é a informação que ele
mais precisa e a que define quase todo o resto da conversa.

**"Quem tem acesso?"**
10 usuários, autenticação própria: JWT com HS256, senha em bcrypt, token de 60
minutos, limite de 5 tentativas de login por minuto. Banco de usuários separado
do banco de dados operacional. Não integra com o AD da empresa — e isso é uma
lacuna real, vale reconhecer antes que ele aponte.

**"E se você sair de férias? Ou sair da empresa?"**
A pergunta mais importante que ele vai fazer, e a mais desconfortável. Resposta
honesta: *"Hoje só eu sei manter. É o maior risco do sistema e é exatamente por
isso que eu vim falar com você."* Não minimize. Reconhecer isso é o que abre a
conversa sobre absorção ou documentação.

**"Isso está exposto na internet?"**
Trate como assunto central, na sua iniciativa. Ver abaixo.

---

## O ngrok: leve você mesmo o assunto

Hoje o acesso externo é por túnel ngrok. Para um BP de TI, isso é sistema
interno com dado comercial acessível pela internet por um serviço de terceiro,
fora de qualquer controle de rede da empresa. É o ponto que mais provavelmente
muda o tom da reunião — e a diferença entre ser pego e ter antecipado é enorme.

Sugestão de como dizer:

> "O acesso externo hoje é por ngrok, que eu sei que é solução de contorno e não
> passa por controle de rede nenhum. Foi o que eu tinha à mão para acessar fora
> do escritório. Se fizer sentido oficializar, o certo é entrar na infra de
> vocês — VPN, ou publicar num servidor interno. Queria entender qual caminho
> vocês preferem."

Isso transforma uma auditoria em um pedido de orientação. E é verdade.

**Uma pendência a resolver antes:** o token do ngrok está no arquivo de
configuração e foi considerado comprometido. Revogar leva 2 minutos no painel do
ngrok. Faça isso antes da reunião — se ele perguntar, você responde que já
tratou.

---

## LGPD: aqui você está bem, e é verificável

Esta é a sua resposta mais forte, então não a desperdice sendo vago.

A planilha de origem do ERP traz **15 colunas de dado pessoal**: CPF, nome do
médico, CRM, e-mail, telefone, endereço, bairro, CEP. O sistema importa
**nenhuma delas.**

O que ele grava de identificável é CNPJ de órgão público e nome de hospital —
dado de pessoa jurídica, e público, já que vem de contrato administrativo. A
única referência a paciente é `qtd_pacientes`, uma **contagem agregada** por
item de contrato, sem nenhuma identificação individual.

Como dizer:

> "A planilha de origem tem CPF, médico, CRM, e-mail e telefone. O sistema não
> importa nenhuma dessas colunas — só o que é de pessoa jurídica: CNPJ de órgão
> e nome de hospital. De paciente existe só contagem agregada por item, sem
> identificação. Posso te mostrar a estrutura da tabela."

E mostre. É uma consulta de dez segundos e vale mais que qualquer afirmação.

---

## O que pedir a ele

Uma conversa de BP sem pedido fica no ar. Escolha um ou dois, não os quatro:

1. **Caminho para o acesso externo** — sair do ngrok para algo suportado.
2. **Uma segunda pessoa** que saiba subir e manter, mesmo que superficialmente.
   Ataca o risco de dependência de uma pessoa só.
3. **Parecer sobre onde o banco deveria morar** — hoje é arquivo local.
4. **Integração com o AD** para o login, se a ferramenta for continuar.

---

## O que NÃO fazer

Não apresente como "sistema da empresa" nem como pronto. É ferramenta interna
em uso, e essa honestidade é o que sustenta o resto.

Não prometa prazo. Você não tem tempo alocado para isso.

Não minimize quando ele apontar problema. *"Boa, isso está na minha lista"* é
resposta melhor que defesa — e se for algo que você já sabia, diga que já
sabia.

Não esconda que houve revisão técnica com defeitos encontrados. Pelo contrário:
um sistema que passou por revisão, teve os problemas corrigidos e tem os riscos
documentados é mais confiável que um que ninguém nunca olhou. Você tem 133
testes automatizados para mostrar — inclusive testes que existem porque um bug
real aconteceu.

---

## Se perguntarem sobre IA

Se você usou, diga que usou. É ferramenta, como IDE ou Stack Overflow. O que dá
autoridade não é ter escrito cada linha — é conseguir explicar **por que** as
coisas são como são.

E você consegue: sabe por que o índice de busca está desligado (custa 62% de
disco para ganhar 20 ms), por que a deduplicação de reservas usa lista branca de
13 colunas, por que o caminho do banco virou variável de ambiente, e por que uma
planilha de contratos agora é recusada na importação de vendas. Quem só colou
código não responde isso.
