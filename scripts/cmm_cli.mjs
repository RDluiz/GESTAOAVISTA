/**
 * Ponte Node para testar `utils/cmm.js` a partir do pytest (mesmo modelo de
 * ficha_lab_cli.mjs: roda a função REAL da tela, não uma cópia em Python).
 *
 * Entrada (stdin, JSON):  { "linhas": [ {...}, ... ], "opts": { base, agora } }
 * Saída  (stdout, JSON):  [ calcRow(linha, opts), ... ]
 */
import { calcRow } from '../web/frontend/src/utils/cmm.js'

let bruto = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', p => { bruto += p })
process.stdin.on('end', () => {
  const { linhas = [], opts = {} } = JSON.parse(bruto || '{}')
  process.stdout.write(JSON.stringify(linhas.map(l => calcRow(l, opts))))
})
