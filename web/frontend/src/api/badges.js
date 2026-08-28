import api from './client'

/** Números do menu lateral (reservas novas, achados da auditoria, vendas novas).
 *  O backend já aplica o filtro de consultor — aqui só repassamos o
 *  selecionado, igual às demais telas. */
export const getBadges = (consultor) =>
  api.get('/badges', { params: consultor ? { consultor } : {} }).then(r => r.data)

/** Marca a etiqueta de um módulo como vista (zera até a próxima importação). */
export const marcarBadgeVisto = (modulo, consultor) =>
  api.post('/badges/visto', null, {
    params: { modulo, ...(consultor ? { consultor } : {}) },
  }).then(r => r.data)
