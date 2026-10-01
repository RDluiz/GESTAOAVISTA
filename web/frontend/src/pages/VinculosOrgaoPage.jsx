import { useCallback, useEffect, useState } from 'react'
import api from '../api/client'
import { AlertTriangle, Check, ExternalLink, Info, Link2, RefreshCw, Search, X } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'

/**
 * Vínculos de órgão — quem compra de nós não é quem publica no PNCP.
 *
 * A SESA-CE fatura como 07.954.571/0001-04 e publica como unidade 240001 do
 * órgão ESTADO DO CEARÁ (07.954.480/0001-79). O pós-filtro da busca comparava
 * esses dois CNPJs e descartava tudo: 66% dos órgãos ficaram com zero achado.
 * Aqui a decisão é humana — a máquina só junta as evidências.
 */

const fmtCnpj = (d = '') =>
  String(d).length === 14
    ? `${d.slice(0,2)}.${d.slice(2,5)}.${d.slice(5,8)}/${d.slice(8,12)}-${d.slice(12)}`
    : d

function Sinal({ texto }) {
  const forte = texto.startsWith('nome=') || texto === 'raiz'
  const alerta = texto === 'raiz_generica' || texto.startsWith('nome_generico')
    || texto === 'irmao_por_raiz'
  const cor = forte ? 'bg-emerald-100 text-emerald-800'
    : alerta ? 'bg-amber-100 text-amber-800'
    : 'bg-slate-100 text-slate-600'
  const titulo = texto === 'irmao_por_raiz'
    ? 'Proposto porque outro CNPJ da mesma raiz, na mesma UF, já foi vinculado a esta unidade. Confirme se é de fato a mesma unidade — filiais de um mesmo órgão às vezes compram separado.'
    : texto === 'identidade=uasg'
    ? 'O publicador aparece em várias UFs, então o vínculo é feito pela unidade (UASG), não pelo CNPJ.'
    : texto === 'raiz_generica'
    ? 'A raiz do CNPJ é compartilhada por dezenas de órgãos em várias UFs (EBSERH, Marinha, Aeronáutica, Defesa, Grupo Conceição) — sozinha ela não prova nada.'
    : texto.startsWith('nome_generico')
    ? 'O nome só casou em palavras que todo órgão de saúde tem (SECRETARIA, SAÚDE, FUNDO, MUNICIPAL). Não distingue um município do outro.'
    : texto.startsWith('nome=')
    ? 'O nome casou em palavras que de fato identificam o órgão.'
    : texto === 'uasg_canonica'
    ? 'A unidade tem UASG de 6 dígitos — chave estável. Aprovado o vínculo, ela o mantém mesmo que o CNPJ e o nome mudem.'
    : texto === 'raiz' ? 'Mesma raiz de CNPJ (matriz/filial do mesmo órgão).'
    : texto === 'uf' ? 'Mesma UF do seu contrato.' : ''
  return (
    <span title={titulo} className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${cor}`}>
      {texto}
    </span>
  )
}

export default function VinculosOrgaoPage() {
  const { user } = useAuth()
  const podeDecidir = user?.role === 'admin' || user?.role === 'supervisor'

  const [sugestoes, setSugestoes] = useState([])
  const [expansoes, setExpansoes] = useState([])
  const [loading, setLoading]     = useState(false)
  const [erro, setErro]           = useState('')
  const [aviso, setAviso]         = useState('')
  const [decidindo, setDecidindo] = useState(null)
  const [buscando, setBuscando]   = useState(false)

  const carregar = useCallback(() => {
    setLoading(true); setErro('')
    Promise.all([
      api.get('/pncp/vinculos/sugestoes'),
      api.get('/pncp/vinculos/expansoes'),
    ])
      .then(([s, e]) => {
        setSugestoes(s.data.sugestoes ?? [])
        setExpansoes(e.data.expansoes ?? [])
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => { carregar() }, [carregar])

  async function decidir(id, aprovado) {
    setDecidindo(id); setErro(''); setAviso('')
    try {
      const r = await api.post(`/pncp/vinculos/${id}/decidir`, { aprovado })
      setSugestoes(s => s.filter(x => x.id !== id))
      const prop = r.data?.propagados ?? []
      setAviso(!aprovado
        ? 'Vínculo rejeitado — e a rejeição fica gravada, então ele não volta a ser sugerido.'
        : prop.length
          ? `Vínculo aprovado e estendido a ${prop.length} CNPJ(s) do mesmo comprador: `
            + prop.map(p => `${p.orgao} (${p.motivo})`).join('; ')
            + '. Todos valem na próxima varredura.'
          : 'Vínculo aprovado. Ele passa a valer na próxima varredura desse órgão.')
      if (prop.length) carregar()
    } catch (e) {
      setErro(e.response?.data?.detail || String(e))
    } finally { setDecidindo(null) }
  }

  async function descobrir() {
    setBuscando(true); setErro(''); setAviso('')
    try {
      const r = await api.post('/pncp/vinculos/descobrir?limite_orgaos=20&moleculas=3')
      setAviso(r.data.mensagem + ' Recarregue em alguns minutos.')
    } catch (e) {
      setErro(e.response?.data?.detail || String(e))
    } finally { setBuscando(false) }
  }

  return (
    <div className="p-4 max-w-6xl mx-auto">
      <div className="flex items-center justify-between mb-3">
        <h1 className="text-xl font-semibold flex items-center gap-2">
          <Link2 size={20} /> Vínculos de órgão
        </h1>
        <div className="flex gap-2">
          <button onClick={carregar} disabled={loading}
                  className="inline-flex items-center gap-1.5 text-sm px-3 py-1.5 border rounded">
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Atualizar
          </button>
          {podeDecidir && (
            <button onClick={descobrir} disabled={buscando}
                    className="inline-flex items-center gap-1.5 text-sm px-3 py-1.5 rounded bg-blue-600 text-white disabled:opacity-60">
              <Search size={14} /> Procurar vínculos nos órgãos sem achado
            </button>
          )}
        </div>
      </div>

      <div className="text-xs bg-slate-50 border rounded p-3 mb-4 flex gap-2">
        <Info size={15} className="shrink-0 mt-0.5" />
        <p>
          Quem compra de nós nem sempre é quem publica no PNCP. A Secretaria da Saúde
          do Ceará, por exemplo, não publica nada no PNCP: quem publica é o
          <strong> ESTADO DO CEARÁ</strong>, e ela aparece lá dentro como
          <strong> unidade 240001</strong>. São papéis diferentes — quem <em>assina</em>
          conosco (às vezes o Fundo Estadual), quem <em>consome</em> e quem <em>publica</em>
          podem ser três CNPJs — e a busca, que exigia CNPJ idêntico, não achava nada. Aqui você confirma quem é quem. <strong>Nada entra na busca sem a
          sua aprovação</strong>, e depois de aprovada a UASG de 6 dígitos segura o vínculo
          mesmo que o órgão mude de nome ou de CNPJ.
          {' '}Vínculo <strong>nunca cruza UF</strong>, e quando o publicador é largo —
          no país inteiro (EBSERH, Exército, Marinha) ou no estado inteiro (o ESTADO DO
          CEARÁ publica para 252 unidades, incluindo Polícia Militar e Bombeiros) — ele é
          feito <strong>por unidade</strong>, nunca pelo CNPJ.
        </p>
      </div>

      {erro && <div className="mb-3 text-sm text-red-700 bg-red-50 border border-red-200 rounded p-2">{erro}</div>}
      {aviso && <div className="mb-3 text-sm text-emerald-800 bg-emerald-50 border border-emerald-200 rounded p-2">{aviso}</div>}

      <h2 className="text-sm font-semibold uppercase tracking-wide opacity-70 mb-2">
        Para decidir ({sugestoes.length})
      </h2>
      {!loading && sugestoes.length === 0 && (
        <p className="text-sm opacity-70 mb-6">Nenhuma sugestão pendente.</p>
      )}
      <div className="space-y-2 mb-8">
        {sugestoes.map(s => {
          const e = s.evidencia || {}
          return (
            <div key={s.id} className="border rounded p-3 bg-white">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm">
                    <span className="opacity-70">Assina conosco</span>{' '}
                    <strong>{s.orgao_alvo || fmtCnpj(s.cnpj_alvo)}</strong>{' '}
                    <span className="opacity-70">({fmtCnpj(s.cnpj_alvo)})</span>
                  </p>
                  <p className="text-sm mt-0.5">
                    <span className="opacity-70">compra publicada por</span>{' '}
                    <strong>{e.orgao_nome || s.valor}</strong>{' '}
                    <span className="opacity-70">
                      ({s.tipo === 'uasg' ? `unidade ${s.valor}` : fmtCnpj(s.valor)}
                      {e.municipio ? ` · ${e.municipio}` : ''}{s.uf ? ` · ${s.uf}` : ''})
                    </span>
                  </p>
                  {/* Quando o publicador é nacional o vínculo é por UNIDADE, nunca
                      pelo CNPJ: a EBSERH usa um CNPJ só em 25 UFs e cada hospital
                      compra por si. Dizer isso na tela evita que o vínculo pareça
                      mais largo do que é. */}
                  {s.tipo === 'uasg' && (
                    <p className="text-xs mt-1 bg-blue-50 text-blue-900 rounded px-2 py-1 inline-block">
                      Vínculo por <strong>unidade {s.valor}</strong>, não pelo CNPJ
                      {e.motivo_uasg ? ` — ${e.motivo_uasg}, e cada unidade compra separado` : ''}.
                      {e.cnpj_publicador ? ` (CNPJ ${fmtCnpj(e.cnpj_publicador)})` : ''}
                    </p>
                  )}
                  <p className="text-xs mt-1.5 opacity-80">
                    {e.achados} registro(s) no PNCP, em {e.moleculas_com_achado} das moléculas testadas
                    {s.tipo !== 'uasg' && e.uasgs_canonicas?.length
                      ? ` · UASG ${e.uasgs_canonicas.join(', ')}` : ''}
                  </p>
                  <div className="flex flex-wrap gap-1 mt-1.5">
                    {String(s.sinais || '').split('+').filter(Boolean).map((t, i) => <Sinal key={i} texto={t} />)}
                  </div>
                  {/* Prova auditável. O link vai para a busca do portal com o
                      número de controle — montar a rota /app/editais/... à mão
                      erra a forma para ata e contrato e devolve 404. */}
                  {e.numero_controle && (
                    <a className="inline-flex items-center gap-1 text-xs underline mt-1.5"
                       href={`https://pncp.gov.br/app/busca?q=${encodeURIComponent(e.numero_controle)}`}
                       target="_blank" rel="noreferrer">
                      <ExternalLink size={12} /> conferir no PNCP: {e.numero_controle}
                    </a>
                  )}
                </div>
                {podeDecidir && (
                  <div className="flex gap-2 shrink-0">
                    <button onClick={() => decidir(s.id, true)} disabled={decidindo === s.id}
                            className="inline-flex items-center gap-1 text-xs px-2.5 py-1.5 rounded bg-emerald-600 text-white disabled:opacity-60">
                      <Check size={13} /> É o mesmo
                    </button>
                    <button onClick={() => decidir(s.id, false)} disabled={decidindo === s.id}
                            className="inline-flex items-center gap-1 text-xs px-2.5 py-1.5 rounded border">
                      <X size={13} /> Não é
                    </button>
                  </div>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {expansoes.length > 0 && (
        <>
          <h2 className="text-sm font-semibold uppercase tracking-wide opacity-70 mb-2 flex items-center gap-1.5">
            <AlertTriangle size={14} /> Entraram sozinhos ({expansoes.length})
          </h2>
          <p className="text-xs opacity-70 mb-2">
            Duas situações, ambas combinadas com você: um vínculo aprovado continuou
            valendo quando o órgão apareceu com <strong>outro CNPJ mas a mesma UASG</strong>;
            ou ele foi <strong>estendido aos outros CNPJs do mesmo comprador</strong> — as
            filiais da mesma secretaria na mesma UF, e o que você unificou à mão em
            "Unif. Clientes". Entrar sozinho é a regra; entrar em silêncio, não.
          </p>
          <div className="space-y-1">
            {expansoes.map(x => (
              <div key={x.id} className="border rounded px-3 py-2 bg-amber-50/50 text-sm">
                {fmtCnpj(x.cnpj_alvo)}{' '}
                <span className="opacity-70">
                  {x.origem === 'propagado' ? 'herdou' : 'absorveu'}
                </span>{' '}
                <strong>{x.tipo === 'uasg' ? `unidade ${x.valor}` : fmtCnpj(x.valor)}</strong>{' '}
                <span className="opacity-70 text-xs">· {x.sinais} · {x.criado_em}</span>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
