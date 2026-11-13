/**
 * Ficha "Dados para o laboratório" — o cartão que o Luiz printa e manda.
 *
 * Componente ÚNICO, usado pela Prospecção por molécula (ProspeccaoTab) e pela
 * busca por órgão (BuscaPorOrgao). Antes vivia dentro da ProspeccaoTab; duas
 * cópias divergiriam no primeiro ajuste, e só uma estaria coberta pelo
 * teste-guarda (tests/test_ficha_lab.py).
 *
 * Só os FATOS do edital: o Luiz escreve a abordagem. O CARTÃO existe para ele
 * printar e mandar; o TEXTO, para colar. Os dois leem a MESMA lista de campos
 * (`camposFichaLab`). Nada aqui cita a origem: ver utils/fichaLab.js.
 *
 * `row` é a linha CRUA no formato da prospecção (principio_ativo,
 * descricao_item, objeto, orgao, municipio, uf, modalidade, data_publicacao,
 * encerramento_proposta, quantidade, valor_total, preco_unitario,
 * numero_controle, link). Quem chama adapta o seu formato antes.
 */
import { useState } from 'react'
import { ClipboardList, Copy, Check, X, Image as ImageIcon, FileText } from 'lucide-react'
import { montarFichaLab, camposFichaLab, temValor, temQuantidade } from '../utils/fichaLab'

const OPTS_INICIAIS = { nomearOrgao: true, incluirQuantidade: true, incluirValor: false }

const CORES = {
  hoje:      { faixa: 'bg-red-500',   selo: 'bg-red-50 text-red-700 border-red-200' },
  urgente:   { faixa: 'bg-amber-500', selo: 'bg-amber-50 text-amber-700 border-amber-200' },
  normal:    { faixa: 'bg-sky-500',   selo: 'bg-sky-50 text-sky-700 border-sky-200' },
  encerrado: { faixa: 'bg-gray-400',  selo: 'bg-gray-100 text-gray-600 border-gray-200' },
}

export default function FichaLabModal({ row, onClose, onErro }) {
  const [opts, setOpts] = useState(OPTS_INICIAIS)
  const [texto, setTexto] = useState(() => montarFichaLab(row, OPTS_INICIAIS))
  const [aba, setAba] = useState('cartao')
  const [copiada, setCopiada] = useState(false)

  function mudarOpt(chave, valor) {
    setCopiada(false)
    const novas = { ...opts, [chave]: valor }
    setOpts(novas)
    setTexto(montarFichaLab(row, novas))
  }

  async function copiar() {
    try {
      await navigator.clipboard.writeText(texto || '')
      setCopiada(true)
      setTimeout(() => setCopiada(false), 2500)
    } catch {
      onErro?.('Não consegui copiar — selecione o texto e use Ctrl+C.')
    }
  }

  const campos = camposFichaLab(row, opts)
  const titulo = campos.find(c => c.rotulo === 'PRINCÍPIO ATIVO')
  const apres  = campos.find(c => c.rotulo === 'APRESENTAÇÃO')
  const prazo  = campos.find(c => c.urgencia)
  const grade  = campos.filter(c => c !== titulo && c !== apres && c !== prazo)
  const cor = CORES[prazo?.urgencia] || CORES.normal
  const chaves = [
    ['nomearOrgao', 'Nomear o órgão comprador', true, ''],
    ['incluirQuantidade', 'Incluir quantidade', temQuantidade(row),
     'Este edital não informou quantidade.'],
    ['incluirValor', 'Incluir valor estimado', temValor(row),
     'Este edital não informou valor.'],
  ]

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
         onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-2xl max-h-[92vh] overflow-y-auto"
           onClick={e => e.stopPropagation()}>

        <div className="flex items-start justify-between gap-4 px-5 pt-5 pb-3">
          <div>
            <h3 className="font-semibold text-gray-800 flex items-center gap-2">
              <ClipboardList size={16} className="text-brand-600" />
              Dados para o laboratório
            </h3>
            <p className="text-xs text-gray-500 mt-1">
              Ajuste as chaves primeiro — mexer numa chave remonta a ficha.
            </p>
          </div>
          <button onClick={onClose}
            className="p-1 rounded text-gray-400 hover:text-gray-700 hover:bg-gray-100">
            <X size={18} />
          </button>
        </div>

        <div className="px-5 flex flex-wrap gap-x-5 gap-y-2 text-sm text-gray-700 pb-4 border-b">
          {chaves.map(([chave, rot, habilitada, dica]) => (
            <label key={chave}
              title={habilitada ? '' : dica}
              className={`flex items-center gap-2 ${habilitada ? 'cursor-pointer' : 'text-gray-300 cursor-not-allowed'}`}>
              <input type="checkbox" className="rounded accent-brand-600 disabled:opacity-40"
                disabled={!habilitada}
                checked={habilitada && !!opts[chave]}
                onChange={e => mudarOpt(chave, e.target.checked)} />
              {rot}
            </label>
          ))}
        </div>

        <div className="px-5 pt-4 flex gap-1">
          {[['cartao', 'Cartão', ImageIcon], ['texto', 'Texto', FileText]].map(([id, rot, Ic]) => (
            <button key={id} onClick={() => setAba(id)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                aba === id ? 'bg-gray-800 text-white' : 'text-gray-500 hover:bg-gray-100'}`}>
              <Ic size={13} />{rot}
            </button>
          ))}
        </div>

        <div className="p-5">
          {aba === 'cartao' ? (
            /* É ESTE bloco que o Luiz printa — por isso respira, tem
               hierarquia e o prazo salta à vista. */
            <div className="rounded-xl border border-gray-200 shadow-sm overflow-hidden bg-white">
              <div className={`h-1.5 ${cor.faixa}`} />
              <div className="p-6 space-y-5">
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <p className="text-[10px] font-semibold tracking-widest text-gray-400 uppercase">
                      Oportunidade pública em aberto
                    </p>
                    <h4 className="text-2xl font-bold text-gray-900 leading-tight mt-1 break-words">
                      {titulo?.valor || '—'}
                    </h4>
                  </div>
                  {prazo && (
                    <span className={`shrink-0 px-3 py-1.5 rounded-lg border text-xs font-semibold text-center ${cor.selo}`}>
                      {prazo.rotulo === 'PRAZO ENCERRADO EM' ? 'ENCERRADO' : 'PRAZO'}
                      <span className="block text-sm font-bold mt-0.5">{prazo.valor}</span>
                    </span>
                  )}
                </div>

                {apres && (
                  <p className="text-sm text-gray-600 leading-relaxed border-l-2 border-gray-200 pl-3">
                    {apres.valor}
                  </p>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-4 pt-1">
                  {grade.map(c => (
                    <div key={c.rotulo}>
                      <p className="text-[10px] font-semibold tracking-wider text-gray-400 uppercase">
                        {c.rotulo}
                      </p>
                      <p className="text-sm text-gray-800 font-medium mt-0.5 break-words">{c.valor}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <textarea
              value={texto}
              onChange={e => { setCopiada(false); setTexto(e.target.value) }}
              rows={10}
              spellCheck={false}
              className="w-full border border-gray-300 rounded-lg p-3 text-sm font-mono leading-relaxed focus:ring-2 focus:ring-brand-500 outline-none"
            />
          )}

          <p className="text-[11px] text-gray-400 leading-relaxed mt-4">
            {aba === 'cartao'
              ? 'Dê um print neste cartão para mandar ao laboratório. '
              : 'Edite à vontade antes de copiar. '}
            A ficha não cita a origem da informação. Os dados são públicos —
            se o laboratório perguntar, não invente uma fonte. O valor
            estimado vem desligado de propósito: ele entrega o teto antes
            da conversa.
          </p>
        </div>

        <div className="flex items-center justify-end gap-2 p-5 border-t bg-gray-50 rounded-b-xl">
          <button onClick={onClose}
            className="px-4 py-2 text-sm text-gray-600 rounded-lg hover:bg-gray-100">
            Fechar
          </button>
          <button onClick={copiar}
            className="flex items-center gap-2 px-4 py-2 bg-brand-600 hover:bg-brand-700 text-white text-sm font-medium rounded-lg transition">
            {copiada ? <><Check size={15} /> Copiado</> : <><Copy size={15} /> Copiar texto</>}
          </button>
        </div>
      </div>
    </div>
  )
}
