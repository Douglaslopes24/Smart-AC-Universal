import { useState, type FormEvent } from 'react'
import { Button, LoadError, Loading, Notice, Panel, SelectField, TextField, useToast } from '@/components/ui'
import { useSession } from '@/lib/session'
import { timezones } from '@/lib/timezones'
import { useFormErrors } from '@/lib/use-form'
import { useSettings } from '@/lib/use-settings'

interface General {
  site_name: string
  timezone: string
}

export function GeneralSection() {
  const { query, save } = useSettings<General>('general')
  const { reload } = useSession()
  const errors = useFormErrors()
  const toast = useToast()
  const [draft, setDraft] = useState<Partial<General>>({})
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />
  if (!query.data) return <Loading />
  const value = { ...query.data, ...draft }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate(value, {
      onSuccess: () => {
        setDraft({})
        void reload()
        toast('Configurações salvas')
      },
      onError: errors.capture,
    })
  }

  return (
    <Panel title="Local" description="Como este sistema se identifica e em qual horário ele trabalha.">
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        {errors.message && (
          <div className="sm:col-span-2">
            <Notice tone="critical" title={errors.message} />
          </div>
        )}
        <TextField
          label="Nome do local"
          value={value.site_name}
          maxLength={80}
          required
          error={errors.fields.site_name}
          onChange={(event) => setDraft({ ...draft, site_name: event.target.value })}
        />
        <SelectField
          label="Fuso horário"
          value={value.timezone}
          error={errors.fields.timezone}
          onChange={(event) => setDraft({ ...draft, timezone: event.target.value })}
        >
          {[...new Set([value.timezone, ...timezones()])].map((zone) => (
            <option key={zone} value={zone}>
              {zone.replaceAll('_', ' ')}
            </option>
          ))}
        </SelectField>
        <div className="sm:col-span-2">
          <Button type="submit" variant="primary" busy={save.isPending} disabled={!Object.keys(draft).length}>
            Salvar
          </Button>
        </div>
      </form>
    </Panel>
  )
}
