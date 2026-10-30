/**
 * format.js — Utilitários de formatação centralizados
 *
 * Regras:
 *  - parseBRL aceita tanto strings BRL ("1.821,67", "R$ 1.821,67")
 *    quanto floats do Python ("1821.6666667") sem inflar o valor.
 *  - Nunca remover pontos sem verificar se há vírgula primeiro.
 *  - Todos os valores monetários seguem o padrão "R$ 1.821,67".
 *  - Datas saem sempre em "DD/MM/YYYY".
 *  - Quantidades sem decimais se o valor for inteiro.
 */

/* ─── Parsers ──────────────────────────────────────────────────────── */

/**
 * Converte qualquer representação numérica em número JS.
 * Suporta:
 *   "R$ 1.821,67"  → 1821.67
 *   "1821.6666667" → 1821.67  (float Python)
 *   "1821,67"      → 1821.67  (BRL sem pontos de milhar)
 *   ""  / null     → NaN
 */
export function parseBRL(val) {
  if (val === null || val === undefined || val === '' || val === 'nan' || val === 'None') return NaN
  let s = String(val).replace(/R\$\s?/g, '').trim()
  if (s === '' || s === '-' || s === '—') return NaN
  if (s.includes(',')) {
    // Formato pt-BR: vírgula é separador decimal, pontos são de milhar
    s = s.replace(/\./g, '').replace(',', '.')
  }
  // Formato Python / en-US: ponto é decimal — parseFloat direto
  return parseFloat(s)
}

/** Alias mais curto */
export const toNum = parseBRL

/**
 * Chave de ORDENAÇÃO de data: timestamp (ms) ou null. Aceita "DD/MM/AAAA",
 * "AAAA-MM-DD", com ou sem hora ("29/10/2026 14:05", "2026-10-29T14:05").
 *
 * 30/10/2026: colunas como PUBLICADO/ENCERRA chegavam à tabela como texto
 * "29/10/2026" e a ordenação de texto convertia isso no número 29 — a
 * tabela ordenava pelo DIA. A tabela agora reconhece data pelo conteúdo.
 */
export function chaveData(val) {
  if (val === null || val === undefined) return null
  if (val instanceof Date) return isNaN(val.getTime()) ? null : val.getTime()
  const s = String(val).trim()
  let m = s.match(/^(\d{2})\/(\d{2})\/(\d{4})(?:[ T,]+(\d{1,2}):(\d{2}))?/)
  if (m) return new Date(+m[3], +m[2] - 1, +m[1], +(m[4] || 0), +(m[5] || 0)).getTime()
  m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2}))?/)
  if (m) return new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0)).getTime()
  return null
}

/**
 * Chave de ordenação de PRAZO em dias ("12 dia(s)", "3 dias", "HOJE",
 * "encerrado"/"passou"). null quando não é um prazo.
 */
export function chavePrazo(val) {
  const s = String(val ?? '').trim().toLowerCase()
  if (!s) return null
  if (s === 'hoje') return 0
  if (s === 'encerrado' || s === 'passou') return -1
  const m = s.match(/^(-?\d+)\s*dia/)
  return m ? Number(m[1]) : null
}

/** Converte string de data para objeto Date (aceita YYYY-MM-DD e DD/MM/YYYY) */
export function toDate(val) {
  if (!val || val === '' || val === 'nan' || val === 'None' || val === '-' || val === '—') return null
  const s = String(val).trim()
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return new Date(s.slice(0, 10) + 'T00:00:00')
  if (/^\d{2}\/\d{2}\/\d{4}/.test(s)) {
    const [d, m, y] = s.slice(0, 10).split('/')
    return new Date(`${y}-${m}-${d}T00:00:00`)
  }
  const d = new Date(s)
  return isNaN(d.getTime()) ? null : d
}

/**
 * Data em ISO YYYY-MM-DD no fuso LOCAL.
 *
 * NÃO use `new Date().toISOString().slice(0,10)` para data de filtro:
 * toISOString converte para UTC e, das 21h à meia-noite no Brasil, devolve
 * AMANHÃ. Era assim que a Auditoria e a importação do Outlook encolhiam a
 * janela de busca em um dia — sem avisar. Mesma família do DATE('now') que
 * foi corrigido no SQL.
 */
export function isoLocal(d = new Date()) {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const dia = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${dia}`
}

/** Hoje em ISO YYYY-MM-DD, fuso local. */
export const hojeISO = () => isoLocal()

/**
 * Hoje à meia-noite LOCAL, para comparar com datas sem hora.
 * Comparar uma data pura com `new Date()` (que carrega a hora atual) faz o
 * contrato que vence HOJE contar como vencido.
 */
export function hojeMeiaNoite() {
  const d = new Date()
  d.setHours(0, 0, 0, 0)
  return d
}

/* ─── CSV ──────────────────────────────────────────────────────────── */

/** Separador dos CSV do sistema (Excel pt-BR abre ';' direto, sem assistente). */
export const SEP_CSV = ';'

/**
 * Escapa um valor para o CSV separado por ';'.
 *
 * O ';' TEM de estar na lista. Bug real de 11/09/2026: o escape só protegia
 * aspas, vírgula e quebra de linha, então um princípio ativo com mais de uma
 * molécula — "BUDESONIDA;FUMARATO DE FORMOTEROL DI-HIDRATADO" — saía sem aspas,
 * o Excel quebrava em duas colunas e TODAS as colunas seguintes daquela linha
 * andavam para a direita. Medido: 676 linhas do Relatório e 3.626 de Contratos
 * (princípio ativo, validade exigida, processo).
 *
 * Use SEMPRE esta função — não escreva um escape local por arquivo, foi assim
 * que quatro cópias divergiram e duas ficaram erradas.
 */
export function escaparCSV(val) {
  const s = String(val ?? '')
  return /[";,\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

/** Monta uma linha de CSV já escapada. */
export const linhaCSV = (valores) => valores.map(escaparCSV).join(SEP_CSV)

/* ─── Formatters ───────────────────────────────────────────────────── */

/**
 * Formata número como moeda BRL completa: "R$ 1.821,67"
 * Aceita number, string float Python, string BRL.
 */
export function fmtBRL(val) {
  if (val === null || val === undefined || val === '' || val === '—') return '—'
  const n = typeof val === 'number' ? val : parseBRL(val)
  if (isNaN(n)) return String(val)
  return 'R$ ' + n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/**
 * Formata número como moeda BRL abreviada para KPIs/cards:
 *   ≥ 1B → "R$ 1,2B"
 *   ≥ 1M → "R$ 1,2M"
 *   ≥ 1K → "R$ 1.234K"
 *   else → fmtBRL completo
 */
export function fmtBRLM(val) {
  const n = typeof val === 'number' ? val : parseBRL(val)
  if (isNaN(n)) return '—'
  const sinal = n < 0 ? '-' : ''
  const a = Math.abs(n)
  if (a >= 1e9) return `${sinal}R$ ${(a / 1e9).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}B`
  if (a >= 1e6) return `${sinal}R$ ${(a / 1e6).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}M`
  if (a >= 1e3) return `${sinal}R$ ${(a / 1e3).toLocaleString('pt-BR', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}K`
  return fmtBRL(n)
}

/**
 * Formata quantidade numérica:
 *   inteiro → "1.822"
 *   decimal → "1.821,67"
 */
export function fmtQty(val, decimais = null) {
  const n = typeof val === 'number' ? val : parseBRL(val)
  if (isNaN(n)) return '—'
  if (decimais !== null) {
    return n.toLocaleString('pt-BR', { minimumFractionDigits: decimais, maximumFractionDigits: decimais })
  }
  const isInt = Number.isInteger(n) || Math.abs(n - Math.round(n)) < 1e-9
  return isInt
    ? Math.round(n).toLocaleString('pt-BR')
    : n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/**
 * Formata número simples (sem R$): "1.821,67"
 */
export function fmtNum(val, decimais = 2) {
  const n = typeof val === 'number' ? val : parseBRL(val)
  if (isNaN(n)) return '—'
  return n.toLocaleString('pt-BR', { minimumFractionDigits: decimais, maximumFractionDigits: decimais })
}

/**
 * Formata data para "DD/MM/YYYY"
 * Aceita "YYYY-MM-DD", "DD/MM/YYYY", ou objeto Date.
 */
export function fmtDate(val) {
  if (!val || val === '' || val === '-' || val === '—' || val === 'nan' || val === 'None') return '—'
  const d = val instanceof Date ? val : toDate(String(val))
  if (!d) return String(val)
  return d.toLocaleDateString('pt-BR')
}

/**
 * Formata percentual: "12,5%"
 */
export function fmtPct(val, decimais = 1) {
  const n = typeof val === 'number' ? val : parseFloat(String(val ?? '').replace('%', '').replace(',', '.'))
  if (isNaN(n)) return '—'
  return n.toLocaleString('pt-BR', { minimumFractionDigits: decimais, maximumFractionDigits: decimais }) + '%'
}

/**
 * Formata variação com sinal: "+12,5%" / "-3,2%"
 */
export function fmtVar(val, decimais = 1) {
  const n = typeof val === 'number' ? val : parseFloat(String(val ?? '').replace('%', '').replace(',', '.'))
  if (isNaN(n)) return '—'
  const s = n.toLocaleString('pt-BR', { minimumFractionDigits: decimais, maximumFractionDigits: decimais })
  return (n >= 0 ? '+' : '') + s + '%'
}

/* ─── Detecção de tipo por nome de coluna (para DataTable) ─────────── */

/**
 * Retorna o tipo semântico de uma coluna baseado no nome.
 * Tipos: 'brl' | 'qty' | 'date' | 'pct' | 'text'
 */
export function detectTipo(col) {
  const c = (col || '').toUpperCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
  // Quantidades explícitas — verificar antes de monetários para evitar falsos positivos
  if (/QTD|QTDE|QUANTIDADE|UNID|DOSES|PACIENTES|REGISTROS|ITENS|COUNT/.test(c)) return 'qty'
  // SALDO e FATURADO neste domínio são sempre qtd de unidades (não R$)
  // Exceção: se contiver "VL", "VALOR" ou "R$" no mesmo nome → monetário
  if (/SALDO|FATURADO/.test(c) && !/VALOR|VLR|VL\b|R\$/.test(c)) return 'qty'
  // Monetários: VALOR, VL TOTAL, RECEITA, PRECO, etc.
  if (
    /VALOR|VL\s*TOTAL|VLR|ESTIMADO|VOLUME|RECEITA|PRECO|EMPENHOS|DIFERENCA|VAR\.\s*R/.test(c) &&
    !/QTD|QTDE/.test(c)
  ) return 'brl'
  if (/DATA|DT_|^DT |DATE|EMISSAO|VENCIMENTO|VIGENCIA|CRIACAO|ULT\.\s*COMPRA/.test(c)) return 'date'
  if (/PERCENT|CRESC|PART\.?%|ACUM\.?%|CONVERS|CRESCIMENTO/.test(c)) return 'pct'
  return 'text'
}

/**
 * Formata um valor de célula de tabela de acordo com o tipo detectado.
 * Valor vazio/nulo → "—"
 */
export function formatVal(val, tipo) {
  if (val === null || val === undefined || val === '' || val === 'nan' || val === 'None') return '—'
  const s = String(val).trim()
  if (s === '' || s === 'nan' || s === 'None') return '—'

  switch (tipo) {
    case 'brl': return fmtBRL(s)
    case 'qty': return fmtQty(s)
    case 'date': return fmtDate(s)
    case 'pct': return fmtPct(s)
    default: {
      // texto genérico: se for número puro, aplica separador de milhar
      const n = parseBRL(s)
      if (!isNaN(n) && /^[\d.,-]+$/.test(s)) return fmtQty(s)
      return s
    }
  }
}

/**
 * Alinhamento de célula por tipo: numéricos à direita, texto à esquerda.
 */
export function cellAlign(tipo) {
  return tipo === 'brl' || tipo === 'qty' || tipo === 'pct' ? 'text-right' : 'text-left'
}
