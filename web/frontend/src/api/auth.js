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
  return data
}
