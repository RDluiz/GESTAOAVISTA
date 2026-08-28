import api from './client'

export const getContratos = (params = {}) =>
  api.get('/contratos/', { params }).then(r => r.data)

export const getResumo = () =>
  api.get('/contratos/resumo').then(r => r.data)
