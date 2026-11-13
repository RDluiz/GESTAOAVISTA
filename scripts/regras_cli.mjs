/**
 * Ponte Node para testar `utils/regras.js` a partir do pytest (mesmo modelo
 * de ficha_lab_cli.mjs e cmm_cli.mjs: roda a função REAL da tela).
 *
 * Entrada (stdin, JSON):  { "regras": [...], "orgaos": [ {cnpj, orgao, unidade, uf}, ... ] }
 * Saída  (stdout, JSON):  [ { "texto": "...", "ids": [..] }, ... ]
 */
import { regrasDoOrgao, textoRegra, regraAvisa } from '../web/frontend/src/utils/regras.js'

let bruto = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', p => { bruto += p })
process.stdin.on('end', () => {
  const { regras = [], orgaos = [] } = JSON.parse(bruto || '{}')
  process.stdout.write(JSON.stringify({
    orgaos: orgaos.map(o => ({ texto: textoRegra(regras, o), ids: regrasDoOrgao(regras, o).map(r => r.id) })),
    avisa: regras.map(regraAvisa),
  }))
})
