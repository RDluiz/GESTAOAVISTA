import api from './client'

/** Há versão nova do sistema no GitHub esperando a próxima abertura? (só admin)
 *  O axios já tem baseURL '/api' — não repetir o prefixo. */
export const getAtualizacao = () =>
  api.get('/meta/atualizacao').then(r => r.data)
