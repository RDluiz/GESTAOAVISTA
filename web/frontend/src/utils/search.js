/**
 * search.js — Funções de busca, normalização e matching de colunas
 *
 * Centraliza a lógica duplicada em ContratosPage, RelatorioPage, VendasPage.
 *
 * Regras:
 *  - norm() normaliza: upper case, remove acentos, remove não-alfanumérico
 *  - matchStr() verifica se cell contém termo (ambos normalizados)
 *  - encontrarColuna() faz match case-insensitive sem acentos nas chaves de objeto
 *    com suporte a pistas de exclusão para evitar falsos positivos
 */

/** Normaliza string: upper case, remove acentos, remove não-alfanumérico */
export function norm(s) {
  return String(s ?? '')
    .toUpperCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')  // remove combining diacritics (acentos)
    .replace(/[^A-Z0-9]/g, '')        // remove demais especiais
}

/** Verifica se cell (normalizada) contém termo (normalizado) */
export function matchStr(cell, termo) {
  return norm(cell).includes(norm(termo))
}

/**
 * Normaliza todas as chaves de um objeto:
 * upper case + remove acentos + trim (para bater com col names do backend)
 */
export function normalizarRow(row) {
  return Object.fromEntries(
    Object.entries(row).map(([k, v]) => [
      String(k).toUpperCase().normalize('NFD').replace(/[̀-ͯ]/g, '').trim(),
      v
    ])
  )
}

export function normalizarRows(rows) {
  return rows.map(normalizarRow)
}

/**
 * Encontra coluna no objeto fazendo match case-insensitive sem acentos.
 * Usa pistas de exclusão para evitar falsos positivos
 * (ex: CLIENTE não deve achar UFCLIENTE).
 *
 * @param {object} row - objeto com as chaves a buscar
 * @param {string[]} pistas - nomes de coluna possíveis (do mais específico ao menos)
 * @param {string[]} pistasExclusao - strings que se contidas na chave, excluem-na
 * @returns {string|null} - nome real da coluna encontrada, ou null
 */
export function encontrarColuna(row, pistas, pistasExclusao = []) {
  const keys = Object.keys(row)
  // Ordena pistas da mais específica (mais longa) para a menos específica
  const sorted = [...pistas].sort((a, b) => norm(b).length - norm(a).length)
  const exc = pistasExclusao.map(norm)

  for (const pista of sorted) {
    const np = norm(pista)
    for (const key of keys) {
      const nk = norm(key)
      // Exclusão: se contém alguma palavra de exclusão, pula
      if (exc.some(e => nk.includes(e))) continue
      // 1. Exato
      if (nk === np) return key
    }
  }
  // 2. Se não achou exato, tenta começa/termina com
  for (const pista of sorted) {
    const np = norm(pista)
    for (const key of keys) {
      const nk = norm(key)
      if (exc.some(e => nk.includes(e))) continue
      if (nk.startsWith(np) || nk.endsWith(np)) return key
    }
  }
  return null
}

/**
 * Expande nome de consultor para lista de UFs (separada por ";")
 * @param {string} uf - UF ou nome do consultor
 * @param {object} mapaConsultores - MAPA_CONSULTORES
 * @returns {string} UFs separadas por ";" ou o próprio valor
 */
export function expandirUF(uf, mapaConsultores) {
  if (!uf) return ''
  const ufUpper = uf.trim().toUpperCase()
  const ufsCons = mapaConsultores[ufUpper]
  return ufsCons ? ufsCons.join(';') : uf
}
