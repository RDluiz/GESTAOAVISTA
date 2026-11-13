import { useEffect, useState } from 'react'
import api from '../api/client'

// Uma busca por sessão de tela, dividida entre as abas que mostram o aviso.
// `invalidarRegras()` é chamado pelo painel quando alguém salva uma regra.
let promessa = null

export function invalidarRegras() { promessa = null }

/** Regras por órgão ativas (já no escopo do usuário). [] enquanto carrega ou se falhar. */
export function useRegrasOrgao() {
  const [regras, setRegras] = useState([])
  useEffect(() => {
    let vivo = true
    if (!promessa) {
      promessa = api.get('/regras/orgaos').then(r => r.data?.dados || []).catch(() => { promessa = null; return [] })
    }
    promessa.then(d => { if (vivo) setRegras(d) })
    return () => { vivo = false }
  }, [])
  return regras
}
