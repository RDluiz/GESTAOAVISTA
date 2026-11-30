import { ChevronsUpDown, ChevronUp, ChevronDown } from 'lucide-react'

/**
 * Cabeçalho clicável que ordena a coluna (23/11/2026) — mesma seta da
 * DataTable. Par do hook `useOrdenacao`.
 */
export default function ThOrdenavel({ col, ordem, onOrdenar, className = '', children }) {
  const ativo = ordem?.col === col
  return (
    <th
      onClick={() => onOrdenar(col)}
      className={`${className} cursor-pointer select-none hover:text-brand-600`}
      title="Clique para ordenar"
    >
      <span className="inline-flex items-center">
        {children}
        {!ativo
          ? <ChevronsUpDown size={13} className="text-gray-400 ml-1" />
          : ordem.dir === 'asc'
            ? <ChevronUp size={13} className="text-brand-600 ml-1" />
            : <ChevronDown size={13} className="text-brand-600 ml-1" />}
      </span>
    </th>
  )
}
