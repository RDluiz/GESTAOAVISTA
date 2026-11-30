/**
 * Ordenação de tabelas pelo clique no cabeçalho (23/11/2026).
 *
 * Pedido do Luiz: em Títulos (Abertos, Inadimplência, Risco 90 dias) e nas
 * demais tabelas feitas à mão, classificar por valor, data e A–Z clicando no
 * cabeçalho — e o que sai da tela (Copiar, Email Outlook, Notificação) segue
 * a MESMA ordem da tela.
 *
 * Funções puras, sem React: o hook `useOrdenacao` usa daqui e o teste
 * (tests/test_ordenacao_tabelas.py, via scripts/ordenacao_cli.mjs) roda a
 * função de verdade no Node.
 *
 * Tipos de coluna:
 *   'num'   R$ 1.234,56 · 1234.56 · "129" · "-3" · "38d"
 *   'data'  dd/mm/aaaa · dd.mm.aaaa (SAP) · aaaa-mm-dd[ hh:mm:ss]
 *   'mes'   "OUTUBRO/2026" (texto que não for mês — ex.: "PERDA" — vai ao fim)
 *   'texto' A–Z em português, sem diferenciar acento/maiúscula ("2" < "10")
 *
 * Vazio ('', '-', '—', null) vai SEMPRE para o fim, nas duas direções.
 * Empate mantém a ordem que veio do servidor (sort estável).
 */

const MESES = {
  JANEIRO: 1, FEVEREIRO: 2, MARCO: 3, 'MARÇO': 3, ABRIL: 4, MAIO: 5, JUNHO: 6,
  JULHO: 7, AGOSTO: 8, SETEMBRO: 9, OUTUBRO: 10, NOVEMBRO: 11, DEZEMBRO: 12,
}

function vazio(v) {
  if (v === null || v === undefined) return true
  const s = String(v).trim()
  return s === '' || s === '-' || s === '—' || s.toLowerCase() === 'nan'
}

export function chaveNumero(v) {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  let s = String(v).replace(/R\$|\s|d$/gi, '')
  if (s.includes(',')) s = s.replace(/\./g, '').replace(',', '.')
  const n = Number(s)
  return Number.isFinite(n) ? n : null
}

export function chaveData(v) {
  const s = String(v).trim()
  let m = s.match(/^(\d{1,2})[/.](\d{1,2})[/.](\d{4})/)
  if (m) return Date.UTC(+m[3], +m[2] - 1, +m[1])
  m = s.match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (m) return Date.UTC(+m[1], +m[2] - 1, +m[3])
  return null
}

export function chaveMes(v) {
  const m = String(v).trim().toUpperCase().match(/^([A-ZÇ]+)\s*\/\s*(\d{4})$/)
  if (!m || !MESES[m[1]]) return null
  return +m[2] * 12 + MESES[m[1]]
}

export function chaveOrdenacao(v, tipo) {
  if (vazio(v)) return null
  if (tipo === 'num') return chaveNumero(v)
  if (tipo === 'data') return chaveData(v)
  if (tipo === 'mes') return chaveMes(v)
  return String(v).trim()
}

const colador = new Intl.Collator('pt-BR', { sensitivity: 'base', numeric: true })

/**
 * Devolve uma NOVA lista ordenada (não mexe em `rows`).
 * col nulo = ordem original (a do servidor).
 */
export function ordenarLinhas(rows, col, dir = 'asc', tipo = 'texto') {
  if (!col || !Array.isArray(rows) || rows.length < 2) return rows
  const sinal = dir === 'desc' ? -1 : 1
  const texto = !tipo || tipo === 'texto'
  // Calcula a chave UMA vez por linha (4.000+ linhas na Inadimplência).
  const dec = rows.map((r, i) => ({ r, i, k: chaveOrdenacao(r?.[col], tipo || 'texto') }))
  dec.sort((a, b) => {
    if (a.k === null || b.k === null) {
      if (a.k === b.k) return a.i - b.i
      return a.k === null ? 1 : -1
    }
    const c = texto ? colador.compare(a.k, b.k) : a.k - b.k
    return c !== 0 ? c * sinal : a.i - b.i
  })
  return dec.map(d => d.r)
}

/** 1º clique: data = mais novo primeiro (regra do Luiz, 30/10/2026); demais, crescente. 2º inverte. */
export function proximaOrdem(atual, col, tipo) {
  if (atual?.col === col) return { col, dir: atual.dir === 'asc' ? 'desc' : 'asc' }
  return { col, dir: tipo === 'data' ? 'desc' : 'asc' }
}
