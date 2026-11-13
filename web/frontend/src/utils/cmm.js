/**
 * Cálculo da linha da aba CMM: consumo que vale, estoque, dias de estoque e
 * previsão de compra. ESM puro (sem React) para o pytest rodar a função REAL
 * via Node — tests/test_cmm_estoque_tela.py + scripts/cmm_cli.mjs.
 *
 * CRIADO em 11/11/2026 (pedido do Luiz: "o CMM e os estoques não batem").
 * Antes isto era o `calcRow` dentro de CmmPage.jsx, e (medido no dado real):
 *   - EST. CAL. partia só da ÚLTIMA compra: a sobra das compras anteriores
 *     sumia (1.286 grupos, 1,16 milhão de unidades) e a tela mandava COMPRAR
 *     em ~350 itens que ainda tinham estoque. Agora é SALDO CORRIDO: soma
 *     todas as compras, desconta devoluções e abate o consumo dia a dia.
 *   - DIAS EST. ficava em branco: sem "última compra" casada (174 contratos
 *     vigentes) ou porque o zero era escondido na formatação.
 *   - Estoque informado pela secretaria só decaía: compra feita DEPOIS da
 *     data informada não entrava.
 *   - Só havia o consumo por contrato. Agora o usuário escolhe a BASE:
 *     'contrato' (só as compras daquele contrato — ex.: separar o JUDICIAL da
 *     Assistência Farmacêutica) ou 'cliente' (todos os contratos do cliente).
 *
 * Prioridades (decisão do Luiz): consumo manual (CMM_OVERRIDE) vence o
 * calculado; estoque informado (ESTOQUE_SECRETARIA + data) vence o calculado.
 */

export const DIAS_MES = 30.44
export const MAX_DIAS_ESTOQUE = 3650
/** Igual a METODO_UNICA de services/cmm_consumo.py (travado em test_cmm_estoque_tela). */
export const METODO_SEM_INTERVALO = 'DESDE A 1ª COMPRA'
const DIA_MS = 86400000

export function parseNum(v) {
  if (v === '' || v == null) return null
  if (typeof v === 'number') return isNaN(v) ? null : v
  const s = String(v).trim()
  if (s.includes(',')) {
    const n = parseFloat(s.replace(/\./g, '').replace(',', '.'))
    return isNaN(n) ? null : n
  }
  const n = parseFloat(s.replace(/[^\d.-]/g, ''))
  return isNaN(n) ? null : n
}

/** 'YYYY-MM-DD...' ou 'DD/MM/YYYY' -> meia-noite LOCAL (nunca UTC — ver test_frontend_fuso). */
function diaLocal(val) {
  if (val == null || val === '') return null
  if (val instanceof Date) return new Date(val.getFullYear(), val.getMonth(), val.getDate())
  const s = String(val).trim()
  let m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s)
  if (m) return new Date(+m[1], +m[2] - 1, +m[3])
  m = /^(\d{2})\/(\d{2})\/(\d{4})/.exec(s)
  if (m) return new Date(+m[3], +m[2] - 1, +m[1])
  return null
}

/** Dias inteiros entre duas meias-noites locais (arredonda: horário de verão). */
function diasEntre(a, b) {
  return Math.round((b.getTime() - a.getTime()) / DIA_MS)
}

function listaCompras(v) {
  if (!Array.isArray(v)) return []
  const out = []
  for (const item of v) {
    if (!Array.isArray(item)) continue
    const d = diaLocal(item[0]), q = parseNum(item[1])
    if (d && q) out.push([d, q])
  }
  return out.sort((x, y) => x[0] - y[0])
}

/**
 * Saldo corrido: parte de `inicial` em `desde` (ou de zero), soma cada compra,
 * desconta devolução (qtd negativa) e abate `consMes` por dia. Nunca negativo.
 * Só entram os eventos DEPOIS de `desde` e até `agora`.
 */
export function saldoCorrido(compras, consMes, agora, inicial = 0, desde = null) {
  const porDia = (consMes > 0 ? consMes : 0) / DIAS_MES
  let est = inicial, ant = desde
  for (const [d, q] of compras) {
    if (d > agora) break
    if (desde && d <= desde) continue
    if (ant) est = Math.max(0, est - porDia * diasEntre(ant, d))
    est = Math.max(0, est + q)
    ant = d
  }
  if (ant) est = Math.max(0, est - porDia * Math.max(0, diasEntre(ant, agora)))
  return est
}

/** De onde vem o consumo e o histórico desta linha, conforme a base escolhida. */
function fonte(row, base) {
  if (row._IS_POR_PRODUTO) {
    return { cmm: parseNum(row._CONS_MES_MAT), metodo: row._CMM_METODO || '',
             compras: listaCompras(row._COMPRAS), n: parseNum(row._CMM_MESES),
             total: parseNum(row._CMM_TOTAL), origem: 'cliente' }
  }
  if ('_CMM_CONTRATO' in row || '_CMM_CLIENTE' in row) {
    const de = B => ({
      cmm: parseNum(row['_CMM_' + B]), metodo: row['_CMM_' + B + '_METODO'] || '',
      compras: listaCompras(row['_COMPRAS_' + B]), n: parseNum(row['_CMM_' + B + '_N']),
      total: parseNum(row['_CMM_' + B + '_TOTAL']), origem: B.toLowerCase(),
    })
    const ct = de('CONTRATO'), cli = de('CLIENTE')
    const tem = f => f.cmm != null || f.compras.length > 0
    // Se a base escolhida não tem compra nenhuma, mostra a outra (e diz qual).
    if (base === 'cliente') return tem(cli) ? cli : ct
    return tem(ct) ? ct : cli
  }
  // Resposta antiga (cache velho), sem as bases: consumo antigo + última compra.
  const d = diaLocal(row._ULT_COMPRA_DATA), q = parseNum(row._ULT_COMPRA_QTD)
  return { cmm: parseNum(row._CONS_MES_MAT), metodo: row._CMM_METODO || '',
           compras: d && q ? [[d, q]] : [], n: null, total: null, origem: 'antiga' }
}

function isoLocal(d) {
  const p = n => String(n).padStart(2, '0')
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate())
}

export function calcRow(row, opts = {}) {
  const base  = opts.base === 'cliente' ? 'cliente' : 'contrato'
  const agora = diaLocal(opts.agora) || diaLocal(new Date())
  const f     = fonte(row, base)

  const manual  = parseNum(row.CMM_OVERRIDE)
  const consMes = (manual != null && manual > 0) ? manual : (f.cmm ?? 0)
  const metodo  = (manual != null && manual > 0) ? 'MANUAL' : f.metodo

  // ── EST. CAL.: saldo corrido de TODAS as compras da base ────────────────────
  // Com uma compra só o consumo calculado É "total ÷ tempo desde a compra":
  // abater esse consumo do próprio total dá ZERO sempre, por construção — a
  // tela mandaria COMPRAR em todo contrato de compra única. Um ponto só não
  // mede consumo e estoque ao mesmo tempo: sem consumo manual, o estoque
  // calculado fica em branco (o informado pela secretaria continua valendo).
  const umPontoSo = metodo === METODO_SEM_INTERVALO
  const estCal = f.compras.length && !umPontoSo ? saldoCorrido(f.compras, consMes, agora) : null

  // ── EST. SEC.: o que a secretaria informou, na data informada ───────────────
  // A coluna mostra o valor bruto. Para a conta, parte dele na data informada,
  // abate o consumo e SOMA as compras feitas depois daquela data.
  const estSecRaw = parseNum(row.ESTOQUE_SECRETARIA)
  const secData   = diaLocal(row.ESTOQUE_SECRETARIA_DATA)
  let estSecCalc = null
  if (estSecRaw != null) {
    estSecCalc = secData ? saldoCorrido(f.compras, consMes, agora, estSecRaw, secData) : estSecRaw
  }

  // Prioridade: informado pela secretaria › calculado.
  const estBase = estSecCalc != null ? estSecCalc : estCal

  // 0 é resposta (acabou), null é "não dá para calcular" (sem consumo/estoque).
  let diasEstoque = null
  if (consMes > 0 && estBase != null) {
    diasEstoque = Math.min((estBase / consMes) * DIAS_MES, MAX_DIAS_ESTOQUE)
  }

  // Consolidado: mês em que o estoque acaba. Por contrato: avisa COMPRAR quando
  // faltam ≤45 dias (prazo de compra) e mostra o mês de comprar.
  const isPorProduto = !!row._IS_POR_PRODUTO
  let prevCompra = 'N/A'
  if (diasEstoque != null) {
    if (diasEstoque <= 0) prevCompra = 'COMPRAR'
    else if (diasEstoque >= MAX_DIAS_ESTOQUE) prevCompra = '> 10 anos'
    else if (!isPorProduto && diasEstoque <= 45) prevCompra = 'COMPRAR'
    else {
      const d = new Date(agora.getTime() + (diasEstoque - (isPorProduto ? 0 : 45)) * DIA_MS)
      prevCompra = String(d.getMonth() + 1).padStart(2, '0') + '/' + d.getFullYear()
    }
  }

  // Quantidade prevista da próxima compra: 6 meses de consumo.
  const prevCompraQtd = consMes > 0 ? consMes * 6 : null

  const out = {
    _CONS_MES_CALC:   consMes,
    _CMM_AUTO:        f.cmm,          // o calculado, mesmo quando o manual vence
    _CMM_METODO_CALC: metodo,
    _CMM_ORIGEM:      f.origem,       // 'contrato' | 'cliente' | 'antiga'
    _CMM_N_CALC:      f.n,
    _CMM_TOTAL_CALC:  f.total,
    _EST_SEC_VIVO:    estSecRaw,
    _EST_CAL:         estCal,
    _EST_BASE:        estBase,
    _DIAS_ESTOQUE:    diasEstoque,
    _PREV_COMPRA:     prevCompra,
    _PREV_COMPRA_QTD: prevCompraQtd,
  }
  // Última compra e total acompanham a base escolhida (Por Contrato).
  if (!isPorProduto && f.origem !== 'antiga') {
    const pos = f.compras.filter(c => c[1] > 0)
    const ult = pos.length ? pos[pos.length - 1] : null
    out._ULT_COMPRA_QTD  = ult ? ult[1] : null
    out._ULT_COMPRA_DATA = ult ? isoLocal(ult[0]) : null
    out._TOTAL_HISTORICO = f.compras.length ? f.compras.reduce((s, c) => s + c[1], 0) : null
  }
  return out
}
