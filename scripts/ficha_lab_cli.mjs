/**
 * Ponte Node para testar `fichaLab.js` a partir do pytest.
 *
 * O projeto não tem runner de JS (nem vitest nem jest em package.json) e
 * instalar um por causa de uma função seria uma decisão maior que a feature.
 * Node já está na máquina, `fichaLab.js` é ESM puro sem React — então o teste
 * de Python roda a função DE VERDADE por aqui, em vez de reimplementar a
 * lógica em Python e testar uma cópia (duas réguas divergindo é o erro
 * clássico da casa).
 *
 * Entrada  (stdin, JSON):  { "linhas": [ {...}, ... ], "opts": {...} }
 * Saída   (stdout, JSON):  [ "ficha 1", "ficha 2", ... ]
 */
import { montarFichaLab } from '../web/frontend/src/utils/fichaLab.js'

let bruto = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', p => { bruto += p })
process.stdin.on('end', () => {
  const { linhas = [], opts = {} } = JSON.parse(bruto || '{}')
  process.stdout.write(JSON.stringify(linhas.map(l => montarFichaLab(l, opts))))
})
