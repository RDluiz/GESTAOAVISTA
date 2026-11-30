import { useEffect, useState } from 'react'
import { getEstoqueRS } from '../api/mercado'

// 18/11/2026 — situação do estoque do componente especializado da SES-RS nos
// municípios (dados.rs.gov.br). "Indisponível" = desabastecimento: sinal de
// compra urgente. Só aparece para quem vê o RS e quando há dado da molécula.
const COR = {
  'Indisponível': 'bg-red-50 text-red-700 border-red-200',
  'Novo Tratamento': 'bg-amber-50 text-amber-700 border-amber-200',
  'Atendido': 'bg-gray-50 text-gray-600 border-gray-200',
  'Disponível': 'bg-green-50 text-green-700 border-green-200',
}
const dataBR = s => (s && s.length >= 10 ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : '')

export default function EstoqueRS({ principioAtivo }) {
  const [dados, setDados] = useState(null)
  const [aberta, setAberta] = useState('')

  useEffect(() => {
    let vivo = true
    setDados(null)
    if (!principioAtivo) return undefined
    getEstoqueRS(principioAtivo).then(d => { if (vivo) setDados(d) }).catch(() => { if (vivo) setDados(null) })
    return () => { vivo = false }
  }, [principioAtivo])

  if (!dados || dados.oculto || !(dados.situacoes || []).length) return null
  const sel = dados.situacoes.find(s => s.situacao === aberta)
  return (
    <div className="rounded-lg border border-gray-200 px-4 py-3 bg-white">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-600 mb-2">
        Estoque SES-RS nos municípios
        <span className="font-normal normal-case tracking-normal text-gray-400"> — {dados.fonte}{dados.atualizado_em ? `, atualizado em ${dataBR(dados.atualizado_em)}` : ''}</span>
      </p>
      <div className="flex flex-wrap gap-2">
        {dados.situacoes.map(s => (
          <button key={s.situacao} type="button" onClick={() => setAberta(a => (a === s.situacao ? '' : s.situacao))}
            className={`border rounded-full px-3 py-1 text-xs ${COR[s.situacao] || COR['Atendido']} ${aberta === s.situacao ? 'ring-2 ring-offset-1 ring-gray-300' : ''}`}>
            {s.situacao} em {s.municipios} município{s.municipios === 1 ? '' : 's'}
          </button>
        ))}
      </div>
      {sel && (
        <div className="mt-2 max-h-64 overflow-y-auto">
          <table className="w-full text-[11px]">
            <tbody>
              {sel.linhas.map((l, i) => (
                <tr key={i} className="border-b border-gray-100 last:border-0">
                  <td className="py-1 pr-3 whitespace-nowrap font-medium">{l.municipio}</td>
                  <td className="py-1 pr-3 text-gray-600">{l.medicamento}</td>
                  <td className="py-1 pr-3 text-gray-400 whitespace-nowrap">{l.responsabilidade}</td>
                  <td className="py-1 text-gray-400 whitespace-nowrap">{l.desde ? `desde ${dataBR(l.desde)}` : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
