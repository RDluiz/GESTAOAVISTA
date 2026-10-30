// Texto de erro vindo do backend — SEMPRE uma string.
//
// POR QUE EXISTE (30/10/2026, bug B1 da varredura): no erro 422 (validação)
// o FastAPI devolve `detail` como LISTA de objetos {type, loc, msg, input}.
// ~40 pontos do front faziam `setErro(e.response.data.detail)` e o React
// derrubava a tela inteira ("Minified React error #31 ... object with keys
// {type, loc, msg, input}") — 4 vezes entre 28 e 30/10. O interceptor do
// api/client.js passa todo `detail` por aqui, então as telas recebem texto.

const ROTULOS = { query: 'filtro', body: 'campo', path: 'endereço' }

function umItem(item) {
  if (item == null) return ''
  if (typeof item === 'string') return item
  if (typeof item !== 'object') return String(item)
  const msg = item.msg || item.message || item.mensagem || ''
  const loc = Array.isArray(item.loc) ? item.loc : []
  const campo = loc.length > 1 ? loc[loc.length - 1] : ''
  const onde = loc.length ? (ROTULOS[loc[0]] || '') : ''
  if (msg && campo) return `${onde ? onde + ' ' : ''}"${campo}": ${msg}`
  if (msg) return msg
  try { return JSON.stringify(item) } catch { return String(item) }
}

/** Converte qualquer `detail` (string, lista do 422, objeto) em texto. */
export function textoDoDetail(detail) {
  if (detail == null) return ''
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const partes = detail.map(umItem).filter(Boolean)
    return partes.length ? `Dados inválidos — ${partes.join('; ')}` : 'Dados inválidos.'
  }
  return umItem(detail)
}

/** Mensagem pronta para mostrar a partir de um erro do axios. */
export function mensagemErro(err, padrao = 'Erro inesperado.') {
  const t = textoDoDetail(err?.response?.data?.detail)
  return t || err?.message || padrao
}
