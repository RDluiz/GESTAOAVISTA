// Filtro por ESFERA do órgão que publicou no PNCP — 30/10/2026, pedido do
// Luiz: ver só o que foi publicado por município, por estado, pela União,
// ou combinações (União + Estado, Estado + Município...).
//
// A esfera vem do cadastro de órgãos do PNCP (services/esfera_orgao.py). Órgão
// sem esfera conhecida (ainda não consultado, ou o PNCP não informa) entra em
// "Não identificado" — a caixa só aparece quando existe linha assim, e nada
// some calado. O filtro roda no SERVIDOR (o teto de linhas da listagem não
// esconde nada) e o número ao lado de cada caixa usa os mesmos filtros da
// tabela, menos o de esfera.
//
// Uso: const [esferas, setEsferas] = useState(TODAS_ESFERAS)
//      params.esferas = paramEsferas(esferas)  // undefined quando todas
//      <EsferaFiltro valor={esferas} onChange={setEsferas} contagem={lista.contagem_esfera} />
// A busca deve ser EFEITO de `esferas` (nunca setState seguido de carregar()).

export const TODAS_ESFERAS = ['M', 'E', 'F', 'X']

const OPCOES = [
  ['M', 'Município'],
  ['E', 'Estado'],
  ['F', 'União'],
  ['X', 'Não identificado'],
]

/** Valor do parâmetro `esferas` da API — undefined = sem filtro (todas). */
export function paramEsferas(sel) {
  if (!sel || !sel.length || sel.length >= TODAS_ESFERAS.length) return undefined
  return sel.join(',')
}

export default function EsferaFiltro({ valor = TODAS_ESFERAS, onChange, contagem = null }) {
  const marcadas = new Set(valor)
  const temX = (contagem?.X ?? 0) > 0 || !marcadas.has('X')
  const opcoes = OPCOES.filter(([k]) => k !== 'X' || temX)

  function alternar(k) {
    const nova = new Set(marcadas)
    if (nova.has(k)) {
      // Nunca deixa tudo desmarcado (tabela vazia sem motivo aparente).
      if ([...nova].filter(x => opcoes.some(([o]) => o === x)).length <= 1) return
      nova.delete(k)
    } else {
      nova.add(k)
    }
    // Sem a caixa "Não identificado" visível, ela acompanha as outras.
    if (!temX) nova.add('X')
    onChange(TODAS_ESFERAS.filter(e => nova.has(e)))
  }

  return (
    <div className="flex items-center gap-3 flex-wrap text-xs">
      <span className="text-gray-500">Publicado por:</span>
      {opcoes.map(([k, rot]) => (
        <label key={k} className="inline-flex items-center gap-1.5 cursor-pointer select-none text-gray-700">
          <input type="checkbox" checked={marcadas.has(k)} onChange={() => alternar(k)}
            className="rounded border-gray-300" />
          {rot}
          {contagem && contagem[k] !== undefined && (
            <span className="text-gray-400">{Number(contagem[k]).toLocaleString('pt-BR')}</span>
          )}
        </label>
      ))}
    </div>
  )
}
