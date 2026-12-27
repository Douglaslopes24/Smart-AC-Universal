/** "1.10.0" é mais nova que "1.9.3"? Aceita "v" na frente; texto que não é versão nunca é mais novo. */
export function isNewer(candidate: string, current: string): boolean {
  const parse = (v: string) => /^v?(\d+)\.(\d+)\.(\d+)$/.exec(v.trim())?.slice(1).map(Number)
  const a = parse(candidate), b = parse(current)
  if (!a || !b) return false
  const i = a.findIndex((n, k) => n !== b[k])
  return i >= 0 && a[i] > b[i]
}
