/**
 * Ponte Node para testar `moleculaPreco.js` a partir do pytest (mesmo padrão
 * de scripts/ficha_lab_cli.mjs).
 * Entrada (stdin, JSON): { "pontos": [...], "fator": 10 }
 * Saída  (stdout, JSON): o resultado de agruparPrecos.
 */
import { agruparPrecos } from '../web/frontend/src/utils/moleculaPreco.js'

let bruto = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', p => { bruto += p })
process.stdin.on('end', () => {
  const { pontos = [], fator = 10 } = JSON.parse(bruto || '{}')
  process.stdout.write(JSON.stringify(agruparPrecos(pontos, fator)))
})
