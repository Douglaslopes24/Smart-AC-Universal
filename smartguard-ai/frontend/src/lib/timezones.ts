/** Fusos conhecidos pelo navegador, com os brasileiros primeiro. */
const brazilian = [
  'America/Sao_Paulo',
  'America/Bahia',
  'America/Belem',
  'America/Boa_Vista',
  'America/Campo_Grande',
  'America/Cuiaba',
  'America/Fortaleza',
  'America/Maceio',
  'America/Manaus',
  'America/Noronha',
  'America/Porto_Velho',
  'America/Recife',
  'America/Rio_Branco',
]

export function timezones(): string[] {
  const known = Intl.supportedValuesOf('timeZone')
  return [...brazilian, ...known.filter((zone) => !brazilian.includes(zone))]
}

export function suggestedTimezone(): string {
  const local = Intl.DateTimeFormat().resolvedOptions().timeZone
  return timezones().includes(local) ? local : 'America/Sao_Paulo'
}
