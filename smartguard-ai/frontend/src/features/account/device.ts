/** Nome aproximado do aparelho, só para a pessoa reconhecer as próprias sessões. */
export function describeDevice(agent: string | null): string {
  if (!agent) return 'Aparelho desconhecido'
  const system = [
    [/iPhone/, 'iPhone'],
    [/iPad/, 'iPad'],
    [/Android/, 'Android'],
    [/Windows/, 'Windows'],
    [/Macintosh|Mac OS/, 'Mac'],
    [/Linux|X11/, 'Linux'],
  ].find(([pattern]) => (pattern as RegExp).test(agent))?.[1]
  const browser = [
    [/Edg\//, 'Edge'],
    [/OPR\//, 'Opera'],
    [/SamsungBrowser/, 'Samsung Internet'],
    [/Firefox|FxiOS/, 'Firefox'],
    [/Chrome|CriOS/, 'Chrome'],
    [/Safari/, 'Safari'],
  ].find(([pattern]) => (pattern as RegExp).test(agent))?.[1]
  if (browser && system) return `${browser} no ${system}`
  return String(browser ?? system ?? 'Outro programa')
}
