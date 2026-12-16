/**
 * Relatório em PDF da ficha da molécula (pedido do Luiz, 10/11/2026).
 *
 * Mesmo mecanismo do PDF do Dash Vendas (exportarComparativoPDF): monta um
 * HTML de impressão, abre numa janela e chama o "Salvar como PDF" do
 * navegador. Nenhuma biblioteca nova — o sistema continua leve.
 *
 * O PDF mostra EXATAMENTE o que está na tela: recebe os blocos já filtrados
 * pela página (consultor, estados, esfera, período, marca, apresentação,
 * fornecedor, órgão). Os filtros ativos saem na capa.
 *
 * `montarHtmlFichaPdf` é pura (sem DOM) — tests/test_molecula_ficha.py roda
 * esta função no Node (scripts/molecula_pdf_cli.mjs) e confere conteúdo e
 * escape de texto.
 */

const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
const brl = v => (v === null || v === undefined || v === '' || Number.isNaN(Number(v)))
  ? '—'
  : 'R$ ' + Number(v).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const qtd = v => (v === null || v === undefined || v === '') ? '—' : Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 2 })
const dataBR = s => (s && String(s).length >= 10 ? `<span class="nw">${String(s).slice(8, 10)}/${String(s).slice(5, 7)}/${String(s).slice(0, 4)}</span>` : '—')
// Nome curto da origem: a coluna é estreita e o nome longo quebrava letra a letra.
const origemCurta = o => {
  const t = String(o || '')
  if (/compras\.gov/i.test(t)) return 'Compras.gov'
  if (/licitacon/i.test(t)) return 'TCE-RS'
  if (/comprasnet se/i.test(t)) return 'ComprasNet SE'
  return t
}
const pct = v => (v === null || v === undefined) ? '' : `${v > 0 ? '+' : ''}${String(v).replace('.', ',')}%`
const ESFERA = { E: 'Estadual', M: 'Municipal', F: 'Federal', X: 'Não identificada' }

const faixa = e => (e && e.n
  ? `${brl(e.mediana)} <span class="soft">(${brl(e.min)} – ${brl(e.max)} · ${e.n})</span>`
  : '<span class="soft">—</span>')

/** Tabela genérica: cols = [{ t: título, v: linha => html já escapado, num?: bool, w?: '20%' }]. */
function tabela(linhas, cols, limite) {
  if (!linhas || !linhas.length) return '<p class="vazio">Nada a mostrar com os filtros escolhidos.</p>'
  const corte = limite && linhas.length > limite ? linhas.slice(0, limite) : linhas
  const head = cols.map(c => `<th${c.num ? ' class="num"' : ''}${c.w ? ` style="width:${c.w}"` : ''}>${esc(c.t)}</th>`).join('')
  const body = corte.map(l => `<tr>${cols.map(c => `<td${c.num ? ' class="num"' : ''}>${c.v(l)}</td>`).join('')}</tr>`).join('')
  const resto = corte.length < linhas.length
    ? `<p class="vazio">Mostrando ${corte.length} de ${linhas.length}. A lista completa sai no botão CSV da tela.</p>` : ''
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>${resto}`
}

const secao = (n, titulo, como, corpo) => `
<section class="secao">
  <h2><span class="sec-n">${n}</span> ${esc(titulo)}</h2>
  ${como ? `<p class="como">${esc(como)}</p>` : ''}
  ${corpo}
</section>`

/**
 * dados = {
 *   molecula, gerado_em, corte_nossos, corte_externos, filtros: [texto],
 *   cards: { marcasVendidas: [], ufs, contratado, faturado, laboratorios, marcasCatalogo, concorrentes, marcasConc: [], preco },
 *   ufs, catalogo, laboratorios, fornecedores, compras, empenhos, precos: { apresentacoes, incertos, fora_da_curva },
 *   editais, plano, avisos: [], fontesIndisponiveis: [], excluidasIrmas
 * }
 */
export function montarHtmlFichaPdf(d) {
  const c = d.cards || {}
  const p = c.preco
  const chips = (d.filtros || []).length
    ? d.filtros.map(f => `<span class="chip">${esc(f)}</span>`).join('')
    : '<span class="chip neutro">sem filtros — visão completa</span>'

  const kpis = [
    ['Marcas que vendemos', String((c.marcasVendidas || []).length), (c.marcasVendidas || []).join(', ') || '—'],
    ['UFs onde vendemos', String(c.ufs ?? 0), `contrato ou empenho desde ${dataBR(d.corte_nossos)}`],
    ['Contratado', brl(c.contratado), `faturado ${brl(c.faturado)}`],
    ['Laboratórios', String(c.laboratorios ?? 0), `${c.marcasCatalogo ?? 0} marcas no catálogo`],
    ['Concorrentes', String(c.concorrentes ?? 0), (c.marcasConc || []).join(', ') || 'mesmas marcas que as nossas'],
    [p ? `Preço ${p.rotulo}` : 'Preço', p ? brl(p.nosso) : '—',
      p ? `concorrente ${brl(p.concorrente)}${p.diferenca_pct !== null && p.diferenca_pct !== undefined ? ` · nosso ${pct(p.diferenca_pct)}` : ''}` : 'sem preço comparável'],
  ].map(([r, v, s]) => `<div class="kpi"><div class="kpi-rot">${esc(r)}</div><div class="kpi-val">${esc(v)}</div><div class="kpi-sub">${esc(s)}</div></div>`).join('')

  const avisos = [...(d.avisos || []), ...(d.fontesIndisponiveis || []).map(f => `Fonte sem dado nesta consulta (não quer dizer que não existe compra): ${f}`)]

  // 2. onde vendemos
  const ufs = tabela(d.ufs, [
    { t: 'UF', v: u => `<b>${esc(u.uf)}</b>`, w: '5%' },
    { t: 'Marca atual', v: u => `<b>${esc(u.marca_atual)}</b>`, w: '12%' },
    { t: 'Laboratório', v: u => esc(u.laboratorio_atual), w: '11%' },
    { t: 'Desde', v: u => `${dataBR(u.data_atual)} <span class="soft">${esc(u.fonte_atual)}</span>`, w: '12%' },
    { t: 'Órgão', v: u => esc(u.orgao_atual), w: '24%' },
    { t: 'Outras marcas', v: u => esc((u.outras_marcas || []).join(', ')) || '<span class="soft">—</span>', w: '14%' },
    { t: 'Contratado', v: u => brl(u.vl), num: true, w: '11%' },
    { t: 'Faturado', v: u => brl(u.fat), num: true, w: '11%' },
  ])
  const orgaos = (d.ufs || []).flatMap(u => (u.orgaos || []).map(o => ({ ...o, uf: u.uf })))
  const tabOrgaos = tabela(orgaos, [
    { t: 'UF', v: o => esc(o.uf), w: '5%' },
    { t: 'Órgão', v: o => `${esc(o.orgao)} <span class="soft">${esc(ESFERA[o.esfera] || '')}</span>`, w: '45%' },
    { t: 'Marca atual', v: o => `<b>${esc(o.marca_atual)}</b>`, w: '14%' },
    { t: 'Desde', v: o => `${dataBR(o.data)} <span class="soft">${esc(o.fonte)}</span>`, w: '16%' },
    { t: 'Outras', v: o => esc((o.marcas || []).filter(m => m !== o.marca_atual).join(', ')) || '<span class="soft">—</span>', w: '20%' },
  ], 60)

  // 3. preço
  const pr = d.precos || { apresentacoes: [] }
  const precos = pr.apresentacoes && pr.apresentacoes.length
    ? pr.apresentacoes.map(a => `
      <h3>${esc(a.rotulo)} — nosso ${faixa(a.nosso)} · concorrente ${faixa(a.concorrente)}
        ${a.diferenca_pct !== null && a.diferenca_pct !== undefined ? `<span class="${a.diferenca_pct > 0 ? 'neg' : 'pos'}">nosso ${pct(a.diferenca_pct)}</span>` : ''}</h3>
      <div class="duas">
        <div>${tabela(a.por_marca, [
          { t: 'Marca', v: m => (m.marca === 'NÃO INFORMADA' ? '<span class="soft">não informada</span>' : `<b>${esc(m.marca)}</b>`), w: '30%' },
          { t: 'Nosso', v: m => faixa(m.nosso), w: '35%' },
          { t: 'Concorrente', v: m => faixa(m.concorrente), w: '35%' },
        ])}</div>
        <div>${tabela(a.por_uf, [
          { t: 'UF', v: u => `<b>${esc(u.uf)}</b>`, w: '12%' },
          { t: 'Nosso', v: u => faixa(u.nosso), w: '44%' },
          { t: 'Concorrente', v: u => faixa(u.concorrente), w: '44%' },
        ])}</div>
      </div>`).join('')
    : '<p class="vazio">Sem preço com apresentação identificável para os filtros escolhidos.</p>'

  // 4. concorrência
  const forn = tabela(d.fornecedores, [
    { t: 'Fornecedor', v: g => `<b>${esc(g.fornecedor)}</b>`, w: '30%' },
    { t: 'Marcas', v: g => esc((g.marcas || []).join(', ')) || '<span class="soft">não informada</span>', w: '18%' },
    { t: 'Laboratórios', v: g => esc((g.labs || g.laboratorios || []).join(', ')) || '<span class="soft">—</span>', w: '16%' },
    { t: 'UFs', v: g => esc((g.ufs || []).join(', ')), w: '20%' },
    { t: 'Vitórias', v: g => String(g.vitorias), num: true, w: '7%' },
    { t: 'Última', v: g => dataBR(g.ultima), w: '9%' },
  ], 25)
  const compras = tabela(d.compras, [
    { t: 'Data', v: r => dataBR(r.data), w: '9%' },
    { t: 'UF', v: r => esc(r.uf), w: '4%' },
    { t: 'Órgão', v: r => esc(r.orgao), w: '22%' },
    { t: 'Fornecedor', v: r => (r.nosso ? '<b>Oncoprod</b>' : esc(r.fornecedor)), w: '19%' },
    { t: 'Marca', v: r => esc(r.marca || (r.marca_informada || '').slice(0, 28)) || '<span class="soft">—</span>', w: '11%' },
    { t: 'Qtd', v: r => qtd(r.quantidade), num: true, w: '7%' },
    { t: 'Preço un.', v: r => brl(r.preco), num: true, w: '10%' },
    { t: 'Apres.', v: r => (r.mg ? `<span class="nw">${esc(r.mg)} mg</span>` : '<span class="soft">?</span>'), w: '7%' },
    { t: 'Origem', v: r => `<span class="soft">${esc(origemCurta(r.origem))}</span>`, w: '11%' },
  ], 40)
  const ct = d.contratadoTotal
  const contratado = ct && (ct.ufs || []).length ? `<h3>Valor total contratado do item (todos os fornecedores)</h3>${tabela(ct.ufs, [
    { t: 'UF', v: u => esc(u.uf), w: '6%' },
    { t: 'Total contratado', v: u => brl(u.valor) + (u.valor_possivel_repeticao > 0 ? ' ⚠' : ''), num: true, w: '14%' },
    { t: 'Pregão / licitação', v: u => brl(u.valor_licitacao) + (u.valor_ata > 0 ? `<br><span class="soft">${brl(u.valor_ata)} em ata (teto)</span>` : ''), num: true, w: '15%' },
    { t: 'Dispensa / inexigibilidade', v: u => brl(u.valor_direta) + (u.itens_direta > 0 ? `<br><span class="soft">${u.itens_direta} item(ns)</span>` : ''), num: true, w: '15%' },
    { t: 'Contratos', v: u => brl(u.valor_contrato), num: true, w: '10%' },
    { t: 'Oncoprod', v: u => brl(u.valor_nosso) + (((d.contratoNosso || {})[u.uf] || 0) > 0 ? `<br><span class="soft">contrato nosso ${brl(d.contratoNosso[u.uf])}</span>` : ''), num: true, w: '14%' },
    { t: 'Empenhado (estado)', v: u => brl(u.empenhado), num: true, w: '14%' },
    { t: 'Outros fornecedores', v: u => brl(u.valor_outros), num: true, w: '12%' },
  ], 20)}<p class="soft">Quantidade × preço homologado. Dispensa e inexigibilidade ficam separadas do pregão. O empenhado do estado e o contrato nosso são informativos e ficam fora do total (podem ser a mesma compra de um item já somado). Ata de registro de preço é o teto, não o gasto. A mesma compra em duas fontes (provada por idCompra + item + fornecedor) conta uma vez${ct.repetidas_removidas && ct.repetidas_removidas.itens > 0 ? `: ${ct.repetidas_removidas.itens} item(ns) repetido(s), ${brl(ct.repetidas_removidas.valor)}, ficaram de fora` : ''}. ⚠ = mesma quantidade em compras diferentes, não provada como repetição: conferir.</p>` : ''
  const empenhos = (d.empenhos || []).length ? `<h3>Empenhos dos estados (quem recebeu; sem preço unitário)</h3>${tabela(d.empenhos, [
    { t: 'UF', v: g => esc(g.uf), w: '5%' },
    { t: 'Fornecedor', v: g => (g.nosso ? '<b>Oncoprod</b>' : esc(g.fornecedor))
        + (g.selo ? ` <span class="soft">[${g.selo === 'confirmado' ? 'confirmado' : g.selo === 'estimado' ? 'estimado' : 'não atribuído'}]</span>` : '')
        + (g.nao_atribuido > 0 ? `<br><span class="soft">+ ${brl(g.nao_atribuido)} em ${g.nao_atribuido_empenhos} empenho(s) do mesmo processo sem molécula no texto (não somado)</span>` : ''), w: '29%' },
    { t: 'Empenhos', v: g => String(g.empenhos), num: true, w: '8%' },
    { t: 'Anuladas', v: g => (g.anulacoes ? String(g.anulacoes) : '—'), num: true, w: '8%' },
    { t: 'Valor líquido', v: g => brl(g.valor) + (g.rateado ? ' ≈' : ''), num: true, w: '14%' },
    { t: 'Pago', v: g => brl(g.pago) + (g.pago_acima ? '<br><span class="soft">⚠ pago acima do empenhado</span>' : ''), num: true, w: '13%' },
    { t: 'Último', v: g => dataBR(g.ultima), w: '9%' },
    { t: 'Marca', v: g => esc((g.marcas || []).join(', ')) || '<span class="soft">—</span>', w: '14%' },
  ], 20)}` : ''

  // 5/6. marcas e laboratórios
  const marcas = tabela(d.catalogo, [
    { t: 'Marca', v: m => `<b>${esc(m.marca)}</b>${m.colunas_trocadas ? ' <span class="soft">(colunas trocadas no catálogo)</span>' : ''}`, w: '20%' },
    { t: 'Laboratório', v: m => esc(m.laboratorio), w: '28%' },
    { t: 'Apresentação', v: m => esc(m.apresentacao), w: '32%' },
    { t: 'Catálogo', v: m => esc(m.status), w: '10%' },
    { t: 'Vendemos', v: m => (m.vendemos ? '<b>sim</b>' : '<span class="soft">—</span>'), w: '10%' },
  ])
  const labs = tabela(d.laboratorios, [
    { t: 'Laboratório', v: l => `<b>${esc(l.laboratorio)}</b>${(l.industria_reserva || []).length ? ` <span class="soft">(na reserva: ${esc(l.industria_reserva.join(', '))})</span>` : ''}${l.vendemos ? '' : ' <span class="soft">· só no catálogo</span>'}`, w: '30%' },
    { t: 'Marcas', v: l => esc((l.marcas || []).join(', ')), w: '16%' },
    { t: 'UFs', v: l => esc((l.ufs || []).join(', ')) || '<span class="soft">—</span>', w: '22%' },
    { t: 'Contratos', v: l => String(l.contratos || '—'), num: true, w: '8%' },
    { t: 'Contratado', v: l => (l.vl_contratado ? brl(l.vl_contratado) : '—'), num: true, w: '12%' },
    { t: 'Faturado', v: l => (l.vl_faturado ? brl(l.vl_faturado) : '—'), num: true, w: '12%' },
  ])

  // 7. próximas compras
  const editais = tabela(d.editais, [
    { t: 'Publicado', v: e => dataBR(e.publicado), w: '10%' },
    { t: 'Encerra', v: e => dataBR(e.encerramento), w: '10%' },
    { t: 'UF', v: e => esc(e.uf), w: '5%' },
    { t: 'Órgão', v: e => `${esc(e.orgao)}${e.municipio ? ` <span class="soft">· ${esc(e.municipio)}</span>` : ''}`, w: '45%' },
    { t: 'Modalidade', v: e => esc(e.modalidade), w: '16%' },
    { t: 'Estimado', v: e => (e.valor_estimado ? brl(e.valor_estimado) : '—'), num: true, w: '14%' },
  ], 30)
  const plano = tabela(d.plano, [
    { t: 'Quando', v: x => dataBR(x.data_desejada), w: '10%' },
    { t: 'UF', v: x => esc(x.uf), w: '5%' },
    { t: 'Órgão', v: x => `${esc(x.orgao)}${x.unidade ? ` <span class="soft">· ${esc(x.unidade)}</span>` : ''}`, w: '45%' },
    { t: 'Apres.', v: x => esc(x.rotulo || '?'), w: '8%' },
    { t: 'Qtd', v: x => qtd(x.quantidade), num: true, w: '10%' },
    { t: 'Valor un. est.', v: x => brl(x.valor_unitario), num: true, w: '14%' },
    { t: '', v: x => (x.acao_judicial ? '<span class="soft">judicial</span>' : ''), w: '8%' },
  ], 30)

  return `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<title>Ficha da molécula — ${esc(d.molecula)}</title>
<style>
  @page { size: A4 portrait; margin: 14mm 12mm; }
  * { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10px; color: #1f2937; margin: 0; }
  .capa { border-bottom: 2px solid #1e3a5f; padding-bottom: 8px; margin-bottom: 10px; }
  .capa h1 { font-size: 19px; color: #1e3a5f; margin: 0 0 3px; letter-spacing: -.2px; }
  .capa .sub { font-size: 12px; color: #374151; font-weight: 600; }
  .capa .meta { font-size: 9px; color: #6b7280; margin-top: 6px; }
  .chip { display: inline-block; background: #eef2f7; color: #1e3a5f; border: 1px solid #d7e0ea;
          border-radius: 10px; padding: 2px 8px; font-size: 9px; font-weight: 600; margin: 0 4px 4px 0; }
  .chip.neutro { background: #f8fafc; color: #64748b; border-color: #e5e7eb; font-weight: 500; }
  .kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin: 8px 0 10px; }
  .kpi { border: 1px solid #e5e7eb; border-radius: 6px; padding: 6px 8px; break-inside: avoid; }
  .kpi-rot { font-size: 8px; color: #6b7280; text-transform: uppercase; letter-spacing: .4px; font-weight: 700; }
  .kpi-val { font-size: 15px; font-weight: 700; color: #1e3a5f; margin-top: 2px; }
  .kpi-sub { font-size: 8px; color: #6b7280; margin-top: 1px; }
  .avisos { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; border-radius: 6px; padding: 6px 9px; font-size: 9px; margin-bottom: 10px; }
  .avisos li { margin: 1px 0; }
  .secao { margin-bottom: 12px; }
  h2 { font-size: 12px; color: #1e3a5f; margin: 0 0 4px; padding-bottom: 4px; border-bottom: 1px solid #d7e0ea; break-after: avoid; }
  .sec-n { background: #1e3a5f; color: #fff; border-radius: 4px; font-size: 9px; padding: 1px 6px; font-weight: 700; }
  .como { font-size: 9px; color: #64748b; margin: 0 0 7px; font-style: italic; }
  h3 { font-size: 9.5px; color: #374151; margin: 8px 0 3px; font-weight: 700; break-after: avoid; }
  table { border-collapse: collapse; width: 100%; margin-bottom: 4px; table-layout: fixed; }
  thead { display: table-header-group; }
  tr { break-inside: avoid; }
  th { background: #1e3a5f; color: #fff; padding: 4px 6px; text-align: left; font-size: 8.5px; font-weight: 600; }
  td { padding: 3px 6px; border-bottom: 1px solid #eceff3; font-size: 8.5px; vertical-align: top; word-wrap: break-word; }
  th.num, td.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .soft { color: #6b7280; font-weight: 400; }
  .nw { white-space: nowrap; }
  .pos { color: #047857; font-weight: 600; }
  .neg { color: #b91c1c; font-weight: 600; }
  .vazio { font-size: 9px; color: #9ca3af; font-style: italic; margin: 2px 0 6px; }
  .duas { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .notas { border-top: 1px solid #d7e0ea; padding-top: 7px; font-size: 8.5px; color: #4b5563; line-height: 1.55; }
  .interno { background: #b91c1c; color: #fff; font-weight: 700; font-size: 9px; letter-spacing: .5px;
             text-align: center; padding: 3px 0; border-radius: 3px; margin-bottom: 8px; }
</style></head><body>

<div class="interno">USO INTERNO — não compartilhar com parceiros ou laboratórios</div>
<div class="capa">
  <h1>Ficha da molécula — ${esc(d.molecula)}</h1>
  <div class="sub">Marcas, onde vendemos, concorrência, preço e próximas compras</div>
  <div class="meta">Gerado em ${esc(d.gerado_em)} · nossos dados desde ${dataBR(d.corte_nossos)} · compras públicas desde ${dataBR(d.corte_externos)}</div>
  <div style="margin-top:6px">${chips}</div>
</div>

<div class="kpis">${kpis}</div>
${avisos.length ? `<div class="avisos"><ul style="margin:0;padding-left:14px">${avisos.map(a => `<li>${esc(a)}</li>`).join('')}</ul></div>` : ''}

${secao('1', 'Onde vendemos', 'Marca atual = a do evento mais recente da UF (contrato assinado ou empenho cadastrado).', ufs)}
${secao('2', 'Por órgão', 'Cada órgão com a marca do seu evento mais recente.', tabOrgaos)}
${secao('3', 'Preço: nosso x concorrente', 'Mediana (mínimo – máximo · nº de preços) por apresentação, por marca e por UF.', precos +
  `<p class="como">Fora da comparação: ${esc(pr.incertos ?? 0)} preços sem apresentação identificável e ${esc(pr.fora_da_curva ?? 0)} fora da curva (mais de 10x acima ou abaixo da mediana).</p>`)}
${secao('4', 'Concorrência', 'Quem vence as compras públicas e por quanto. Marca só quando a fonte informa.',
  `${contratado}<h3>Quem vence (por fornecedor)</h3>${forn}<h3>Compras, da mais nova para a mais antiga</h3>${compras}${empenhos}${d.excluidasIrmas ? `<p class="como">${esc(d.excluidasIrmas)} compras de molécula irmã (ex.: conjugados) ficaram de fora.</p>` : ''}`)}
${secao('5', 'Marcas', '', marcas)}
${secao('6', 'Laboratórios', 'Com quem trabalhamos a molécula, no período e escopo da consulta.', labs)}
${secao('7', 'Próximas compras', '', `<h3>Editais abertos (publicado mais novo primeiro)</h3>${editais}<h3>Plano anual de compras</h3>${plano}`)}

<div class="notas">
  <b>Como ler.</b> "Nossos dados" são contratos e empenhos da Oncoprod; "compras públicas" vêm dos portais estaduais, do Compras.gov.br e do PNCP.
  Preço sem apresentação identificável aparece nas listas mas não entra nas médias. Quando a fonte não informa a marca do concorrente, a ficha mostra "não informada" — não adivinha.
  Uma fonte sem dado não quer dizer que não houve compra.
</div>
</body></html>`
}

const CSS_BASE = `
  @page { size: A4 portrait; margin: 14mm 12mm; }
  * { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10px; color: #1f2937; margin: 0; }
  .capa { border-bottom: 2px solid #1e3a5f; padding-bottom: 8px; margin-bottom: 10px; }
  .capa h1 { font-size: 19px; color: #1e3a5f; margin: 0 0 3px; letter-spacing: -.2px; }
  .capa .sub { font-size: 12px; color: #374151; font-weight: 600; }
  .capa .meta { font-size: 9px; color: #6b7280; margin-top: 6px; }
  .chip { display: inline-block; background: #eef2f7; color: #1e3a5f; border: 1px solid #d7e0ea;
          border-radius: 10px; padding: 2px 8px; font-size: 9px; font-weight: 600; margin: 0 4px 4px 0; }
  .chip.neutro { background: #f8fafc; color: #64748b; border-color: #e5e7eb; font-weight: 500; }
  .kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin: 8px 0 10px; }
  .kpi { border: 1px solid #e5e7eb; border-radius: 6px; padding: 6px 8px; break-inside: avoid; }
  .kpi-rot { font-size: 8px; color: #6b7280; text-transform: uppercase; letter-spacing: .4px; font-weight: 700; }
  .kpi-val { font-size: 15px; font-weight: 700; color: #1e3a5f; margin-top: 2px; }
  .kpi-sub { font-size: 8px; color: #6b7280; margin-top: 1px; }
  .avisos { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; border-radius: 6px; padding: 6px 9px; font-size: 9px; margin-bottom: 10px; }
  .avisos li { margin: 1px 0; }
  .secao { margin-bottom: 12px; }
  h2 { font-size: 12px; color: #1e3a5f; margin: 0 0 4px; padding-bottom: 4px; border-bottom: 1px solid #d7e0ea; break-after: avoid; }
  .sec-n { background: #1e3a5f; color: #fff; border-radius: 4px; font-size: 9px; padding: 1px 6px; font-weight: 700; }
  .como { font-size: 9px; color: #64748b; margin: 0 0 7px; font-style: italic; }
  h3 { font-size: 9.5px; color: #374151; margin: 8px 0 3px; font-weight: 700; break-after: avoid; }
  table { border-collapse: collapse; width: 100%; margin-bottom: 4px; table-layout: fixed; }
  thead { display: table-header-group; }
  tr { break-inside: avoid; }
  th { background: #1e3a5f; color: #fff; padding: 4px 6px; text-align: left; font-size: 8.5px; font-weight: 600; }
  td { padding: 3px 6px; border-bottom: 1px solid #eceff3; font-size: 8.5px; vertical-align: top; word-wrap: break-word; }
  th.num, td.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .soft { color: #6b7280; font-weight: 400; }
  .nw { white-space: nowrap; }
  .pos { color: #047857; font-weight: 600; }
  .neg { color: #b91c1c; font-weight: 600; }
  .vazio { font-size: 9px; color: #9ca3af; font-style: italic; margin: 2px 0 6px; }
  .duas { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .notas { border-top: 1px solid #d7e0ea; padding-top: 7px; font-size: 8.5px; color: #4b5563; line-height: 1.55; }
  .interno { background: #b91c1c; color: #fff; font-weight: 700; font-size: 9px; letter-spacing: .5px;
             text-align: center; padding: 3px 0; border-radius: 3px; margin-bottom: 8px; }
`

const UF_NOME = { BR: 'União (nacional)' }
const ESFERAS_NOMES = [['E', 'estadual', 'estaduais'], ['M', 'municipal', 'municipais'], ['F', 'federal', 'federais'], ['X', 'não identificado', 'não identificados']]
const ESFERAS_TXT = o => ESFERAS_NOMES.filter(([k]) => o && o[k]).map(([k, um, varios]) => `${o[k]} ${o[k] > 1 ? varios : um}`).join(', ')

/**
 * PDF para o PARCEIRO (decisão do Luiz, 10/11/2026): panorama de mercado da
 * molécula, só com agregados de compras públicas (services/molecula_ficha.py::
 * panorama). NÃO leva: contratos, preços e clientes nossos, nomes de órgãos,
 * nomes de distribuidores, laboratórios parceiros, fontes/links (o método é
 * nosso — mesma regra de fichaLab.js) nem o filtro de consultor.
 *
 * p = { molecula, gerado_em, corte_externos, regiao: [UFs] | null, esferas: [rótulos] | null,
 *       panorama: {...}, marcasMercado: [nomes] }
 */
export function montarHtmlParceiroPdf(p) {
  const pan = p.panorama || {}
  const ufs = pan.ufs || []
  const marcas = pan.marcas || []
  const naoInf = marcas.find(m => m.marca === 'NÃO INFORMADA')
  const pctIdent = 100 - (naoInf ? naoInf.share : 0)
  const recorte = [
    p.regiao && p.regiao.length ? `Estados: ${p.regiao.join(', ')}` : 'Brasil',
    ...(p.esferas && p.esferas.length ? [`Esfera: ${p.esferas.join(', ')}`] : []),
    `Compras desde ${dataBR(p.corte_externos)}`,
  ]
  const pctTxt = v => `${Number(v || 0).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`
  const barra = v => `<div style="background:#e5e7eb;border-radius:3px;height:7px;width:100%"><div style="background:#1e3a5f;height:7px;border-radius:3px;width:${Math.max(0, Math.min(100, v))}%"></div></div>`
  const totalOrgaos = ufs.reduce((s, u) => s + Object.values(u.orgaos || {}).reduce((a, b) => a + b, 0), 0)

  const kpis = [
    ['Mercado público identificado', brl(pan.valor), `${(pan.com_preco || 0)} compras com preço · desde ${dataBR(p.corte_externos)}`],
    ['Unidades compradas', qtd(pan.unidades), 'todas as apresentações somadas'],
    ['Estados com compra', String(ufs.filter(u => u.uf !== 'BR').length), `${totalOrgaos} órgãos compradores`],
    ...(pan.precos || []).slice(0, 3).map(a => [`Preço médio ${a.rotulo}`, brl(a.mediana), `faixa ${brl(a.min)} – ${brl(a.max)} · ${a.n} compras`]),
  ].map(([r, v, s]) => `<div class="kpi"><div class="kpi-rot">${esc(r)}</div><div class="kpi-val">${esc(v)}</div><div class="kpi-sub">${esc(s)}</div></div>`).join('')

  const tabUfs = tabela(ufs, [
    { t: 'UF', v: u => `<b>${esc(UF_NOME[u.uf] || u.uf)}</b>`, w: '14%' },
    { t: 'Órgãos compradores', v: u => esc(ESFERAS_TXT(u.orgaos)) || '—', w: '34%' },
    { t: 'Compras', v: u => String(u.compras), num: true, w: '10%' },
    { t: 'Unidades', v: u => qtd(u.unidades), num: true, w: '14%' },
    { t: 'Valor', v: u => brl(u.valor), num: true, w: '16%' },
    { t: '% do valor', v: u => pctTxt(pan.valor ? u.valor / pan.valor * 100 : 0), num: true, w: '12%' },
  ])
  const tabMarcas = tabela(marcas, [
    { t: 'Marca', v: m => (m.marca === 'NÃO INFORMADA' ? '<span class="soft">marca não informada na compra</span>' : `<b>${esc(m.marca)}</b>`), w: '30%' },
    { t: 'Participação (R$)', v: m => barra(m.share), w: '30%' },
    { t: '%', v: m => pctTxt(m.share), num: true, w: '10%' },
    { t: 'Valor', v: m => brl(m.valor), num: true, w: '16%' },
    { t: 'Unidades', v: m => qtd(m.unidades), num: true, w: '14%' },
  ])
  const tabPrecos = tabela(pan.precos, [
    { t: 'Apresentação', v: a => `<b>${esc(a.rotulo)}</b>`, w: '22%' },
    { t: 'Preço médio (mediana)', v: a => brl(a.mediana), num: true, w: '22%' },
    { t: 'Menor', v: a => brl(a.min), num: true, w: '18%' },
    { t: 'Maior', v: a => brl(a.max), num: true, w: '18%' },
    { t: 'Compras', v: a => String(a.n), num: true, w: '20%' },
  ])
  const tabDemanda = tabela(pan.demanda, [
    { t: 'UF', v: d => `<b>${esc(UF_NOME[d.uf] || d.uf)}</b>`, w: '18%' },
    { t: 'Itens no plano anual', v: d => String(d.itens_plano), num: true, w: '18%' },
    { t: 'Unidades planejadas', v: d => qtd(d.unidades_plano), num: true, w: '20%' },
    { t: 'Valor estimado', v: d => brl(d.valor_plano), num: true, w: '24%' },
    { t: 'Disputas abertas', v: d => String(d.editais_abertos), num: true, w: '20%' },
  ])

  return `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<title>Panorama de mercado — ${esc(p.molecula)}</title>
<style>${CSS_BASE}</style></head><body>

<div class="capa">
  <h1>Panorama de mercado — ${esc(p.molecula)}</h1>
  <div class="sub">Compras públicas de medicamentos no Brasil · preparado pela Oncoprod</div>
  <div class="meta">Gerado em ${esc(p.gerado_em)}</div>
  <div style="margin-top:6px">${recorte.map(f => `<span class="chip">${esc(f)}</span>`).join('')}</div>
</div>

<div class="kpis">${kpis}</div>

${secao('1', 'Onde o mercado compra', 'Volume e valor das compras públicas por estado, com o número de órgãos compradores por esfera.', tabUfs)}
${secao('2', 'Participação das marcas', `Participação no valor comprado. A marca aparece em ${pctTxt(pctIdent)} do valor; no restante, a compra não informa a marca.`, tabMarcas)}
${secao('3', 'Preço praticado nas compras públicas', 'Mediana, menor e maior preço unitário por apresentação. Preços isolados muito fora da curva (mais de 10x a mediana) não entram.', tabPrecos)}
${secao('4', 'Demanda prevista', 'O que os órgãos públicos planejam comprar (plano anual de contratações) e disputas abertas no momento.', tabDemanda)}

<div class="notas">
  <b>Sobre os números.</b> Levantamento a partir de dados públicos de compras governamentais.
  Os valores representam o que foi possível identificar — são um piso do mercado, não o total.
  Unidades somam todas as apresentações; para comparar preços, use a tabela por apresentação.
</div>
</body></html>`
}

function abrirJanela(html) {
  const w = window.open('', '_blank', 'width=1100,height=900')
  if (!w) { alert('Permita pop-ups para gerar o PDF.'); return }
  w.document.write(html); w.document.close(); w.focus()
  setTimeout(() => w.print(), 500)
}

export function abrirParceiroPdf(dados) { abrirJanela(montarHtmlParceiroPdf(dados)) }

export function abrirFichaPdf(dados) { abrirJanela(montarHtmlFichaPdf(dados)) }
