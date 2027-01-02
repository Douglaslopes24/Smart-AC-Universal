import { useState } from 'react'
import { ApiError } from './api'

/** Erros de validação por campo e mensagem geral, no formato devolvido pela API. */
export function useFormErrors() {
  const [fields, setFields] = useState<Record<string, string>>({})
  const [message, setMessage] = useState('')
  return {
    fields,
    message,
    clear: () => {
      setFields({})
      setMessage('')
    },
    clearField: (name: string) =>
      setFields((current) => {
        if (!(name in current)) return current
        const { [name]: _, ...rest } = current
        return rest
      }),
    set: setFields,
    /** Mostra o erro no campo certo. Só o que não pertence a um campo vira mensagem geral. */
    capture: (error: unknown) => {
      const found = error instanceof ApiError ? error.fields : {}
      setFields(found)
      setMessage(Object.keys(found).length ? '' : error instanceof Error ? error.message : 'Algo deu errado.')
    },
  }
}
