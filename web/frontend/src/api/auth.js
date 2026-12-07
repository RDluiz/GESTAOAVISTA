import api from './client'

export async function login(username, password) {
  const form = new URLSearchParams({ username, password, grant_type: 'password' })
  const { data } = await api.post('/auth/login', form, {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' }
  })
  return data
}

export async function getMe() {
  const { data } = await api.get('/auth/me')
  return data
}

export async function changePassword(currentPassword, newPassword) {
  const { data } = await api.post('/auth/change-password', {
    current_password: currentPassword,
    new_password: newPassword,
  })
  // 07/12/2026 (Fase 3, item 8): a troca derruba o token atual (senha_versao)
  // e a resposta traz o novo.
  if (data?.access_token) localStorage.setItem('oncoprod_token', data.access_token)
  return data
}
