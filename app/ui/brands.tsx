import { app } from '../app.ts'

/** Mais comuns nas casas brasileiras; só entram as que existem na base. */
const POPULAR = ['Samsung', 'LG', 'Midea', 'Springer', 'Gree', 'Electrolux', 'Consul', 'Philco', 'Elgin', 'Daikin', 'Fujitsu', 'TCL', 'Hisense', 'Agratto', 'Carrier', 'Komeco', 'Panasonic']
/** Nome da marca como endereço de tela: "De'Longhi" vira "de-longhi". */
export const slug = (brand: string) => brand.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
export const brandOf = (id: string) => app.catalog.brands().find((b) => slug(b.name) === id)?.name

export const BrandTile = ({ name }: { name: string }) => <a class="tile" href={`#marca-${slug(name)}`}>{name}</a>
/** Grade curta para começar: onze marcas e a porta para todas. */
export function PopularBrands() {
  const have = new Set(app.catalog.brands().map((b) => b.name))
  return <div class="tiles">{POPULAR.filter((b) => have.has(b)).slice(0, 11).map((b) => <BrandTile name={b} />)}<a class="tile more" href="#modelo">Todas as marcas</a></div>
}
