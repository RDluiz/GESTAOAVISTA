import api from '../api/client'

// Mapa consultor → UFs e consultor → clientes específicos. Carregado da API.
// Mantidos como objetos mutáveis para compatibilidade com imports existentes.
export let MAPA_CONSULTORES = {}   // { NOME: [UFs] }
export let MAPA_CLIENTES = {}      // { NOME: [clientes específicos] }

/** Normaliza texto: sem acento, minúsculo, sem espaços extras. */
export function normTxt(s) {
  return String(s ?? '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim()
}

/** Busca o mapa de consultores da API e atualiza as variáveis compartilhadas.
 *  Usa o cliente axios compartilhado (`api`) em vez de `fetch` puro para
 *  herdar a retentativa automática de falhas transitórias — ver
 *  `api/client.js`. Antes, um hiccup único aqui deixava o mapa vazio e a
 *  faixa de consultores sumia até o usuário dar F5.
 */
export async function fetchMapaConsultores() {
  try {
    const token = localStorage.getItem('oncoprod_token')
    if (!token) return {}

    // 1) Mapa de UFs (endpoint novo /mapa; fallback para /consultores)
    try {
      const res = await api.get('/config/consultores/mapa')
      MAPA_CONSULTORES = res.data || {}
    } catch {
      try {
        const res = await api.get('/config/consultores')
        const data = res.data
        if (Array.isArray(data)) {
          const mapa = {}
          data.forEach(c => { mapa[c.nome] = c.ufs || [] })
          MAPA_CONSULTORES = mapa
        } else if (data && typeof data === 'object') {
          MAPA_CONSULTORES = data
        }
      } catch { /* mantém o que já havia em MAPA_CONSULTORES */ }
    }

    // 2) Clientes específicos por consultor (sempre do endpoint completo)
    try {
      const resC = await api.get('/config/consultores')
      const full = resC.data
      if (Array.isArray(full)) {
        const mc = {}
        full.forEach(c => {
          if (c.clientes && c.clientes.length) mc[c.nome] = c.clientes
        })
        MAPA_CLIENTES = mc
      }
    } catch { /* ignora — segue só com UFs */ }

    return MAPA_CONSULTORES
  } catch {
    return {}
  }
}

export function fmtK(v) {
  const n = Number(v)
  if (isNaN(n)) return '—'
  return n >= 1e9 ? `${(n / 1e9).toFixed(1)}B`
       : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M`
       : n >= 1e3 ? `${(n / 1e3).toFixed(0)}K`
       : n.toFixed(0)
}

/** Índices { normUF: nome } e { normCliente: nome } (donos exclusivos). */
function buildOwners() {
  const ufOwner = {}
  const cliOwner = {}
  for (const [nome, ufs] of Object.entries(MAPA_CONSULTORES)) {
    for (const u of ufs || []) ufOwner[normTxt(u)] = nome
  }
  for (const [nome, clis] of Object.entries(MAPA_CLIENTES)) {
    for (const c of clis || []) cliOwner[normTxt(c)] = nome
  }
  return { ufOwner, cliOwner }
}

/** Retorna o consultor "dono" de uma linha (cliente específico tem prioridade). */
export function donoDaLinha(uf, cliente, owners = null) {
  const { ufOwner, cliOwner } = owners || buildOwners()
  const c = normTxt(cliente)
  if (c && cliOwner[c]) return cliOwner[c]     // cliente específico vence
  return ufOwner[normTxt(uf)] || null          // senão, dono da UF
}

function parseValor(raw) {
  const s = String(raw ?? '').replace(/R\$\s?/g, '').trim()
  if (!s || s === '-' || s === '—') return 0
  if (s.includes(',')) return parseFloat(s.replace(/\./g, '').replace(',', '.')) || 0
  return parseFloat(s) || 0
}

/** Calcula totais por UF e por consultor a partir de um array de rows.
 *  Ciente de clientes específicos: um cliente atribuído a um consultor é
 *  contado para ele e removido do dono da UF (ex.: ROBERTA).
 *  @param rows      array de objetos (colunas upper-cased)
 *  @param colUF     nome da coluna UF
 *  @param colValor  nome da coluna de valor (null → conta registros)
 *  @param colCliente nome da coluna de cliente/órgão (opcional, habilita a regra)
 */
export function calcularChips(rows, colUF = 'UF', colValor = null, colCliente = null) {
  const owners = buildOwners()
  const ufMap = {}
  const consMap = {}

  for (const row of rows) {
    const uf = String(row[colUF] ?? '').toUpperCase().trim()
    const val = colValor ? parseValor(row[colValor]) : 1
    if (uf && uf !== 'NAN') ufMap[uf] = (ufMap[uf] ?? 0) + val

    const cliente = colCliente ? row[colCliente] : ''
    const dono = donoDaLinha(uf, cliente, owners)
    if (dono) consMap[dono] = (consMap[dono] ?? 0) + val
  }

  const ufs = Object.entries(ufMap)
    .map(([uf, total]) => ({ uf, total }))
    .sort((a, b) => b.total - a.total)

  const consultores = Object.entries(consMap)
    .map(([nome, total]) => ({ nome, total }))
    .filter(c => c.total > 0)
    .sort((a, b) => b.total - a.total)

  return { ufs, consultores }
}

/** Filtra rows para um consultor, ciente de clientes específicos.
 *  Use ao clicar num chip de consultor.
 */
export function filtrarPorConsultor(rows, nome, colUF = 'UF', colCliente = null) {
  if (!nome) return rows
  const owners = buildOwners()
  return rows.filter(row => {
    const uf = String(row[colUF] ?? '').toUpperCase().trim()
    const cliente = colCliente ? row[colCliente] : ''
    return donoDaLinha(uf, cliente, owners) === nome
  })
}
