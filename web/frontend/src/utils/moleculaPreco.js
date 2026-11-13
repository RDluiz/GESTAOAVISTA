/**
 * Preço nosso x concorrente por apresentação — a MESMA regra de
 * `comparar_precos` em services/molecula_ficha.py, para os filtros
 * instantâneos da aba Moléculas (marca, apresentação, fornecedor, órgão)
 * recalcularem as medianas sem nova consulta ao servidor.
 *
 * Duas réguas divergindo é o erro clássico da casa: por isso
 * tests/test_molecula_ficha.py roda ESTE arquivo no Node
 * (scripts/molecula_preco_cli.mjs) e compara com o Python.
 *
 * Regras: agrupa por mg; dentro do grupo, preço acima de `fator` x ou abaixo
 * de 1/`fator` da mediana é "fora da curva" e sai das estatísticas.
 */

export function mediana(valores) {
  const v = [...valores].sort((a, b) => a - b)
  const n = v.length
  if (!n) return null
  return n % 2 ? v[(n - 1) / 2] : (v[n / 2 - 1] + v[n / 2]) / 2
}

const r2 = x => Math.round(x * 100) / 100

export function estat(valores) {
  if (!valores.length) return { n: 0 }
  return { n: valores.length, min: r2(Math.min(...valores)), mediana: r2(mediana(valores)), max: r2(Math.max(...valores)) }
}

export function rotuloMg(mg) {
  if (mg === null || mg === undefined) return ''
  if (mg >= 1000 && mg % 1000 === 0) return `${mg / 1000} g`
  return `${Number.isInteger(mg) ? mg : r2(mg)} mg`
}

const NAO_INF = 'NÃO INFORMADA'

export function agruparPrecos(pontos, fator = 10) {
  const grupos = new Map()
  for (const p of pontos) {
    if (!grupos.has(p.mg)) grupos.set(p.mg, [])
    grupos.get(p.mg).push(p)
  }
  const apresentacoes = []
  let fora = 0
  for (const [mg, ps] of grupos) {
    const med = mediana(ps.map(p => p.preco))
    const bons = ps.filter(p => p.preco >= med / fator && p.preco <= med * fator)
    fora += ps.length - bons.length
    const nos = bons.filter(p => p.lado === 'nosso').map(p => p.preco)
    const con = bons.filter(p => p.lado === 'concorrente').map(p => p.preco)
    const porMarca = new Map()
    const porUf = new Map()
    for (const p of bons) {
      if (!porMarca.has(p.marca)) porMarca.set(p.marca, { marca: p.marca, nosso: [], concorrente: [] })
      porMarca.get(p.marca)[p.lado].push(p.preco)
      if (!porUf.has(p.uf)) porUf.set(p.uf, { uf: p.uf, nosso: [], concorrente: [] })
      porUf.get(p.uf)[p.lado].push(p.preco)
    }
    const dif = nos.length && con.length ? Math.round((mediana(nos) / mediana(con) - 1) * 1000) / 10 : null
    const marcas = [...porMarca.values()].map(m => ({ marca: m.marca, nosso: estat(m.nosso), concorrente: estat(m.concorrente) }))
    marcas.sort((a, b) => ((a.marca === NAO_INF) - (b.marca === NAO_INF))
      || ((b.nosso.n + b.concorrente.n) - (a.nosso.n + a.concorrente.n)))
    apresentacoes.push({
      mg, rotulo: rotuloMg(mg), nosso: estat(nos), concorrente: estat(con), diferenca_pct: dif,
      por_marca: marcas,
      por_uf: [...porUf.values()].map(u => ({ uf: u.uf, nosso: estat(u.nosso), concorrente: estat(u.concorrente) }))
        .sort((a, b) => (a.uf < b.uf ? -1 : a.uf > b.uf ? 1 : 0)),
      pontos: bons.length,
    })
  }
  apresentacoes.sort((a, b) => b.pontos - a.pontos)
  return { apresentacoes, fora_da_curva: fora }
}
