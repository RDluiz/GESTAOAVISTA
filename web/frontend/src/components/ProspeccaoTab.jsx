/**
 * Prospecção — quem compra esta molécula, nas UFs escolhidas.
 *
 * As outras duas varreduras escondem mercado por premissa:
 *   PNCP          parte dos nossos contratos, então só olha CNPJ onde já
 *                 vendemos, e só aceita achado posterior ao nosso contrato.
 *   Oportunidades parte da molécula, mas só o que está com proposta ABERTA.
 *
 * Aqui não há nenhuma das duas restrições. O objetivo é enxergar o mercado:
 * quem comprou, quando, de quem, e em que ponto do processo está agora.
 */
import { useRegrasOrgao } from '../hooks/useRegrasOrgao'
import { textoRegra } from '../utils/regras'
import { useEffect, useMemo, useRef, useState } from 'react'
import { usePersistedState } from '../hooks/usePersistedState'
import {
  Compass, RefreshCw, AlertTriangle, Search, Building2,
  Check, CircleDot, LayoutGrid, List, StopCircle, Trash2, FileSpreadsheet, Upload,
  ClipboardList,
} from 'lucide-react'
// A SheetJS pesa ~400 KB. Importada no topo, ela entrava no chunk da página de
// Contratos e era baixada por QUEM SÓ QUERIA VER A TABELA DE CONTRATOS. Agora só
// desce quando o usuário de fato importa ou exporta planilha.
const carregarXLSX = () => import('xlsx')
import api from '../api/client'
import { urlFichaMolecula } from '../api/moleculas'
import DataTable from './DataTable'
import EsferaFiltro, { TODAS_ESFERAS, paramEsferas } from './EsferaFiltro'
import BuscaPorOrgao from './BuscaPorOrgao'
import FichaLabModal from './FichaLabModal'
import { fmtDataPncp, diasAte } from '../utils/pncp'
import { temFicha } from '../utils/fichaLab'
import { fmtBRL } from '../utils/format'

/* Estágio da compra. A cor comunica o que dá para FAZER com aquilo:
   azul  = dá para disputar agora
   âmbar = decidido há pouco, ainda dá para entender o que houve
   verde = fornecimento em curso
   cinza = histórico, serve de referência de preço e de concorrente */
const ESTAGIOS = {
  'Proposta aberta':    { selo: '🔵', cor: 'bg-sky-100 text-sky-700 border-sky-300',            ponto: 'text-sky-500',     linha: 'bg-sky-50' },
  'Prazo encerrado':    { selo: '🟠', cor: 'bg-amber-50 text-amber-700 border-amber-200',       ponto: 'text-amber-500',   linha: '' },
  'Homologado':         { selo: '🟡', cor: 'bg-amber-100 text-amber-800 border-amber-300',      ponto: 'text-amber-600',   linha: '' },
  'Ata vigente':        { selo: '🟢', cor: 'bg-emerald-50 text-emerald-700 border-emerald-200', ponto: 'text-emerald-500', linha: '' },
  'Ata vencida':        { selo: '⚪', cor: 'bg-gray-100 text-gray-600 border-gray-200',          ponto: 'text-gray-400',    linha: '' },
  'Contrato vigente':   { selo: '🟢', cor: 'bg-emerald-100 text-emerald-800 border-emerald-300', ponto: 'text-emerald-600', linha: 'bg-emerald-50' },
  'Contrato encerrado': { selo: '⚪', cor: 'bg-gray-100 text-gray-600 border-gray-200',          ponto: 'text-gray-400',    linha: '' },
  'Empenhado':          { selo: '🟣', cor: 'bg-violet-100 text-violet-800 border-violet-300',   ponto: 'text-violet-600',  linha: 'bg-violet-50' },
}

/** Texto que vai para a célula, o CSV e o PDF — a cor sozinha não exporta. */
const rotuloEstagio = e => `${ESTAGIOS[e]?.selo || '·'} ${e || '—'}`

/* Faixa colorida na borda esquerda da linha — sinaliza qual é o achado mais
   recente (maior PUBLICADO) DE CADA TIPO na lista filtrada atual. Não mexe
   no fundo da linha (que já é usado pelo estágio, em ESTAGIOS[...].linha),
   só acrescenta uma borda, então os dois destaques convivem sem brigar. */
const CORES_RECENTE = {
  Edital:   'border-l-4 border-l-sky-400',
  Ata:      'border-l-4 border-l-cyan-400',
  Contrato: 'border-l-4 border-l-emerald-400',
  Empenho:  'border-l-4 border-l-violet-400',
}

/* De onde saem as moléculas quando o usuário não quer digitar uma a uma. */
const FONTES = [
  { id: 'digitada',     rot: 'Digitadas acima', dica: 'Usa só o que você escreveu no campo de princípio ativo.' },
  { id: 'contratos',    rot: 'Nossos contratos', dica: 'Tudo que já vendemos. Com UF marcada, só o que vendemos naquelas UFs.' },
  { id: 'prioritarios', rot: 'Lista prioritária', dica: 'O catálogo importado do LICITASYS — inclui o que ainda não vendemos em lugar nenhum.' },
  { id: 'reme',         rot: 'REME / RENAME',    dica: 'As moléculas que o SUS lista, mesmo as que não trabalhamos hoje.' },
]

// PUBLICADO logo depois de PRAZO (pedido do Luiz, 28/10/2026): as duas datas
// lado a lado dizem de cara se o edital é novo e quanto tempo ainda resta.
const COLS_ITENS = [
  'ESTAGIO', 'PRAZO', 'PUBLICADO', 'PRINCIPIO_ATIVO', 'ORGAO', 'REGRA', 'UF', 'MUNICIPIO', 'CAPAG',
  'TIPO', 'FORNECEDOR', 'RELACAO', 'VALOR', 'VIGENCIA',
  'MODALIDADE', 'OBJETO', 'NUMERO_CONTROLE',
]
const COLS_ORGAOS = [
  'ESTAGIO', 'ORGAO', 'REGRA', 'UF', 'MUNICIPIO', 'CAPAG', 'RELACAO', 'ACHADOS',
  'ULTIMA_COMPRA', 'VALOR', 'FORNECEDORES', 'TIPOS', 'ABRIR',
]
// Relatório "por contrato": mesmas colunas de COLS_ITENS, trocando RELACAO e
// OBJETO (que não fazem sentido lado a lado com EMPENHOS) por QTDE, que aqui
// é o que soma e vira saldo.
const COLS_CONTRATO = [
  'ESTAGIO', 'PRAZO', 'PRINCIPIO_ATIVO', 'ORGAO', 'UF', 'MUNICIPIO',
  'TIPO', 'FORNECEDOR', 'QTDE', 'VALOR', 'PUBLICADO', 'VIGENCIA',
  'MODALIDADE', 'NUMERO_CONTROLE',
]

/** "25/11/2025 a 25/11/2026" — só monta quando há pelo menos uma ponta;
 *  Contrato/Empenho costumam ter as duas, Edital não tem vigência própria
 *  (o que ele tem é prazo de proposta, já mostrado em PRAZO). */
const fmtVigencia = o => (o.inicio_vigencia || o.fim_vigencia)
  ? `${fmtDataPncp(o.inicio_vigencia) || '?'} a ${fmtDataPncp(o.fim_vigencia) || '?'}`
  : ''

/** Linha do relatório "por contrato" com só algumas colunas preenchidas (as
 *  de totais/saldo) — monta pelo NOME da coluna, não por posição, para não
 *  desalinhar toda vez que COLS_CONTRATO ganhar ou perder uma coluna. */
const linhaContratoParcial = valores => COLS_CONTRATO.map(c => valores[c] ?? '')

function Selo({ estagio }) {
  const e = ESTAGIOS[estagio] || { cor: 'bg-gray-100 text-gray-600 border-gray-200', ponto: 'text-gray-400' }
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border text-[11px] font-medium ${e.cor}`}>
      <CircleDot size={10} className={e.ponto} />{estagio || '—'}
    </span>
  )
}

export default function ProspeccaoTab() {
  const [resumo, setResumo] = useState(null)
  const [itens, setItens] = useState([])
  const [orgaos, setOrgaos] = useState([])
  const [ufsDisp, setUfsDisp] = useState([])
  const [loading, setLoading] = useState(false)
  const [erro, setErro] = useState('')
  const [varredura, setVarredura] = useState(null)
  const [visao, setVisao] = useState('orgaos')
  // Eixo da busca (15/10/2026): pela MOLÉCULA (o de sempre) ou pelo ÓRGÃO —
  // tudo que o órgão tem aberto, item a item, sem depender do nome bater.
  const [modo, setModo] = usePersistedState('prospeccao_modo', 'molecula')
  const [busca, setBusca] = useState({
    molecula: '', ufs: [], dias: 730, estrito: false,
    fonte: 'digitada', apenas_abertos: false, limite_moleculas: '',
  })
  const [contagens, setContagens] = useState({})
  const [limpando, setLimpando] = useState(false)
  const [exportandoContrato, setExportandoContrato] = useState(false)
  const [msg, setMsg] = useState('')
  const [filtros, setFiltros] = useState({ estagio: '', excluir_carteira: false })
  //: Esfera do órgão publicador (30/10/2026) — filtro de servidor.
  const [esferas, setEsferas] = useState(TODAS_ESFERAS)
  const [contagemEsfera, setContagemEsfera] = useState(null)
  // Ficha de dados para o laboratório: { row (linha CRUA), opts, texto }.
  const [ficha, setFicha] = useState(null)
  const [limite, setLimite] = useState(5000)
  // Total REAL do recorte (a base pode ser maior que o limite) e se cortou.
  const [meta, setMeta] = useState({ total: 0, exibidos: 0, truncado: false })
  const [descarteAberto, setDescarteAberto] = useState(false)
  const timerRef = useRef(null)
  const importInputRef = useRef(null)

  useEffect(() => {
    api.get('/prospeccao/ufs').then(r => setUfsDisp(r.data.ufs ?? [])).catch(() => setUfsDisp([]))
    return () => clearInterval(timerRef.current)
  }, [])

  // Filtro de tela é ESTADO; a busca é EFEITO desse estado. Nunca
  // `setState(...)` seguido de `carregar()` no mesmo handler — o `setState` é
  // assíncrono e o `carregar()` leria o valor ANTIGO da closure (stale
  // closure: o chip acendia mas o parâmetro nunca chegava ao servidor).
  // Este efeito cobre o primeiro render (o mount NÃO chama mais `carregar()`
  // acima — senão seriam duas rodadas) e toda mudança de filtro de estágio ou
  // de "esconder carteira".
  useEffect(() => { carregar() }, [filtros.estagio, filtros.excluir_carteira, esferas.join(',')]) // eslint-disable-line react-hooks/exhaustive-deps

  // A faixa de truncamento reflete a visão ativa: a listagem de documentos
  // (itens) e o agregado por órgão têm totais/limites próprios (Frente 1).
  const [totaisVisao, setTotaisVisao] = useState({ itens: null, orgaos: null })
  useEffect(() => {
    const t = visao === 'orgaos' ? totaisVisao.orgaos : totaisVisao.itens
    if (t) setMeta(t)
  }, [visao, totaisVisao])

  // As contagens dependem da UF: "contratos" em PB é o que vendemos em PB.
  useEffect(() => {
    api.get('/prospeccao/fontes', { params: { ufs: busca.ufs.join(',') } })
      .then(r => setContagens(r.data.contagens ?? {}))
      .catch(() => setContagens({}))
  }, [busca.ufs])

  // ";" junta termos num só item (é a mesma combinação — "VALSARTANA;SACUBITRIL"
  // é 1 produto). "," e quebra de linha separam itens DIFERENTES (lote — cada
  // um vira uma busca própria). Sem essa distinção, uma combinação virava duas
  // moléculas soltas e trazia ruído de produtos que não têm nada a ver.
  function alvosDigitados(texto) {
    return texto.split(/[,\n]+/)
      .map(g => g.replace(/;/g, ' ').replace(/\s+/g, ' ').trim())
      .filter(Boolean)
  }

  // Importa uma lista de princípios ativos de um Excel/CSV (ex.: catálogo de
  // produtos de um fabricante) direto para o campo de busca. É só um atalho
  // pra não digitar molécula por molécula — nada aqui é salvo em lugar
  // nenhum, é o mesmo texto que apareceria se você tivesse digitado à mão,
  // some ao recarregar a página como qualquer coisa no campo de busca.
  const CABECALHOS_PRINCIPIO_ATIVO = [
    'princípio ativo', 'principio ativo', 'principio_ativo', 'princípio_ativo',
    'molécula', 'molecula', 'ingrediente ativo', 'dci', 'substância', 'substancia',
  ]

  function importarListaDeArquivo(e) {
    const arquivo = e.target.files?.[0]
    e.target.value = '' // permite reimportar o mesmo arquivo depois
    if (!arquivo) return
    const leitor = new FileReader()
    leitor.onload = async ev => {
      try {
        const XLSX = await carregarXLSX()
        const wb = XLSX.read(ev.target.result, { type: 'array' })
        const ws = wb.Sheets[wb.SheetNames[0]]
        const linhas = XLSX.utils.sheet_to_json(ws, { header: 1, defval: '' })
        if (!linhas.length) { setErro('Planilha vazia.'); return }

        // Acha a coluna de princípio ativo pelo cabeçalho; se não achar
        // nenhum nome conhecido, assume que é a única coluna (ou a 1ª).
        const cabecalho = linhas[0].map(c => String(c || '').trim().toLowerCase())
        let col = cabecalho.findIndex(c => CABECALHOS_PRINCIPIO_ATIVO.includes(c))
        const temCabecalhoReconhecido = col !== -1
        if (col === -1) col = 0

        const corpo = temCabecalhoReconhecido ? linhas.slice(1) : linhas
        const novos = corpo
          .map(l => String(l[col] || '').trim())
          .filter(Boolean)

        if (!novos.length) { setErro('Não encontrei nenhum princípio ativo na planilha.'); return }

        // Junta com o que já estava no campo, sem duplicar (comparação sem
        // acento/caixa pra não deixar passar "Dasatinibe" e "DASATINIBE").
        const chave = s => s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        const existentes = alvosDigitados(busca.molecula)
        const vistos = new Set(existentes.map(chave))
        const combinados = [...existentes]
        for (const nome of novos) {
          const k = chave(nome)
          if (!vistos.has(k)) { vistos.add(k); combinados.push(nome) }
        }

        setBusca(b => ({ ...b, molecula: combinados.join(', ') }))
        setMsg(`${novos.length} princípio(s) ativo(s) importado(s) de "${arquivo.name}"`
          + (temCabecalhoReconhecido ? ` (coluna "${cabecalho[col]}")` : ' (1ª coluna)') + '.')
        setErro('')
      } catch (err) {
        setErro('Não consegui ler essa planilha: ' + (err?.message || String(err)))
      }
    }
    leitor.readAsArrayBuffer(arquivo)
  }

  function carregar() {
    setLoading(true); setErro('')
    const alvos = alvosDigitados(busca.molecula)
    const alvoUnico = alvos.length === 1 ? alvos[0] : ''
    const params = {}
    // O backend agora entende a mesma convenção do campo (","=moléculas
    // diferentes/OU, ";"/"+"=combinação/E), então manda o texto cru — não só
    // quando é 1 molécula. Antes, com 2+ moléculas o filtro simplesmente não
    // era enviado, e a tela mostrava TODOS os achados da base (de qualquer
    // molécula), não só os do lote digitado.
    if (busca.molecula.trim()) params.principio_ativo = busca.molecula.trim()
    if (filtros.excluir_carteira) params.excluir_carteira = true
    // As UFs marcadas na tela também precisam valer na LEITURA, não só na
    // varredura — senão marcar uma UF só limita o que a próxima busca no
    // PNCP traz, e a tabela continua mostrando achados de UFs não marcadas.
    if (busca.ufs.length) params.ufs = busca.ufs.join(',')
    params.limite = limite
    // Estágio é filtro de SERVIDOR (D3d) — o backend entrega só o estágio
    // pedido; a tabela não filtra mais no cliente (o dado cortado pelo limite
    // nunca chegava ao navegador e o chip anunciava um número que a tabela
    // não entregava).
    if (filtros.estagio) params.estagio = filtros.estagio
    const esf = paramEsferas(esferas)
    if (esf) params.esferas = esf
    // Os cartões recebem os MESMOS filtros da listagem (sem o limite) — o
    // cartão nunca anuncia um total diferente do da tabela (Defeito 3).
    const paramsResumo = { ...params }
    delete paramsResumo.limite
    const pedidos = [
      api.get('/prospeccao/', { params }).then(r => r.data),
      api.get('/prospeccao/resumo', { params: paramsResumo }).then(r => r.data),
    ]
    if (alvoUnico) {
      const paramsOrgao = { principio_ativo: alvoUnico }
      if (busca.ufs.length) paramsOrgao.ufs = busca.ufs.join(',')
      // Frente 1: o chip de estágio também filtra a visão por órgão (no
      // servidor, sobre o documento representativo de cada órgão).
      if (filtros.estagio) paramsOrgao.estagio = filtros.estagio
      if (esf) paramsOrgao.esferas = esf
      pedidos.push(api.get('/prospeccao/por_orgao', {
        params: paramsOrgao,
      }).then(r => r.data).catch(() => ({ orgaos: [], total: 0, exibidos: 0, truncado: false, limite: 0 })))
    }
    Promise.all(pedidos)
      .then(([lista, res, agrup]) => {
        setItens(lista.achados ?? [])
        setContagemEsfera(lista.contagem_esfera ?? null)
        setResumo(res)
        setOrgaos(agrup?.orgaos ?? [])
        // Guarda os totais de CADA visão; o useEffect acima escolhe o da
        // visão ativa (e ao alternar, o aviso de truncamento acompanha).
        setTotaisVisao({
          itens: {
            total: lista.total ?? 0,
            exibidos: lista.exibidos ?? (lista.achados?.length ?? 0),
            truncado: !!lista.truncado,
          },
          orgaos: agrup ? {
            total: agrup.total ?? 0,
            exibidos: agrup.exibidos ?? (agrup.orgaos?.length ?? 0),
            truncado: !!agrup.truncado,
          } : null,
        })
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setLoading(false))
  }

  function varrer() {
    setErro('')
    const moleculas = alvosDigitados(busca.molecula)
    if (!moleculas.length && busca.fonte === 'digitada') {
      setErro('Informe um princípio ativo ou escolha uma origem abaixo.'); return
    }
    api.post('/prospeccao/varrer', {
      moleculas, fonte: busca.fonte, ufs: busca.ufs,
      dias: Number(busca.dias) || 730, estrito: busca.estrito,
      apenas_abertos: busca.apenas_abertos,
      // vazio = todas (decisão de 01/10/2026: a origem é varrida inteira)
      limite_moleculas: Number(busca.limite_moleculas) > 0 ? Number(busca.limite_moleculas) : null,
    })
      .then(() => {
        setVarredura({ rodando: true, mensagem: 'Iniciando…', atual: 0, total: 0 })
        clearInterval(timerRef.current)
        timerRef.current = setInterval(async () => {
          try {
            const st = (await api.get('/prospeccao/status')).data
            setVarredura(st)
            if (!st.rodando) { clearInterval(timerRef.current); carregar() }
          } catch { clearInterval(timerRef.current) }
        }, 2000)
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
  }

  function cancelar() {
    // O backend só pede para parar; a thread encerra o item corrente e grava
    // o que já achou. Por isso a barra continua até o status virar.
    api.post('/prospeccao/cancelar').catch(() => {})
  }

  function limpar() {
    // Limpa o recorte visível quando há UMA molécula digitada; senão, tudo
    // (inclusive quando é lote de várias — não dá pra restringir por uma só
    // sem arriscar apagar o que não devia, e deixar o resto intocado).
    // Apagar aqui é barato: a tabela é resultado de busca, não cadastro.
    const alvos = alvosDigitados(busca.molecula)
    const mol = alvos.length === 1 ? alvos[0] : ''
    const escopo = mol ? `os achados de "${mol}"` : 'TODOS os achados de prospecção'
    if (!window.confirm(`Apagar ${escopo}?\n\nIsso não afeta contratos, o olho do PNCP nem as oportunidades — só esta aba. Você pode refazer a varredura depois.`)) return
    setLimpando(true); setErro(''); setMsg('')
    const params = {}
    if (mol) params.principio_ativo = mol
    api.delete('/prospeccao/', { params })
      .then(r => {
        setMsg(`${(r.data.removidos ?? 0).toLocaleString('pt-BR')} achado(s) removido(s).`)
        carregar()
      })
      .catch(e => setErro(e.response?.data?.detail || String(e)))
      .finally(() => setLimpando(false))
  }

  function alternarUf(uf) {
    setBusca(b => ({
      ...b,
      ufs: b.ufs.includes(uf) ? b.ufs.filter(u => u !== uf) : [...b.ufs, uf],
    }))
  }

  const relacaoDe = o => o.ja_fornecemos ? '★ já fornecemos aqui'
                       : o.ja_cliente ? '• já é cliente' : 'órgão novo'

  // Nota de risco fiscal do comprador (Tesouro Nacional). '—' = órgão
  // federal/consórcio, que não tem CAPAG própria; vazio = deveria ter nota
  // mas a planilha local ainda não trouxe esse município/estado.
  const capagDe = o => o.capag_nota ? o.capag_nota
                     : (o.capag_tipo === 'federal' || o.capag_tipo === 'consorcio') ? '—' : ''

  const regrasOrgao = useRegrasOrgao()
  const linhasItens = useMemo(() => {
    // D3d: o filtro de estágio é do SERVIDOR — `itens` já chegam filtrados.
    const filtrados = itens

    // Achado mais recente (maior PUBLICADO) de cada TIPO nesta lista — é o
    // "o que mudou por último" de Edital, Ata, Contrato e Empenho, todos
    // juntos na mesma tabela. Recalcula a cada busca/filtro, não é fixo.
    const maisRecentePorTipo = {}
    for (const o of filtrados) {
      if (!o.data_publicacao) continue
      if (!maisRecentePorTipo[o.tipo] || o.data_publicacao > maisRecentePorTipo[o.tipo]) {
        maisRecentePorTipo[o.tipo] = o.data_publicacao
      }
    }

    return filtrados.map(o => {
      const d = o.estagio === 'Proposta aberta' ? diasAte(o.encerramento_proposta) : null
      const recente = !!o.data_publicacao && o.data_publicacao === maisRecentePorTipo[o.tipo]
      return {
        ESTAGIO: rotuloEstagio(o.estagio),
        PRAZO: d === null ? '' : d === 0 ? 'HOJE' : `${d} dia(s)`,
        PRINCIPIO_ATIVO: o.principio_ativo,
        ORGAO: o.orgao || o.unidade,
        // Aviso do painel de Regras (11/11/2026)
        REGRA: textoRegra(regrasOrgao, { cnpj: o.cnpj_orgao, orgao: o.orgao, unidade: o.unidade, uf: o.uf }),
        UF: o.uf,
        MUNICIPIO: o.municipio,
        CAPAG: capagDe(o),
        TIPO: o.tipo,
        FORNECEDOR: o.fornecedor || '—',
        RELACAO: relacaoDe(o),
        VALOR: o.valor_total ? fmtBRL(o.valor_total) : '',
        PUBLICADO: fmtDataPncp(o.data_publicacao),
        VIGENCIA: fmtVigencia(o),
        MODALIDADE: o.modalidade,
        OBJETO: o.objeto,
        NUMERO_CONTROLE: o.numero_controle,
        LINK: o.link || '',
        MAIS_RECENTE: recente ? `${o.tipo} mais recente` : '',
        _link: o.link,
        _estagio: o.estagio,
        _recente: recente,
        _tipo: o.tipo,
        // A ficha usa campos que a tabela não exibe (descricao_item,
        // quantidade, encerramento_proposta). Guardar a linha crua evita
        // uma segunda ida ao servidor só para montar um texto.
        _raw: o,
      }
    })
  }, [itens, regrasOrgao])

  // A visão por órgão agrupa os documentos de um CNPJ (o estágio da linha é o
  // do documento mais adiantado). O filtro de estágio já vem aplicado no
  // servidor (/por_orgao?estagio=...) — este useMemo NÃO re-filtra por estágio
  // (só pelo "esconder carteira", que é client-side sobre o agregado).
  const linhasOrgaos = useMemo(() => orgaos
    .filter(o => !filtros.excluir_carteira || !o.ja_fornecemos)
    .map(o => ({
      ESTAGIO: rotuloEstagio(o.estagio),
      ORGAO: o.orgao,
      REGRA: textoRegra(regrasOrgao, { cnpj: o.cnpj_orgao, orgao: o.orgao, unidade: o.unidade, uf: o.uf }),
      UF: o.uf,
      MUNICIPIO: o.municipio,
      CAPAG: capagDe(o),
      RELACAO: relacaoDe(o),
      ACHADOS: o.achados,
      ULTIMA_COMPRA: fmtDataPncp(o.ultima_compra),
      VALOR: o.valor_total ? fmtBRL(o.valor_total) : '',
      FORNECEDORES: o.fornecedores || '—',
      TIPOS: o.tipos,
      // O documento que define o estágio da linha — é ele que abre no portal.
      ABRIR: o.numero_controle ? `${o.tipo_principal} ${o.numero_controle}` : '',
      LINK: o.link || '',
      _link: o.link,
      _estagio: o.estagio,
    })), [orgaos, filtros.excluir_carteira, regrasOrgao])

  // A ficha (cartão + texto) mora em FichaLabModal — a mesma da busca por órgão.
  function abrirFicha(row) {
    setFicha(row._raw || row)
  }

  const fmtQtde = v => {
    const n = Number(v) || 0
    return n % 1 === 0 ? n.toLocaleString('pt-BR')
                        : n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  }

  function linhaContratoDe(o) {
    const d = o.estagio === 'Proposta aberta' ? diasAte(o.encerramento_proposta) : null
    return {
      ESTAGIO: rotuloEstagio(o.estagio),
      PRAZO: d === null ? '' : d === 0 ? 'HOJE' : `${d} dia(s)`,
      PRINCIPIO_ATIVO: o.principio_ativo,
      ORGAO: o.orgao || o.unidade,
      UF: o.uf,
      MUNICIPIO: o.municipio,
      TIPO: o.tipo,
      FORNECEDOR: o.fornecedor || '—',
      QTDE: o.quantidade ? fmtQtde(o.quantidade) : '',
      VALOR: o.valor_total ? fmtBRL(o.valor_total) : '',
      PUBLICADO: fmtDataPncp(o.data_publicacao),
      VIGENCIA: fmtVigencia(o),
      MODALIDADE: o.modalidade,
      NUMERO_CONTROLE: o.numero_controle,
    }
  }

  // Nome de aba do Excel: máx. 31 caracteres, sem : \ / ? * [ ], sem repetir.
  function nomeAbaValido(nome, usados) {
    const base = String(nome || 'SEM MOLECULA').replace(/[:\\/?*[\]]/g, ' ').trim().slice(0, 31) || 'ABA'
    let final = base, i = 2
    while (usados.has(final)) { final = `${base.slice(0, 28)}~${i}`; i++ }
    usados.add(final)
    return final
  }

  // Relatório "CONTRATO + seus EMPENHOS + SALDO ATA" — pedido para não mexer
  // na tela nem no export normal, só somar isso à parte. Usa `itens` (a lista
  // BRUTA, sem o filtro de estágio da tela): se um chip escondesse
  // "Homologado", o contrato sumiria e o agrupamento perderia a ponta.
  //
  // O vínculo empenho→contrato vem do PNCP (`numeroControlePncpCompra`,
  // salvo como contratacao_origem) e só existe em achados trazidos por uma
  // varredura recente com "incluir vencedor" — achados antigos não têm.
  //
  // Quando o contrato não está entre os achados já varridos — o caso comum,
  // já que o objeto do edital costuma ser genérico ("Registro de Preço de
  // MEDICAMENTOS") e nunca casa com a busca por palavra-chave — busca ele ao
  // vivo no PNCP via GET /prospeccao/origem antes de desistir.
  //
  // Sai como .xlsx com UMA ABA POR PRODUTO (princípio ativo) — um lote de
  // "PEMBROLIZUMABE, ELTROMBOPAGUE" vira duas abas, cada uma só com os
  // contratos daquela molécula, em vez de tudo misturado numa única lista.
  async function exportarPorContrato() {
    const porChave = new Map()
    for (const o of itens) porChave.set(`${o.cnpj_orgao}|${o.numero_controle}`, o)

    const grupos = new Map()
    for (const o of itens) {
      if (o.tipo !== 'Empenho' || !o.contratacao_origem) continue
      const chave = `${o.cnpj_orgao}|${o.contratacao_origem}`
      if (!grupos.has(chave)) grupos.set(chave, [])
      grupos.get(chave).push(o)
    }

    if (!grupos.size) {
      setErro('Nenhum empenho com contrato de origem identificado nos achados carregados. '
        + 'Esse vínculo só existe em varreduras feitas depois desta atualização — refaça a '
        + 'varredura desta molécula para capturá-lo (achados antigos continuam aparecendo '
        + 'normalmente na tabela, só não entram neste relatório agrupado).')
      return
    }

    setErro(''); setExportandoContrato(true)
    try {
      // 1ª passada: descobre quais contratos faltam localmente e busca todos
      // ao vivo EM PARALELO (Promise.all). Em sequência, cada um podia levar
      // dezenas de segundos e a tela ficava "Buscando contratos…" por
      // minutos — sem travar de vez, mas parecendo travada. `timeout` na
      // chamada garante que ela nunca fica pendurada pra sempre, mesmo se o
      // PNCP não responder.
      const faltando = new Map()   // numero_controle -> molécula a usar na busca
      for (const [chave, empenhos] of grupos) {
        if (porChave.has(chave)) continue
        const [, origemNumeroControle] = chave.split('|')
        if (!faltando.has(origemNumeroControle)) {
          faltando.set(origemNumeroControle,
            empenhos[0]?.principio_ativo || alvosDigitados(busca.molecula)[0] || '')
        }
      }

      const buscadosAoVivo = new Map()   // cache: numero_controle -> item (ou null)
      await Promise.all([...faltando].map(([numeroControle, molecula]) =>
        api.get('/prospeccao/origem', {
          params: { numero_controle: numeroControle, principio_ativo: molecula },
          timeout: 15000,
        }).then(r => buscadosAoVivo.set(numeroControle, r.data.item))
          .catch(() => buscadosAoVivo.set(numeroControle, null))
      ))

      // 2ª passada: agrupa os CONTRATOS (não os empenhos individuais) por
      // princípio ativo — é isso que vira aba.
      const porMolecula = new Map()   // molécula -> Map(chave -> empenhos[])
      for (const [chave, empenhos] of grupos) {
        const molecula = empenhos[0]?.principio_ativo || 'SEM MOLÉCULA'
        if (!porMolecula.has(molecula)) porMolecula.set(molecula, new Map())
        porMolecula.get(molecula).set(chave, empenhos)
      }

      const XLSX = await carregarXLSX()
      const wb = XLSX.utils.book_new()
      const abasUsadas = new Set()
      for (const [molecula, gruposDaMolecula] of porMolecula) {
        const linhas = [COLS_CONTRATO]
        for (const [chave, empenhos] of gruposDaMolecula) {
          const [cnpj, origemNumeroControle] = chave.split('|')
          let contrato = porChave.get(chave)

          if (!contrato) {
            contrato = buscadosAoVivo.get(origemNumeroControle)
            if (contrato) contrato = { ...contrato, cnpj_orgao: cnpj }
          }

          // Órgão, unidade, UF, município e modalidade são do PROCESSO, não
          // do documento — o Empenho já varrido tem os mesmos valores que o
          // Edital que o originou (mesmo órgão comprando, mesma UF, mesma
          // modalidade). Preenche por aí quando a busca ao vivo não trouxe
          // (ou nem foi preciso chamá-la): dado que já está na mão, sem
          // depender de mais uma chamada ao PNCP.
          if (contrato) {
            const ref = empenhos[0] || {}
            contrato = {
              ...contrato,
              orgao: contrato.orgao || ref.orgao || '',
              unidade: contrato.unidade || ref.unidade || '',
              uf: contrato.uf || ref.uf || '',
              municipio: contrato.municipio || ref.municipio || '',
              modalidade: contrato.modalidade || ref.modalidade || '',
            }
          }

          linhas.push([])
          linhas.push(['CONTRATO'])
          if (contrato) {
            const l = linhaContratoDe(contrato)
            linhas.push(COLS_CONTRATO.map(c => l[c]))
            linhas.push(linhaContratoParcial({ VALOR: fmtBRL(contrato.preco_unitario || 0) }))
          } else {
            linhas.push([`Contrato ${origemNumeroControle} não encontrado — nem nos achados já `
              + 'varridos, nem numa busca ao vivo no PNCP agora. Pode ter sido cancelado/excluído, '
              + 'ou o item não bate mais com esta molécula no portal.'])
          }

          linhas.push(['EMPENHOS'])
          // O PNCP quase nunca traz a quantidade do item dentro do empenho —
          // só o valor empenhado. A quantidade empenhada sai daí: valor ÷
          // preço unitário do item no contrato/ata de origem (o mesmo que
          // aparece na tela "Itens" da contratação no portal). Só cai para a
          // quantidade literal do empenho se o contrato não tiver preço
          // unitário gravado.
          const precoUnitario = contrato ? Number(contrato.preco_unitario) || 0 : 0
          let somaQtde = 0, somaValor = 0
          const ordenados = [...empenhos].sort((a, b) => (a.data_publicacao || '').localeCompare(b.data_publicacao || ''))
          for (const e of ordenados) {
            const valor = Number(e.valor_total) || 0
            const qtdeCalc = precoUnitario > 0 ? Math.round(valor / precoUnitario) : (Number(e.quantidade) || 0)
            const l = linhaContratoDe(e)
            l.QTDE = qtdeCalc ? fmtQtde(qtdeCalc) : '0'
            linhas.push(COLS_CONTRATO.map(c => l[c]))
            somaQtde += qtdeCalc
            somaValor += valor
          }
          linhas.push(linhaContratoParcial({ QTDE: fmtQtde(somaQtde), VALOR: fmtBRL(somaValor) }))

          const saldo = contrato ? (Number(contrato.quantidade) || 0) - somaQtde : ''
          linhas.push(linhaContratoParcial({ FORNECEDOR: 'SALDO ATA', QTDE: saldo === '' ? '' : fmtQtde(saldo) }))
        }

        const ws = XLSX.utils.aoa_to_sheet(linhas)
        XLSX.utils.book_append_sheet(wb, ws, nomeAbaValido(molecula, abasUsadas))
      }

      XLSX.writeFile(wb, `prospeccao_por_contrato_${new Date().toISOString().slice(0, 10)}.xlsx`)
    } finally {
      setExportandoContrato(false)
    }
  }

  const pct = varredura?.total ? Math.round((varredura.atual / varredura.total) * 100) : 0
  const cards = [
    { rot: 'Achados', v: resumo?.achados, cor: 'bg-brand-600', icon: Compass },
    { rot: 'Órgãos comprando', v: resumo?.orgaos, cor: 'bg-sky-500', icon: Building2 },
    { rot: 'Proposta aberta', v: resumo?.proposta_aberta, cor: 'bg-sky-600', icon: CircleDot },
    { rot: 'Fora da carteira', v: resumo?.orgaos_fora_da_carteira, cor: 'bg-emerald-500', icon: Check },
  ]
  const estagios = Object.entries(resumo?.por_estagio ?? {})
    .sort((a, b) => b[1] - a[1])

  const seletorModo = (
    <div className="flex items-center gap-1 bg-white rounded-xl shadow-sm border border-gray-100 p-1 w-fit">
      {[['molecula', 'Por molécula', Compass], ['orgao', 'Por órgão (editais abertos)', Building2]].map(([id, rot, Icon]) => (
        <button key={id} onClick={() => setModo(id)}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition ${
            modo === id ? 'bg-brand-600 text-white' : 'text-gray-600 hover:bg-gray-50'}`}>
          <Icon size={13} /> {rot}
        </button>
      ))}
    </div>
  )

  if (modo === 'orgao') {
    return (
      <div className="space-y-5">
        {seletorModo}
        <BuscaPorOrgao ufsDisp={ufsDisp} />
      </div>
    )
  }

  return (
    <div className="space-y-5">
      {seletorModo}
      {erro && (
        <div className="flex items-start gap-3 bg-red-50 border border-red-200 rounded-xl p-4 text-sm text-red-700">
          <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" /><p>{erro}</p>
        </div>
      )}

      {msg && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-xl px-4 py-3 text-sm text-emerald-700">{msg}</div>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        {cards.map(({ rot, v, cor, icon: Icon }) => (
          <div key={rot} className="bg-white rounded-xl shadow-sm p-4 flex items-center gap-3">
            <div className={`p-2 rounded-lg ${cor}`}><Icon size={16} className="text-white" /></div>
            <div>
              <p className="text-xs text-gray-500">{rot}</p>
              <p className="text-base font-bold text-gray-800">
                {v === undefined || v === null ? '—' : v.toLocaleString('pt-BR')}
              </p>
            </div>
          </div>
        ))}
      </div>

      {/* Busca */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Compass size={16} className="text-brand-600" />
          <p className="text-xs font-semibold text-gray-600 uppercase tracking-wide">
            Buscar quem compra a molécula
          </p>
        </div>
        <p className="text-xs text-gray-500">
          Parte do <strong>princípio ativo</strong> e varre as UFs escolhidas, trazendo
          edital, ata, contrato e empenho de <strong>qualquer órgão</strong> — cliente nosso
          ou não. Diferente da aba PNCP, não exige contrato prévio; diferente de
          Oportunidades, não exige disputa aberta.
        </p>

        <div className="flex items-end gap-3 flex-wrap">
          <div className="flex-1 min-w-[240px]">
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">
              Princípio ativo <span className="normal-case text-gray-400">
                (vírgula separa moléculas diferentes; ";" junta como 1 combinação — ex.: SACUBITRIL;VALSARTANA)
              </span>
            </label>
            <div className="flex items-center gap-2">
              <input value={busca.molecula} onChange={e => setBusca(b => ({ ...b, molecula: e.target.value }))}
                onKeyDown={e => e.key === 'Enter' && carregar()}
                placeholder="RITUXIMABE, MESALAZINA…"
                className="flex-1 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              <input ref={importInputRef} type="file" accept=".xlsx,.xls,.csv" onChange={importarListaDeArquivo}
                className="hidden" />
              <button type="button" onClick={() => importInputRef.current?.click()}
                title='Importa uma lista de princípios ativos de um Excel/CSV (ex.: catálogo de um fabricante) direto pro campo de busca. Só preenche o campo — não salva nada, é a mesma busca de sempre.'
                className="flex items-center gap-1.5 px-3 py-2 border border-gray-300 text-gray-600 text-sm rounded-lg hover:bg-gray-50 transition whitespace-nowrap">
                <Upload size={14} /> Importar lista
              </button>
            </div>
          </div>
          <div>
            <label className={`block text-[10px] font-medium mb-1 uppercase tracking-wide ${busca.apenas_abertos ? 'text-gray-400' : 'text-gray-500'}`}>Período</label>
            <select value={busca.dias} onChange={e => setBusca(b => ({ ...b, dias: e.target.value }))}
              disabled={busca.apenas_abertos}
              title={busca.apenas_abertos
                ? 'No modo "somente em aberto" o filtro de proposta aberta substitui a janela de datas.'
                : 'Janela de datas da busca completa.'}
              className={`border rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand-500 outline-none ${busca.apenas_abertos ? 'bg-gray-100 text-gray-400 cursor-not-allowed border-gray-200' : 'border-gray-300'}`}>
              <option value={365}>1 ano</option>
              <option value={730}>2 anos</option>
              <option value={1095}>3 anos</option>
            </select>
          </div>
          <label className={`flex items-center gap-2 text-sm pb-2 ${busca.apenas_abertos ? 'text-gray-300' : 'text-gray-600'}`}
                 title={busca.apenas_abertos
                   ? 'No modo "somente em aberto" a conferência já é automática.'
                   : 'Confere a molécula item a item do edital. Mais lento, bem menos ruído.'}>
            <input type="checkbox" checked={busca.estrito || busca.apenas_abertos}
              disabled={busca.apenas_abertos}
              onChange={e => setBusca(b => ({ ...b, estrito: e.target.checked }))}
              className="rounded border-gray-300" />
            Conferir itens
          </label>
          {/* Limite pertence ao grupo de LEITURA — junto dos filtros, antes do
              Filtrar (não colado no botão de varredura). */}
          <div title="Linhas carregadas por vez — a base pode ser maior; a faixa âmbar avisa quando a listagem corta.">
            <label className="block text-[10px] font-medium text-gray-500 mb-1 uppercase tracking-wide">Limite</label>
            <input type="number" min={500} max={20000} step={500} value={limite}
              onChange={e => setLimite(Number(e.target.value) || 5000)}
              className="border border-gray-300 rounded-lg px-3 py-2 text-sm w-24 focus:ring-2 focus:ring-brand-500 outline-none" />
          </div>
          <button onClick={carregar} disabled={loading}
            className="flex items-center gap-2 px-4 py-2 border border-gray-200 text-gray-600 text-sm rounded-lg hover:bg-gray-50 transition">
            <Search size={14} /> Filtrar
          </button>
          <button onClick={limpar} disabled={limpando || varredura?.rodando || !resumo?.achados}
            title={busca.molecula.trim()
              ? `Apaga só os achados de "${busca.molecula.trim()}"`
              : 'Apaga todos os achados de prospecção. Não afeta contratos nem o olho do PNCP.'}
            className="flex items-center gap-2 px-4 py-2 border border-red-200 text-red-600 text-sm rounded-lg hover:bg-red-50 transition disabled:opacity-40">
            {limpando ? <RefreshCw size={14} className="animate-spin" /> : <Trash2 size={14} />}
            {limpando ? 'Limpando…' : busca.molecula.trim() ? 'Limpar esta molécula' : 'Limpar tudo'}
          </button>

          {/* Bloco de VARREDURA no PNCP — separado visualmente dos filtros de
              leitura para um clique aqui não ser confundido com "Filtrar". */}
          <div className="ml-auto flex items-end gap-2 border-l border-gray-200 pl-4">
            <div className="mr-1 hidden sm:block text-[10px] text-gray-400 uppercase tracking-wide self-center pr-1">
              Buscar no PNCP
            </div>
            {varredura?.rodando ? (
              <button onClick={cancelar} disabled={varredura?.cancelar}
                title="Para na próxima molécula. O que já foi encontrado é gravado."
                className="flex items-center gap-2 px-5 py-2 bg-red-600 text-white text-sm rounded-lg hover:bg-red-700 transition disabled:opacity-60">
                <StopCircle size={14} />
                {varredura?.cancelar ? 'Parando…' : 'Cancelar'}
              </button>
            ) : (
              <button onClick={varrer}
                className="flex items-center gap-2 px-5 py-2 bg-brand-600 text-white text-sm rounded-lg hover:bg-brand-700 transition">
                <Compass size={14} /> Varrer PNCP
              </button>
            )}
          </div>
        </div>

        {/* Origem das moléculas — evita digitar uma a uma quando a pergunta é
            "o que está aberto de TUDO que eu trabalho". */}
        <div className="border-t border-gray-100 pt-3">
          <div className="flex items-center justify-between mb-2 gap-3 flex-wrap">
            <label className="text-[10px] font-medium text-gray-500 uppercase tracking-wide">
              Ou varra por origem, sem digitar molécula
            </label>
            <label className="flex items-center gap-2 text-sm text-gray-700"
                   title="Filtra no próprio PNCP por editais que ainda recebem proposta — é o que torna viável varrer centenas de moléculas. A conferência nos itens roda automaticamente neste modo.">
              <input type="checkbox" checked={busca.apenas_abertos}
                onChange={e => setBusca(b => ({ ...b, apenas_abertos: e.target.checked }))}
                className="rounded border-gray-300" />
              <span className="font-medium">Somente processos em aberto</span>
              <span className="text-[10px] text-gray-400">(confere os itens)</span>
            </label>
          </div>

          <div className="flex flex-wrap gap-2">
            {FONTES.map(({ id, rot, dica }) => {
              const n = id === 'digitada' ? null : contagens[id]
              const ativo = busca.fonte === id
              return (
                <button key={id} title={dica}
                  onClick={() => setBusca(b => ({ ...b, fonte: id }))}
                  className={`px-3 py-1.5 rounded-lg border text-xs font-medium transition ${
                    ativo ? 'bg-brand-600 text-white border-brand-600'
                          : 'bg-white text-gray-600 border-gray-200 hover:border-brand-400'
                  }`}>
                  {rot}
                  {n !== null && n !== undefined && (
                    <span className={`ml-1.5 ${ativo ? 'opacity-80' : 'text-gray-400'}`}>
                      {n.toLocaleString('pt-BR')}
                    </span>
                  )}
                </button>
              )
            })}
            {busca.fonte !== 'digitada' && (
              <div className="flex items-center gap-2">
                <label className="text-[10px] text-gray-500 uppercase tracking-wide">Máx.</label>
                <input type="number" min={1} value={busca.limite_moleculas} placeholder="todas" title="Vazio = varre todas as moléculas da origem"
                  onChange={e => setBusca(b => ({ ...b, limite_moleculas: e.target.value }))}
                  className="w-20 border border-gray-300 rounded-lg px-2 py-1.5 text-sm focus:ring-2 focus:ring-brand-500 outline-none" />
              </div>
            )}
          </div>

          {busca.fonte !== 'digitada' && (
            <p className="text-[11px] text-gray-500 mt-2">
              Vai varrer {Number(busca.limite_moleculas) > 0 ? 'até ' : 'todas as '}<strong>{(Number(busca.limite_moleculas) > 0 ? Math.min(Number(busca.limite_moleculas), contagens[busca.fonte] ?? 0) : (contagens[busca.fonte] ?? 0)).toLocaleString('pt-BR')}</strong>{' '}
              molécula(s) de <strong>{FONTES.find(f => f.id === busca.fonte)?.rot.toLowerCase()}</strong>
              {busca.ufs.length ? <> em <strong>{busca.ufs.join(', ')}</strong></> : ' em todas as UFs'}.
              {!busca.apenas_abertos && (
                <span className="text-amber-700"> Sem &quot;somente em aberto&quot;, isso traz {busca.dias === 730 ? '2 anos' : 'todo o período'} de histórico
                  e pode demorar bastante.</span>
              )}
            </p>
          )}
        </div>

        {/* UFs — várias de uma vez, para cobrir o setor inteiro */}
        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="text-[10px] font-medium text-gray-500 uppercase tracking-wide">
              UFs {busca.ufs.length ? `(${busca.ufs.length} selecionada${busca.ufs.length > 1 ? 's' : ''})` : '— vazio busca em todas'}
            </label>
            {busca.ufs.length > 0 && (
              <button onClick={() => setBusca(b => ({ ...b, ufs: [] }))}
                className="text-[11px] text-gray-500 hover:text-gray-700 underline">limpar</button>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {ufsDisp.map(uf => (
              <button key={uf} onClick={() => alternarUf(uf)}
                className={`px-2.5 py-1 rounded-lg border text-xs font-medium transition ${
                  busca.ufs.includes(uf)
                    ? 'bg-brand-600 text-white border-brand-600'
                    : 'bg-white text-gray-600 border-gray-200 hover:border-brand-400'
                }`}>{uf}</button>
            ))}
          </div>
        </div>

        {varredura?.rodando && (
          <div className="space-y-1">
            <div className="flex justify-between text-xs text-gray-500">
              <span>{varredura.mensagem}</span><span>{pct}%</span>
            </div>
            <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
              <div className={`h-full transition-all ${varredura?.cancelar ? 'bg-red-500' : 'bg-brand-600'}`}
                   style={{ width: `${pct}%` }} />
            </div>
            {varredura?.cancelar && (
              <p className="text-[11px] text-red-600">
                Aguardando a molécula atual terminar — o que já foi encontrado será gravado.
              </p>
            )}
          </div>
        )}
        {/* 13/11/2026: aborto e erro NÃO podem cair na caixa verde. Antes uma
            varredura que parava na 1ª de 189 moléculas ("API instável")
            aparecia como "42 achado(s) · 42 novo(s)" — e cada clique refazia
            as mesmas primeiras moléculas. */}
        {varredura && !varredura.rodando && (varredura.abortado || varredura.erro) && (
          <p className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2 font-medium">
            ⚠ {varredura.mensagem || varredura.erro}
            {varredura.abortado && varredura.resultado?.achados > 0 && (
              <span className="block mt-1 font-normal">
                O que foi achado antes de parar ({varredura.resultado.achados} achado(s)) foi gravado.
                Rodar de novo recomeça do início da lista.
              </span>
            )}
          </p>
        )}
        {varredura && !varredura.rodando && varredura.resultado && !varredura.erro && !varredura.abortado && (
          <p className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">
            {varredura.resultado.cancelado && <strong>Cancelada — </strong>}
            {varredura.resultado.achados} achado(s) · {varredura.resultado.novos} novo(s) ·{' '}
            {varredura.resultado.orgaos} órgão(s) no total.
            {varredura.resultado.descartados > 0 && (
              <span className="text-emerald-600">
                {' '}Conferência nos itens descartou {varredura.resultado.descartados} de{' '}
                {varredura.resultado.brutos} que a busca trouxe por relevância.
                {varredura.resultado.descartados_detalhe?.length > 0 && (
                  <span className="block mt-1 text-amber-700">
                    <button
                      type="button"
                      onClick={() => setDescarteAberto(!descarteAberto)}
                      className="underline hover:text-amber-900">
                      ver o quê e por quê
                    </button>
                  </span>
                )}
              </span>
            )}
            {descarteAberto && (
              <span className="block mt-1 text-[11px] text-gray-500 border-t border-emerald-100 pt-1 max-h-40 overflow-auto">
                {(varredura.resultado.descartados_detalhe || []).map((d, i) => (
                  <span key={i} className="block">
                    {d.numero_controle} · {d.principio_ativo} — {d.motivo}
                  </span>
                ))}
              </span>
            )}
            {varredura.truncado && (
              <span className="block mt-1 text-amber-700">
                ⚠ Resultado truncado: o teto de páginas foi atingido e parte dos achados
                não foi baixada. Reduza o número de moléculas ou restrinja as UFs.
              </span>
            )}
            {/* Aviso DIFERENTE do de cima. Aquele diz "não vi tudo desta
                molécula"; este diz "não olhei estas moléculas". Sem ele a tela
                dizia "Concluída" com centenas de substâncias nunca consultadas —
                e o usuário concluía que não havia nada lá fora. */}
            {varredura.resultado?.lista_truncada && (
              <span className="block mt-1 text-red-700 font-medium">
                ⚠ A varredura NÃO cobriu tudo: consultou{' '}
                {varredura.resultado.moleculas_pedidas - varredura.resultado.moleculas_cortadas}{' '}
                de {varredura.resultado.moleculas_pedidas} substâncias.{' '}
                <strong>{varredura.resultado.moleculas_cortadas} ficaram de fora</strong>{' '}
                pelo limite da varredura — o corte é alfabético, então some sempre o mesmo
                fim da lista
                {varredura.resultado.primeira_cortada
                  ? `, a partir de "${varredura.resultado.primeira_cortada}"` : ''}.
                {varredura.resultado.exemplos_cortados?.length > 0 && (
                  <span className="block text-[11px] font-normal opacity-90 mt-0.5">
                    Não consultadas: {varredura.resultado.exemplos_cortados.join(' · ')}
                    {varredura.resultado.moleculas_cortadas >
                      varredura.resultado.exemplos_cortados.length ? ' …' : ''}
                  </span>
                )}
              </span>
            )}
          </p>
        )}
      </div>

      {/* Esfera do órgão publicador (30/10/2026) — filtro de servidor */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 px-4 py-3">
        <EsferaFiltro valor={esferas} onChange={setEsferas} contagem={contagemEsfera} />
      </div>

      {/* Estágio: filtro e legenda ao mesmo tempo */}
      {estagios.length > 0 && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
          <p className="text-[10px] font-medium text-gray-500 uppercase tracking-wide mb-2">
            Situação atual — clique para filtrar
          </p>
          <div className="flex flex-wrap gap-2">
            {/* O clique SÓ muda o estado; quem busca é o useEffect que observa
                filtros.estagio (nunca chamar carregar() aqui — setState é
                assíncrono e carregar() leria o valor antigo da closure). */}
            <button onClick={() => setFiltros(f => ({ ...f, estagio: '' }))}
              className={`px-2.5 py-1 rounded-lg border text-[11px] font-medium transition ${
                !filtros.estagio ? 'bg-gray-800 text-white border-gray-800' : 'bg-white text-gray-600 border-gray-200'
              }`}>todos</button>
            {estagios.map(([nome, qtd]) => {
              const e = ESTAGIOS[nome] || {}
              const ativo = filtros.estagio === nome
              return (
                <button key={nome} onClick={() => setFiltros(f => ({ ...f, estagio: ativo ? '' : nome }))}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[11px] font-medium transition ${
                    ativo ? 'ring-2 ring-brand-400 ' : ''}${e.cor || 'bg-gray-100 text-gray-600 border-gray-200'}`}>
                  <CircleDot size={10} className={e.ponto} />{nome}
                  <span className="opacity-70">{qtd}</span>
                </button>
              )
            })}
          </div>
        </div>
      )}

      {/* Aviso de listagem cortada pelo limite (a base é maior que o exibido).
          Só quando há linha cortada de verdade: `exibidos === 0` é "não existe
          nada neste recorte", não truncagem (F1-BUG) — zero linha nunca é
          "aumente o limite". */}
      {meta.truncado && meta.exibidos > 0 && (
        <div className="flex items-center justify-between gap-3 bg-amber-50 border border-amber-200 rounded-xl px-4 py-2.5 text-sm text-amber-800">
          <span className="flex items-center gap-2">
            <AlertTriangle size={15} className="flex-shrink-0" />
            Mostrando {meta.exibidos.toLocaleString('pt-BR')} de {meta.total.toLocaleString('pt-BR')}.
            Refine o filtro, ou aumente o limite e clique em Filtrar.
          </span>
        </div>
      )}

      {/* Resultados */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 space-y-3">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex gap-1 bg-gray-100 rounded-lg p-1">
            <button onClick={() => setVisao('orgaos')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition ${
                visao === 'orgaos' ? 'bg-white text-gray-800 shadow-sm' : 'text-gray-500'
              }`}><LayoutGrid size={13} /> Por órgão</button>
            <button onClick={() => setVisao('itens')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition ${
                visao === 'itens' ? 'bg-white text-gray-800 shadow-sm' : 'text-gray-500'
              }`}><List size={13} /> Documento a documento</button>
          </div>
          <div className="flex items-center gap-3 flex-wrap">
            <label className="flex items-center gap-2 text-sm text-gray-600">
              <input type="checkbox" checked={filtros.excluir_carteira}
                onChange={e => { setFiltros(f => ({ ...f, excluir_carteira: e.target.checked })) }}
                className="rounded border-gray-300" />
              Esconder onde já fornecemos
            </label>
            {visao === 'itens' && (
              <button onClick={exportarPorContrato} disabled={exportandoContrato}
                title="Agrupa cada CONTRATO com os EMPENHOS ligados a ele (mesmo órgão). A quantidade empenhada é calculada por valor ÷ preço unitário do item no contrato (o PNCP não traz a quantidade do item dentro do empenho), e o saldo de ata sai de quantidade do contrato − quantidade empenhada. Quando o contrato não está entre os achados já varridos, busca ele ao vivo no PNCP. Não muda a tabela acima — gera um Excel à parte, com uma aba por princípio ativo."
                className="flex items-center gap-2 px-3 py-1.5 border border-gray-200 text-gray-600 text-xs rounded-lg hover:bg-gray-50 transition disabled:opacity-50">
                {exportandoContrato ? <RefreshCw size={13} className="animate-spin" /> : <FileSpreadsheet size={13} />}
                {exportandoContrato ? 'Buscando contratos…' : 'Exportar por contrato (saldo)'}
              </button>
            )}
          </div>
        </div>

        {visao === 'orgaos' && !busca.molecula.trim() && (
          <p className="text-xs text-gray-500 bg-gray-50 border border-gray-200 rounded-lg px-3 py-2">
            A visão por órgão precisa de um princípio ativo — é ele que define
            &quot;quem compra o quê&quot;. Digite a molécula acima e clique em Filtrar.
          </p>
        )}

        <DataTable
          ordemInicial={{ col: 'PUBLICADO', dir: 'desc' }}  // regra do Luiz (30/10/2026): mais novo primeiro
          rows={visao === 'orgaos' ? linhasOrgaos : linhasItens}
          columns={visao === 'orgaos' ? COLS_ORGAOS : COLS_ITENS}
          pageSize={50}
          exportNome={visao === 'orgaos' ? 'prospeccao_por_orgao' : 'prospeccao_documentos'}
          exportPdf
          exportExtraColumns={['LINK', 'MAIS_RECENTE']}
          onRowClick={row => row._link && window.open(row._link, '_blank', 'noopener')}
          cellLinks={{ PRINCIPIO_ATIVO: { href: row => urlFichaMolecula(row.PRINCIPIO_ATIVO), title: 'Abrir a ficha da molécula numa aba nova' } }}
          rowAction={visao === 'orgaos' ? null : {
            icon: ClipboardList,
            title: 'Dados para o laboratório',
            visivel: row => temFicha(row._estagio),
            onClick: abrirFicha,
          }}
          getRowClass={row => [
            ESTAGIOS[row._estagio]?.linha || '',
            row._recente ? (CORES_RECENTE[row._tipo] || 'border-l-4 border-l-amber-400') : '',
            row._link ? 'cursor-pointer' : '',
          ].filter(Boolean).join(' ')}
        />
        {visao !== 'orgaos' && (
          <p className="text-[11px] text-gray-400 flex items-center gap-3 flex-wrap">
            <span>Borda colorida na linha = o achado mais recente daquele tipo nesta busca:</span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block w-2 h-2 rounded-full bg-sky-400" />Edital
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block w-2 h-2 rounded-full bg-cyan-400" />Ata
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block w-2 h-2 rounded-full bg-emerald-400" />Contrato
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block w-2 h-2 rounded-full bg-violet-400" />Empenho
            </span>
          </p>
        )}
        <p className="text-[11px] text-gray-400">
          Clique em qualquer linha para abrir o documento no Portal Nacional de
          Contratações Públicas.
        </p>
      </div>

      {/* Ficha de dados para o laboratório — componente compartilhado. */}
      {ficha && <FichaLabModal row={ficha} onClose={() => setFicha(null)} onErro={setErro} />}
    </div>
  )
}
