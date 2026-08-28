import { useRef, useState, useEffect } from 'react'
import { Upload, CheckCircle, AlertTriangle, Loader, Clock } from 'lucide-react'
import api from '../api/client'

/**
 * Botão de upload de arquivo com feedback visual e data da última importação.
 * Props:
 *   endpoint  - URL da API ex: '/importar/contratos'
 *   accept    - tipos aceitos ex: '.xlsx,.xls'
 *   label     - texto do botão
 *   metaKey   - chave em /api/meta/importacoes ex: 'contratos'
 *   onSuccess - callback(resultado) chamado após sucesso
 */
export default function ImportarArquivo({ endpoint, accept = '.xlsx,.xls,.csv', label = 'Importar', metaKey, onSuccess }) {
  const inputRef = useRef(null)
  const [status, setStatus] = useState(null)   // null | 'loading' | 'ok' | 'erro'
  const [msg, setMsg]       = useState('')
  const [ultimaData, setUltimaData] = useState(null)

  // Carrega a data da última importação ao montar
  useEffect(() => {
    if (!metaKey) return
    api.get('/meta/importacoes')
      .then(({ data }) => setUltimaData(data[metaKey] ?? null))
      .catch(() => {})
  }, [metaKey])

  async function handleChange(e) {
    const file = e.target.files[0]
    if (!file) return

    setStatus('loading')
    setMsg(`Enviando ${file.name}…`)

    const form = new FormData()
    form.append('file', file)

    try {
      const { data } = await api.post(endpoint, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setStatus('ok')
      setMsg(`✓ ${data.registros ?? ''} registros importados de "${data.arquivo ?? file.name}"`)
      if (onSuccess) onSuccess(data)
      // Atualiza a data exibida
      if (metaKey) {
        api.get('/meta/importacoes')
          .then(({ data: d }) => setUltimaData(d[metaKey] ?? null))
          .catch(() => {})
      }
    } catch (err) {
      setStatus('erro')
      const detail = err.response?.data?.detail || err.message || String(err)
      setMsg(detail)
    } finally {
      e.target.value = ''
    }
  }

  return (
    <div className="flex flex-col gap-0.5">
      <div className="flex items-center gap-3 flex-wrap">
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          className="hidden"
          onChange={handleChange}
        />
        <button
          onClick={() => inputRef.current?.click()}
          disabled={status === 'loading'}
          className="flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium rounded-lg transition disabled:opacity-60"
        >
          {status === 'loading'
            ? <Loader size={15} className="animate-spin" />
            : <Upload size={15} />}
          {label}
        </button>

        {msg && (
          <span className={`flex items-center gap-1.5 text-sm ${
            status === 'ok'    ? 'text-emerald-700' :
            status === 'erro'  ? 'text-red-600'     : 'text-gray-500'
          }`}>
            {status === 'ok'   && <CheckCircle size={14} />}
            {status === 'erro' && <AlertTriangle size={14} />}
            {msg}
          </span>
        )}
      </div>

      {ultimaData && (
        <span className="flex items-center gap-1 text-[10px] text-gray-400 pl-1">
          <Clock size={10} />
          Última: {ultimaData}
        </span>
      )}
    </div>
  )
}
