/**
 * Ponte Node para testar `moleculaPdf.js` a partir do pytest (mesmo padrão de
 * scripts/ficha_lab_cli.mjs). Entrada (stdin, JSON): os dados do relatório.
 * Saída (stdout): o HTML de impressão.
 */
import { montarHtmlFichaPdf } from '../web/frontend/src/utils/moleculaPdf.js'

let bruto = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', p => { bruto += p })
process.stdin.on('end', () => { process.stdout.write(montarHtmlFichaPdf(JSON.parse(bruto || '{}'))) })
