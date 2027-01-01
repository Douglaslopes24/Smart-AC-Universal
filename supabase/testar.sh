#!/usr/bin/env bash
# Testa o servidor. Com o Supabase local ligado (npm run iniciar), roda tudo; sem ele, só o
# gerador de tabuleiros. Aceita nomes de arquivo: ./testar.sh match security
set -euo pipefail
cd "$(dirname "$0")"
bin=./node_modules/.bin
"$bin/deno" check --quiet functions/*/index.ts
"$bin/deno" check --quiet --config tests/deno.json tests/*.ts

status=$("$bin/supabase" status --workdir .. -o env 2>/dev/null | grep -E '^[A-Z_]+=' || true)
if [[ -z "$status" ]]; then
  echo "Supabase local desligado: só o gerador será testado. Ligue com 'npm run iniciar'." >&2
  exec "$bin/deno" test --quiet --config tests/deno.json --allow-read tests/engine.test.ts
fi
set -a; eval "$status"; set +a

files=()
for name in "$@"; do files+=("tests/$name.test.ts"); done
[[ ${#files[@]} -eq 0 ]] && files=(tests/*.test.ts)
"$bin/deno" test --quiet --config tests/deno.json --allow-read --allow-env --allow-net --allow-run --parallel "${files[@]}"
