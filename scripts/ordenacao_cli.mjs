/**
 * Ponte Node para testar `utils/ordenacao.js` a partir do pytest (23/11/2026)
 * — mesmo padrão de ficha_lab_cli.mjs: roda a função REAL, sem runner de JS.
 *
 * Entrada (stdin, JSON): { "rows": [...], "col": "valor", "dir": "desc", "tipo": "num" }
 * Saída  (stdout, JSON): as linhas na ordem devolvida.
 */
import { ordenarLinhas } from '../web/frontend/src/utils/ordenacao.js'

let bruto = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', p => { bruto += p })
process.stdin.on('end', () => {
  const { rows = [], col = null, dir = 'asc', tipo = 'texto' } = JSON.parse(bruto || '{}')
  process.stdout.write(JSON.stringify(ordenarLinhas(rows, col, dir, tipo)))
})
