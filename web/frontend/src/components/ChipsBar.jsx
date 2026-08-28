import { fmtK } from '../utils/consultores'

/**
 * Barra de chips de Consultores e UFs — reutilizável em qualquer página.
 *
 * Props:
 *   consultores  [{nome, total}]
 *   ufs          [{uf, total}]
 *   chipConsultor  string — nome do consultor ativo ('' = nenhum)
 *   chipUF         string — UF ativa ('' = nenhuma)
 *   onClickConsultor (nome) => void
 *   onClickUF        (uf)   => void
 *   loading        bool — mostra skeleton se true
 */
export default function ChipsBar({
  consultores = [],
  ufs = [],
  chipConsultor = '',
  chipUF = '',
  onClickConsultor,
  onClickUF,
  loading = false,
}) {
  if (loading) {
    return (
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4 space-y-2">
        <div className="flex gap-2 animate-pulse">
          {[80, 96, 88, 104, 72, 88, 80].map((w, i) => (
            <div key={i} className="h-7 rounded-lg bg-gray-200" style={{ width: w }} />
          ))}
        </div>
        <div className="flex flex-wrap gap-2 animate-pulse">
          {[48, 56, 52, 48, 60, 48, 52, 56, 48, 52].map((w, i) => (
            <div key={i} className="h-7 rounded-lg bg-gray-100" style={{ width: w }} />
          ))}
        </div>
      </div>
    )
  }

  if (!consultores.length && !ufs.length) return null

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 px-4 py-3 space-y-2">
      {/* Linha consultores */}
      {consultores.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[10px] font-semibold text-gray-400 uppercase tracking-wider w-24 flex-shrink-0">
            Consultores:
          </span>
          {consultores.map(({ nome, total }) => (
            <button
              key={nome}
              onClick={() => onClickConsultor?.(nome)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                chipConsultor === nome
                  ? 'bg-brand-700 text-white ring-2 ring-brand-400'
                  : 'bg-teal-600 text-white hover:bg-teal-700'
              }`}
            >
              <span>{nome}</span>
              <span className={chipConsultor === nome ? 'text-brand-200' : 'text-teal-200'}>
                {fmtK(total)}
              </span>
            </button>
          ))}
        </div>
      )}

      {/* Linha UFs */}
      {ufs.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[10px] font-semibold text-gray-400 uppercase tracking-wider w-24 flex-shrink-0">
            UFs:
          </span>
          {ufs.map(({ uf, total }) => (
            <button
              key={uf}
              onClick={() => onClickUF?.(uf)}
              className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold transition ${
                chipUF === uf
                  ? 'bg-brand-600 text-white ring-2 ring-brand-300'
                  : 'bg-white border border-gray-200 text-gray-700 hover:border-brand-400 hover:text-brand-600'
              }`}
            >
              <span className={chipUF === uf ? 'text-white' : 'text-emerald-600'}>{uf}</span>
              <span className={chipUF === uf ? 'text-brand-200' : 'text-gray-400'}>{fmtK(total)}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
