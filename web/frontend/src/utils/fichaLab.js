/**
 * Ficha de dados do edital para enviar ao LABORATÓRIO.
 *
 * O QUE É
 * -------
 * Um bloco de texto puro ("RÓTULO: valor") que o consultor copia e cola no
 * e-mail ou WhatsApp que ele mesmo escreve. NÃO gera mensagem, saudação nem
 * assinatura — a abordagem comercial é dele; aqui só saem os fatos.
 *
 * A REGRA QUE DÁ SENTIDO À FUNÇÃO
 * -------------------------------
 * A ficha NUNCA revela DE ONDE o dado veio: nada de "PNCP", número de
 * controle, link do portal ou código de UASG. O que se protege não é o fato
 * (edital de órgão público é público) — é o MÉTODO: a ferramenta, a
 * varredura, a vantagem de ter visto primeiro.
 *
 * Omitir a origem é o desenho. INVENTAR uma origem não é: se o laboratório
 * perguntar, a resposta honesta é que o dado é público.
 *
 * Por isso `limparOrigem` roda sobre TODO texto livre vindo do portal
 * (descrição do item, objeto, órgão, modalidade): essas colunas são digitadas
 * pelo próprio órgão e já foram vistas carregando o número de controle, uma
 * URL ou a sigla do portal dentro delas. Sem a limpeza, a ficha vazaria a
 * origem por dentro de um campo legítimo — e o defeito seria invisível, que é
 * o pior tipo (ver `silencio_da_fonte`).
 *
 * Testado por `tests/test_ficha_lab.py`, que roda ESTE arquivo no Node sobre
 * linhas reais de `pncp_prospeccao` e prova que nenhuma ficha vaza origem.
 */
import { fmtDataPncp } from './pncp.js'
import { hojeISO } from './format.js'

/** Marcas de origem que podem aparecer dentro de texto livre do portal. */
const RE_URL    = /\bhttps?:\/\/\S+|\bwww\.\S+/gi
const RE_PORTAL = /\bPNCP\b|\bcomprasnet\b|\bcompras\.gov\.br\b|\bportal\s+de\s+compras\b/gi
const RE_UASG   = /\bUASG\s*n?º?\s*:?\s*\d*/gi

/** Trunca sem cortar palavra no meio. */
function truncar(txt, max) {
  const t = String(txt || '').trim()
  if (t.length <= max) return t
  const corte = t.slice(0, max)
  const esp = corte.lastIndexOf(' ')
  return (esp > max * 0.6 ? corte.slice(0, esp) : corte).trim() + '…'
}

/**
 * Remove de um texto livre qualquer marca da origem.
 * `numeroControle` e `link` vêm da PRÓPRIA linha: é comum o órgão repetir o
 * número de controle dentro da descrição do item.
 */
export function limparOrigem(texto, { numeroControle = '', link = '' } = {}) {
  let t = String(texto ?? '')
  if (!t.trim()) return ''
  for (const agulha of [numeroControle, link]) {
    const a = String(agulha ?? '').trim()
    // Agulha curta demais sairia no meio de palavra legítima.
    if (a.length >= 4) t = t.split(a).join(' ')
  }
  t = t.replace(RE_URL, ' ').replace(RE_PORTAL, ' ').replace(RE_UASG, ' ')
  return t.replace(/\s{2,}/g, ' ').trim()
}

/** Dias entre duas datas ISO. Meio-dia dos dois lados: sem susto de fuso. */
function diasEntre(isoAlvo, isoHoje) {
  const alvo = String(isoAlvo || '').slice(0, 10)
  const hoje = String(isoHoje || '').slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(alvo) || !/^\d{4}-\d{2}-\d{2}$/.test(hoje)) return null
  const a = new Date(`${alvo}T12:00:00`)
  const h = new Date(`${hoje}T12:00:00`)
  if (isNaN(a.getTime()) || isNaN(h.getTime())) return null
  return Math.round((a - h) / 86400000)
}

/** Número em pt-BR, sem inventar unidade. */
function fmtQtde(v) {
  const n = Number(v)
  if (!n || !isFinite(n)) return ''
  return n % 1 === 0
    ? n.toLocaleString('pt-BR')
    : n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function fmtMoeda(v) {
  const n = Number(v)
  if (!n || !isFinite(n)) return ''
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}

/** Estágios em que pedir credenciamento ainda faz sentido. */
export const ESTAGIOS_COM_FICHA = ['Proposta aberta', 'Prazo encerrado']

export function temFicha(estagio) {
  return ESTAGIOS_COM_FICHA.includes(String(estagio || '').trim())
}

/**
 * Monta a ficha. Toda linha sem dado é OMITIDA inteira — nunca "-", nunca
 * "undefined".
 *
 * opts:
 *   nomearOrgao       (true)  nomeia o comprador; false troca por REGIÃO
 *   incluirQuantidade (true)
 *   incluirValor      (false) DESLIGADO de propósito: mandar o valor estimado
 *                             entrega o teto ao fabricante antes da conversa.
 *   hoje              (ISO)   injetável para teste; default = data de hoje
 */
export function temValor(o = {})       { return Number(o?.valor_total) > 0 || Number(o?.preco_unitario) > 0 }
export function temQuantidade(o = {})  { return Number(o?.quantidade) > 0 }

/**
 * Prazo da proposta, já interpretado. Devolve null quando o edital não tem
 * data — e aí quem chama OMITE a linha, nunca escreve "sem prazo".
 * `urgencia` serve só para a cor do cartão: 'hoje' | 'urgente' | 'normal' |
 * 'encerrado'.
 */
export function prazoFichaLab(o = {}, hoje = null) {
  const data = fmtDataPncp(o.encerramento_proposta)
  if (!data) return null
  const d = diasEntre(o.encerramento_proposta, hoje || hojeISO())
  if (d === null)   return { rotulo: 'PRAZO PARA PROPOSTA', valor: data, dias: null, urgencia: 'normal' }
  if (d < 0)        return { rotulo: 'PRAZO ENCERRADO EM',  valor: data, dias: d, urgencia: 'encerrado' }
  if (d === 0)      return { rotulo: 'PRAZO PARA PROPOSTA', valor: `${data} (encerra HOJE)`, dias: 0, urgencia: 'hoje' }
  return {
    rotulo: 'PRAZO PARA PROPOSTA',
    valor: `${data} (${d} ${d === 1 ? 'dia' : 'dias'})`,
    dias: d,
    urgencia: d <= 7 ? 'urgente' : 'normal',
  }
}

/**
 * Os campos da ficha, em ordem, já limpos de origem. FONTE ÚNICA: o texto
 * (`montarFichaLab`) e o cartão visual da tela leem desta mesma lista — duas
 * montagens paralelas divergiriam no primeiro ajuste, e só uma delas estaria
 * coberta pelo teste-guarda.
 *
 * Campo sem dado simplesmente NÃO entra na lista.
 *
 * opts:
 *   nomearOrgao       (true)  nomeia o comprador; false troca por REGIÃO
 *   incluirQuantidade (true)
 *   incluirValor      (false) DESLIGADO de propósito: mandar o valor estimado
 *                             entrega o teto ao fabricante antes da conversa.
 *   hoje              (ISO)   injetável para teste; default = hoje
 */
export function camposFichaLab(o = {}, opts = {}) {
  const {
    nomearOrgao = true,
    incluirQuantidade = true,
    incluirValor = false,
    hoje = null,
  } = opts

  const ctx = { numeroControle: o.numero_controle, link: o.link }
  const limpo = t => limparOrigem(t, ctx)

  const campos = []
  const add = (rotulo, valor, extra = {}) => {
    const v = String(valor ?? '').trim()
    if (v) campos.push({ rotulo, valor: v, ...extra })
  }

  add('PRINCÍPIO ATIVO', limpo(o.principio_ativo), { destaque: true })
  // A descrição do item é a melhor apresentação; sem ela, o objeto do edital
  // truncado ainda diz ao laboratório do que se trata.
  add('APRESENTAÇÃO', limpo(o.descricao_item) || truncar(limpo(o.objeto), 160))

  const local = [o.municipio, o.uf].filter(Boolean).join('/')
  // `unidade` fica de fora de propósito: nome de unidade administrativa é
  // pista de origem tão boa quanto a UASG.
  // Sem nome de órgão NÃO vira "COMPRADOR: PB" — uma UF não é um comprador, e
  // rótulo que mente é pior que campo ausente. Cai para REGIÃO.
  const nomeOrgao = nomearOrgao ? limpo(o.orgao) : ''
  if (nomeOrgao) add('COMPRADOR', [nomeOrgao, local].filter(Boolean).join(' — '))
  else           add('REGIÃO', local || o.uf || '')

  add('MODALIDADE', limpo(o.modalidade))
  add('PUBLICAÇÃO', fmtDataPncp(o.data_publicacao))

  const prazo = prazoFichaLab(o, hoje)
  if (prazo) add(prazo.rotulo, prazo.valor, { urgencia: prazo.urgencia })

  if (incluirQuantidade) add('QUANTIDADE', fmtQtde(o.quantidade))
  if (incluirValor) {
    // Edital sem valor_total mas com preço unitário: o rótulo DIZ qual é.
    if (Number(o.valor_total) > 0)        add('VALOR ESTIMADO', fmtMoeda(o.valor_total))
    else if (Number(o.preco_unitario) > 0) add('PREÇO UNITÁRIO ESTIMADO', fmtMoeda(o.preco_unitario))
  }

  return campos
}

/** A ficha em texto puro, para copiar e colar. */
export function montarFichaLab(o = {}, opts = {}) {
  return camposFichaLab(o, opts).map(c => `${c.rotulo}: ${c.valor}`).join('\n')
}
