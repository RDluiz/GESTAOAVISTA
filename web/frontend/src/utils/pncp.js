/**
 * pncp.js — helpers do cruzamento PNCP × Contratos.
 *
 * A chave do cruzamento é (CNPJ do órgão, princípio ativo). A normalização
 * aqui precisa bater byte a byte com `services/pncp_service._norm` do backend,
 * senão o selo não encontra o achado.
 */

/** Só os dígitos — CNPJ vem mascarado na base de contratos. */
export const soDigitos = v => String(v ?? '').replace(/\D/g, '')

/** Maiúsculas, sem acento, sem espaço nas pontas. Espelha `_norm` do backend. */
export function normPA(v) {
  const s = String(v ?? '').trim()
  if (!s || ['nan', 'none', 'nat'].includes(s.toLowerCase())) return ''
  return s.normalize('NFD').replace(/[̀-ͯ]/g, '').toUpperCase()
}

/**
 * Chave canônica do cruzamento.
 *
 * Com a descrição, aponta para a APRESENTAÇÃO exata daquela linha de contrato
 * — necessário porque um princípio ativo pode ter várias dosagens e cada uma
 * pode ter ido para um fornecedor diferente. Sem a descrição, é a chave
 * agregada do princípio ativo.
 *
 * Todo o casamento de dose e forma é feito no backend; aqui só se monta a
 * chave a partir do texto que a linha já tem.
 */
export const chavePncp = (cnpj, pa, descricao) =>
  descricao
    ? `${soDigitos(cnpj)}|${normPA(pa)}|${normPA(descricao)}`
    : `${soDigitos(cnpj)}|${normPA(pa)}`

/** Busca a flag da apresentação e cai para a do princípio ativo se não houver. */
export function flagDaLinha(flags, cnpj, pa, descricao) {
  if (!flags) return null
  return flags[chavePncp(cnpj, pa, descricao)] ?? flags[chavePncp(cnpj, pa)] ?? null
}

/**
 * Legenda do olho. A pergunta é de sucessão — quem ficou com o contrato NOVO,
 * o que veio depois que o nosso venceu.
 *
 *   🟢 verde     o contrato novo ficou conosco
 *   🔴 vermelho  o contrato novo ficou com um concorrente
 *   🟡 amarelo   buscamos e não achamos sucessor
 *   ⚪ cinza     ainda não buscamos este item
 */
export const PNCP_STATUS = {
  ABERTO:       { label: 'Proposta aberta', olho: 'azul',  celula: '🔵 Proposta aberta', cor: 'bg-sky-100 text-sky-800 border-sky-200' },
  CONCORRENTE:  { label: 'Concorrente',  olho: 'vermelho', celula: '🔴 Concorrente',  cor: 'bg-red-100 text-red-700 border-red-200' },
  NOSSO:        { label: 'Nosso',        olho: 'verde',    celula: '🟢 Nosso',        cor: 'bg-emerald-100 text-emerald-700 border-emerald-200' },
  // 09/11/2026: INDEFINIDO dizia "Sem vencedor" — falso em 44% dos casos
  // medidos, que eram fracassado/deserto. Agora cada um tem o seu nome.
  SEM_VENCEDOR: { label: 'Sem vencedor (fracassado/deserto)', olho: 'laranja', celula: '🟠 Sem vencedor', cor: 'bg-orange-100 text-orange-700 border-orange-200' },
  INDEFINIDO:   { label: 'Resultado não divulgado', olho: 'amarelo',  celula: '🟡 Resultado não divulgado', cor: 'bg-amber-100 text-amber-700 border-amber-200' },
  SEM_REGISTRO: { label: 'Nada achado',  olho: 'amarelo',  celula: '🟡 Nada achado',  cor: 'bg-amber-100 text-amber-700 border-amber-200' },
  SEM_ITENS:    { label: 'Sem itens legíveis', olho: 'cinza', celula: '⚪ Sem itens legíveis', cor: 'bg-gray-100 text-gray-500 border-gray-200' },
}

export const PNCP_LEGENDA = [
  { cor: 'bg-sky-500',     texto: 'Proposta aberta — dá para disputar' },
  { cor: 'bg-emerald-500', texto: 'Contrato novo ficou conosco' },
  { cor: 'bg-red-500',     texto: 'Contrato novo ficou com concorrente' },
  { cor: 'bg-orange-500',  texto: 'Órgão tentou comprar e não conseguiu (fracassado/deserto) — relançamento provável' },
  { cor: 'bg-amber-400',   texto: 'Buscamos e não achamos contrato novo, ou resultado ainda não divulgado' },
  { cor: 'bg-gray-300',    texto: 'Ainda não buscado — clique no olho' },
]

/**
 * Situação do olho como CHIP: legenda e filtro ao mesmo tempo, no mesmo
 * espírito da barra "Situação atual" da aba Prospecção.
 *
 * A chave é a MESMA cor que `olhoPncp` devolve — assim o chip e o olho da
 * linha nunca podem discordar: quem classifica é uma função só.
 */
export const PNCP_CHIPS = [
  { key: 'azul',     rot: 'Proposta aberta',      cor: 'bg-sky-100 text-sky-800 border-sky-300',            ponto: 'text-sky-500',     dica: 'Disputa aberta agora — dá para entrar.' },
  { key: 'verde',    rot: 'Ficou conosco',        cor: 'bg-emerald-100 text-emerald-800 border-emerald-300', ponto: 'text-emerald-600', dica: 'O contrato novo ficou conosco.' },
  { key: 'vermelho', rot: 'Ficou com concorrente', cor: 'bg-red-100 text-red-700 border-red-300',            ponto: 'text-red-500',     dica: 'O contrato novo ficou com um concorrente.' },
  { key: 'laranja',  rot: 'Fracassado/deserto',    cor: 'bg-orange-100 text-orange-800 border-orange-300',    ponto: 'text-orange-500',  dica: 'Ninguém venceu: o órgão vai precisar relançar.' },
  { key: 'amarelo',  rot: 'Não achamos novo',     cor: 'bg-amber-100 text-amber-800 border-amber-300',       ponto: 'text-amber-600',   dica: 'Buscamos no PNCP e não achamos contrato novo — ou achamos e o resultado ainda não foi divulgado.' },
  { key: 'cinza',    rot: 'Ainda não buscado',    cor: 'bg-gray-100 text-gray-600 border-gray-200',          ponto: 'text-gray-400',    dica: 'Este item ainda não foi consultado no PNCP — clique no olho.' },
]

/** Texto da célula da coluna PNCP (usado no export). '—' = nunca buscado. */
export function celulaPncp(flag) {
  if (!flag) return '—'
  const base = PNCP_STATUS[flag.status]?.celula ?? flag.status
  // "~" = acendeu pelo contrato novo do ÓRGÃO, sem casar ESTA apresentação.
  // O sinal fica na célula para dar para varrer a coluna com o olho e separar
  // o que é certeza do que é leitura de sucessão de apresentação.
  return flag.apresentacao_divergente ? `${base} ~` : base
}

export function corPncp(status) {
  return PNCP_STATUS[status]?.cor ?? 'bg-gray-100 text-gray-500 border-gray-200'
}

/** Cor + tooltip do olho para uma linha de contrato. */
export function olhoPncp(flag) {
  if (!flag) {
    return { cor: 'cinza', titulo: 'PNCP: ainda não buscado. Clique para consultar este princípio ativo.' }
  }
  const info = PNCP_STATUS[flag.status] ?? {}
  const ref = flag.data_referencia ? ` (desde ${fmtDataPncp(flag.data_referencia)})` : ''
  const item = flag.descricao_item ? ` — item "${flag.descricao_item}"` : ''
  const inferido = flag.nivel_casamento === 'inferido'
    ? ' [apresentação inferida: o PNCP não declarou a forma]' : ''
  // Regra do Luiz: marcar mesmo sem casar a apresentação — o órgão
  // provavelmente trocou de apresentação e é essa que vale daqui em diante.
  const divergente = flag.apresentacao_divergente
    ? ' [~ OUTRA APRESENTAÇÃO: o órgão contratou este fornecedor, mas em dose/forma'
      + ' diferente da sua. Provável troca de apresentação — confira na lista de itens]'
    : ''
  let titulo
  switch (flag.status) {
    case 'ABERTO': {
      const prazo = flag.encerramento_proposta ? fmtDataPncp(flag.encerramento_proposta) : ''
      const dias = diasAte(flag.encerramento_proposta)
      titulo = `Proposta ABERTA${prazo ? ` até ${prazo}` : ''}`
        + (dias !== null ? ` (${dias === 0 ? 'encerra hoje' : `faltam ${dias} dia(s)`})` : '')
        + (flag.aberto_inferido
            ? ' — disputa deste princípio ativo no órgão; a apresentação não foi confirmada'
            : item)
      break
    }
    case 'NOSSO':
      titulo = `O contrato novo ficou conosco${ref}: ${flag.fornecedor}${item}${inferido}${divergente}`
      break
    case 'CONCORRENTE':
      titulo = `O contrato novo ficou com ${flag.fornecedor}${ref}${item}${inferido}${divergente}`
      break
    case 'SEM_VENCEDOR':
      // 09/11/2026: ninguém venceu — é prospecção quente, não dúvida.
      titulo = `Ninguém venceu${ref}: item ${flag.situacao_item || 'sem vencedor'} no PNCP — relançamento provável${item}`
        + (flag.apresentacao_divergente
            ? ' [~ OUTRA APRESENTAÇÃO: o órgão tentou comprar esta molécula em dose/forma diferente da sua]'
            : '')
      break
    case 'INDEFINIDO':
      titulo = flag.achados
        ? `${flag.achados} item(ns) deste princípio ativo no PNCP${ref}, mas nenhum casou com esta apresentação — abra para ver quem ganhou o quê`
        : `Nada encontrado no PNCP${ref}`
      break
    default:
      titulo = `Nenhum contrato novo encontrado no PNCP${ref}`
  }
  // Sem sucessor, o último registro conhecido é o que sobra de informação.
  if (!['NOSSO', 'CONCORRENTE'].includes(flag.status) && flag.ultimo_fornecedor) {
    titulo += `. Último registro: ${flag.ultimo_fornecedor}`
      + (flag.ultimo_data ? ` em ${fmtDataPncp(flag.ultimo_data)}` : '')
  }
  return { cor: info.olho ?? 'cinza', titulo }
}

/**
 * Chips da tela de NOVIDADES — mesmas cores e chaves da tela de Contratos,
 * rótulos corrigidos para a unidade certa.
 *
 * Na tela de Contratos a unidade é a LINHA DE CONTRATO e a pergunta é de
 * sucessão, então amarelo quer dizer "buscamos e não achamos contrato novo".
 * Aqui a unidade é o ACHADO: ele EXISTE por definição — o que falta é o
 * vencedor divulgado. Reaproveitar o rótulo de lá colocaria uma frase falsa
 * na tela.
 *
 * O chip cinza não entra: medido em 11/09/2026, uma novidade só aparece com
 * ABERTO, CONCORRENTE, NOSSO ou INDEFINIDO — "ainda não buscado" é impossível
 * para algo que acabou de ser encontrado.
 */
export const PNCP_CHIPS_NOVIDADE = PNCP_CHIPS
  .filter(c => c.key !== 'cinza')
  .map(c => c.key === 'amarelo'
    ? { ...c, rot: 'Sem vencedor divulgado',
        dica: 'O achado existe, mas o PNCP ainda não divulgou quem venceu.' }
    : c)

/**
 * Cor do chip a partir de um status cru do PNCP.
 *
 * `olhoPncp` classifica uma LINHA DE CONTRATO (que tem apresentação casada,
 * marco de sucessão, etc.). Aqui a unidade é o ACHADO solto — uma novidade —,
 * que só tem o status. Mesmo vocabulário de cores, unidade diferente: a tela
 * precisa dizer qual das duas está contando (ver achado_vs_linha na memória).
 */
export const corDoStatus = status => PNCP_STATUS[status]?.olho ?? 'cinza'

/**
 * Conta uma lista de achados nos mesmos chips da tela de Contratos.
 *
 * Chip zerado continua aparecendo: sumir daria a impressão de que aquela
 * situação não existe, quando o certo é dizer que ela está vazia.
 */
export function chipsDeAchados(lista, statusDe = r => r?.status,
                               modelo = PNCP_CHIPS_NOVIDADE) {
  const cont = {}
  for (const r of lista ?? []) {
    const c = corDoStatus(statusDe(r))
    cont[c] = (cont[c] ?? 0) + 1
  }
  return modelo.map(c => ({ ...c, qtd: cont[c.key] ?? 0 }))
}

/** Dias até uma data ISO. Negativo = já passou; null = data ausente. */
export function diasAte(iso) {
  const d = String(iso || '').slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) return null
  const hoje = new Date(); hoje.setHours(0, 0, 0, 0)
  return Math.round((new Date(`${d}T00:00:00`) - hoje) / 86400000)
}

export const fmtDataPncp = d => {
  if (!d) return '—'
  const [a, m, dia] = String(d).slice(0, 10).split('-')
  return a && m && dia ? `${dia}/${m}/${a}` : String(d)
}
