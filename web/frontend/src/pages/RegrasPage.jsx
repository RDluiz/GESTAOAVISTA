import RegrasPainel from '../components/RegrasPainel'

// Página própria do painel de Regras (11/11/2026): Configurações é só do
// admin, e o supervisor precisa editar / o consultor consultar.
export default function RegrasPage() {
  return (
    <div className="p-6 space-y-6 max-w-screen-2xl mx-auto">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Regras</h1>
        <p className="text-sm text-gray-500 mt-0.5">Regras de captação por órgão e por laboratório. Órgão com regra aparece com aviso em Oportunidades e Prospecção.</p>
      </div>
      <RegrasPainel />
    </div>
  )
}
