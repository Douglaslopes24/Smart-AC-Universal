import { CircleCheck, CircleX } from 'lucide-react'
import { SelectField, TextField } from '@/components/ui'
import { useEnvironments } from '@/lib/cameras'
import type { StreamTest } from '@/lib/types'
import { describeStream } from '../../cameras/camera-status'

export interface SourceValues {
  main_url: string
  sub_url: string
  username: string
  password: string
}
export const emptySource: SourceValues = { main_url: '', sub_url: '', username: '', password: '' }

interface FieldsProps {
  value: SourceValues
  onChange: (value: SourceValues) => void
  errors: Record<string, string>
  savedPassword?: boolean
}

export function SourceFields({ value, onChange, errors, savedPassword }: FieldsProps) {
  const set = (field: keyof SourceValues) => (event: { target: { value: string } }) =>
    onChange({ ...value, [field]: event.target.value })
  const plain = { autoComplete: 'off', autoCapitalize: 'none', spellCheck: false } as const
  return (
    <>
      <TextField
        label="Endereço da imagem principal"
        placeholder="rtsp://192.168.1.50:554/..."
        value={value.main_url}
        onChange={set('main_url')}
        required
        maxLength={1000}
        hint="Fica no manual ou no aplicativo da câmera. Se tiver usuário e senha no endereço, eles são guardados à parte, criptografados."
        error={errors.main_url}
        {...plain}
      />
      <TextField
        label="Endereço da imagem secundária (opcional)"
        placeholder="rtsp://192.168.1.50:554/..."
        value={value.sub_url}
        onChange={set('sub_url')}
        maxLength={1000}
        hint="Menor e mais leve. Usada na tela com várias câmeras e na análise de imagem."
        error={errors.sub_url}
        {...plain}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Usuário da câmera" value={value.username} onChange={set('username')} maxLength={120} error={errors.username} {...plain} />
        <TextField
          label="Senha da câmera"
          type="password"
          autoComplete="new-password"
          value={value.password}
          onChange={set('password')}
          placeholder={savedPassword ? 'Guardada. Digite só para trocar' : undefined}
          error={errors.password}
        />
      </div>
    </>
  )
}

export function EnvironmentSelect({ value, onChange, error }: { value: string; onChange: (value: string) => void; error?: string }) {
  const { data } = useEnvironments()
  if (!data?.length) return null
  return (
    <SelectField label="Ambiente" value={value} onChange={(event) => onChange(event.target.value)} error={error}>
      <option value="">Sem ambiente</option>
      {data.map((item) => (
        <option key={item.id} value={item.id}>
          {item.name}
        </option>
      ))}
    </SelectField>
  )
}

/** Resultado de um teste: a imagem que chegou agora, ou o motivo de não ter chegado. */
export function TestResult({ title, result }: { title: string; result: StreamTest }) {
  const Icon = result.ok ? CircleCheck : CircleX
  return (
    <figure className="overflow-hidden rounded-card border border-line bg-deep">
      {result.image && <img src={result.image} alt={`${title}: imagem recebida no teste`} className="aspect-video w-full bg-black object-contain" />}
      <figcaption className="flex items-start gap-2.5 p-3 text-sm">
        <Icon aria-hidden className={`mt-0.5 size-4 shrink-0 ${result.ok ? 'text-ok' : 'text-critical'}`} />
        <span>
          <span className="block font-semibold">{title}</span>
          <span className="text-soft">{result.ok && result.info ? describeStream(result.info) : result.message}</span>
        </span>
      </figcaption>
    </figure>
  )
}
