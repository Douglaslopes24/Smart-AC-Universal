import { Link } from 'react-router-dom'
import { Panel } from '@/components/ui'
import { timeWithSeconds } from '@/lib/format'
import { useCan } from '@/lib/session'
import type { IncidentDetail } from '@/lib/types'
import { RiskRuler } from './incident-look'

/** "+35", "−10" e "0", com o sinal de menos de verdade. */
export const signed = (points: number) => (points > 0 ? `+${points}` : points < 0 ? `−${-points}` : '0')

/** A nota, de onde veio cada ponto e como ela mudou. */
export function Explanation({ incident }: { incident: IncidentDetail }) {
  const can = useCan()
  const { score, level, reasons, history } = incident
  return (
    <Panel
      title="Risco"
      actions={
        can('settings.manage') && (
          <Link to="/configuracoes/risco" className="font-medium text-lens underline underline-offset-4">
            Ajustar os pontos
          </Link>
        )
      }
    >
      <RiskRuler score={score} level={level} />
      <h3 className="mt-5 mb-1 font-semibold">De onde vêm os pontos</h3>
      <ul data-reasons className="divide-y divide-line">
        {reasons.map(({ key, points, text }) => (
          <li key={key} data-points={points} className="flex gap-3 py-2 text-[0.95rem]">
            {/* Uma linha sem pontos só explica por que algo ficou de fora. */}
            {points !== 0 && <span className="w-9 shrink-0 text-right font-semibold tabular-nums">{signed(points)}</span>}
            <span className={points === 0 ? 'text-sm text-soft' : undefined}>{text}</span>
          </li>
        ))}
      </ul>
      {history.length > 1 && (
        <>
          <h3 className="mt-5 mb-1 font-semibold">Como a nota mudou</h3>
          <ol data-changes className="divide-y divide-line">
            {history.map(({ at, score: then, text }, index) => (
              <li key={at + index} className="flex gap-3 py-2 text-[0.95rem]">
                <span className="w-9 shrink-0 text-right font-semibold tabular-nums">{then}</span>
                <span className="min-w-0">
                  {text || 'Acontecimento de outra versão do sistema'}
                  <time dateTime={at} className="block text-sm text-soft tabular-nums">
                    {timeWithSeconds(at)}
                  </time>
                </span>
              </li>
            ))}
          </ol>
        </>
      )}
    </Panel>
  )
}
