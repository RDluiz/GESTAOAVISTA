/**
 * Regras por órgão — como uma regra do painel acha o órgão de um edital.
 * ESM puro (sem React): o pytest roda esta função via Node
 * (tests/test_regras_tela.py + scripts/regras_cli.mjs).
 *
 * CRIADO em 11/11/2026 (pedido do Luiz: avisar na tela quando o órgão do
 * edital tem regra de captação). O apelido da regra ("SES AL", "IRH") não é o
 * nome que o PNCP publica, então a regra casa por:
 *   1. CNPJ — exato (14 dígitos), em qualquer UF;
 *   2. TERMOS — todas as palavras de um grupo aparecem no nome do órgão
 *      (órgão + unidade), e a UF é a da regra. Grupos alternativos com ";".
 * Regra sem CNPJ e sem termo não casa com nada (o painel avisa).
 */

/** Gravidade: quando duas regras casam, aparece a mais grave. */
export const TIPOS_REGRA = {
  NAO_COTAR:     { rotulo: 'NÃO COTAR',     peso: 5, cor: 'bg-red-100 text-red-700 border-red-200' },
  INADIMPLENTE:  { rotulo: 'INADIMPLENTE',  peso: 4, cor: 'bg-red-50 text-red-700 border-red-200' },
  SO_EXCLUSIVOS: { rotulo: 'SÓ EXCLUSIVOS', peso: 3, cor: 'bg-amber-100 text-amber-800 border-amber-200' },
  ATENCAO:       { rotulo: 'ATENÇÃO',       peso: 2, cor: 'bg-yellow-50 text-yellow-800 border-yellow-200' },
  INFO:          { rotulo: 'ORIENTAÇÃO',    peso: 1, cor: 'bg-sky-50 text-sky-700 border-sky-200' },
}

export function normNome(s) {
  return String(s ?? '').normalize('NFKD').replace(/[̀-ͯ]/g, '')
    .toUpperCase().replace(/[^A-Z0-9]+/g, ' ').trim()
}

const soDigitos = s => String(s ?? '').replace(/\D/g, '')

function casaPorTermos(regra, nome, uf) {
  const ufRegra = String(regra.uf ?? '').trim().toUpperCase()
  // Termo solto sem UF casaria o país inteiro ("SECRETARIA ESTADO SAUDE").
  if (!ufRegra || ufRegra !== String(uf ?? '').trim().toUpperCase()) return false
  const alvo = ' ' + nome + ' '
  return String(regra.termos ?? '').split(';').some(grupo => {
    const palavras = normNome(grupo).split(' ').filter(Boolean)
    return palavras.length > 0 && palavras.every(p => alvo.includes(' ' + p))
  })
}

/** Todas as regras ativas que casam com o órgão, da mais grave para a menos. */
export function regrasDoOrgao(regras, { cnpj, orgao, unidade, uf } = {}) {
  if (!Array.isArray(regras) || !regras.length) return []
  const c = soDigitos(cnpj)
  const nome = normNome([orgao, unidade].filter(Boolean).join(' '))
  return regras.filter(r => {
    if (r.ativo === 0) return false
    const lista = soDigitos(r.cnpjs).match(/\d{14}/g) || []
    if (c.length === 14 && lista.includes(c)) return true
    return nome ? casaPorTermos(r, nome, uf) : false
  }).sort((a, b) => (TIPOS_REGRA[b.tipo]?.peso || 0) - (TIPOS_REGRA[a.tipo]?.peso || 0))
}

/** Texto da coluna REGRA: "INADIMPLENTE — Órgão inadimplente" ('' se não há). */
export function textoRegra(regras, orgao) {
  const achadas = regrasDoOrgao(regras, orgao)
  if (!achadas.length) return ''
  return achadas.map(r => {
    const rot = TIPOS_REGRA[r.tipo]?.rotulo || r.tipo
    return r.texto ? rot + ' — ' + r.texto : rot
  }).join(' | ')
}

/** Uma regra consegue avisar em alguma tela? (CNPJ, ou termo + UF) */
export function regraAvisa(r) {
  const temCnpj = (soDigitos(r.cnpjs).match(/\d{14}/g) || []).length > 0
  const temTermo = normNome(r.termos).length > 0 && String(r.uf ?? '').trim() !== ''
  return temCnpj || temTermo
}
