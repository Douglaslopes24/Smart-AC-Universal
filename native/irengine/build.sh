#!/usr/bin/env bash
# Compila o motor IR para WebAssembly. Requer emscripten (emcc) e git.
#   IRREMOTE_DIR=/caminho/da/lib ./build.sh     (opcional: usa um clone existente)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
rev=1e2f0f3ef0a93cbf2a8ddb2e95130f8f4c584b3f
lib="${IRREMOTE_DIR:-$here/.lib}"
if [ ! -d "$lib/src" ]; then
  git init -q "$lib"
  git -C "$lib" fetch -q --depth 1 https://github.com/crankyoldgit/IRremoteESP8266 "$rev"
  git -C "$lib" checkout -q FETCH_HEAD
fi
obj="$here/.obj"; mkdir -p "$obj"
flags=(-Os -std=gnu++14 -DUNIT_TEST -D_IR_LOCALE_=en-AU -I"$here" -I"$lib/src" -fno-exceptions -w)
printf '%s\n' "$here/engine.cpp" "$lib"/src/*.cpp |
  xargs -P "$(nproc)" -I{} sh -c 'emcc "$@" -c "{}" -o "'"$obj"'/$(basename "{}" .cpp).o"' _ "${flags[@]}"
emcc "$obj"/*.o -Os -o "$here/../../core/ir/wasm/irengine.mjs" \
  -s MODULARIZE=1 -s EXPORT_ES6=1 -s SINGLE_FILE=1 -s ENVIRONMENT=web \
  -s FILESYSTEM=0 -s ALLOW_MEMORY_GROWTH=1 -s USE_ES6_IMPORT_META=0 \
  -s EXPORTED_FUNCTIONS=_malloc,_free \
  -s EXPORTED_RUNTIME_METHODS=UTF8ToString,HEAP32,HEAPU32,HEAPU16
# O WASM já vem embutido: decodifica direto, sem fetch de data:, que políticas de segurança bloqueiam.
sed -i 's/if(!wasmBinary&&(ENVIRONMENT_IS_WEB||ENVIRONMENT_IS_WORKER)){if(typeof fetch=="function")/if(!wasmBinary\&\&!isDataURI(wasmBinaryFile)\&\&(ENVIRONMENT_IS_WEB||ENVIRONMENT_IS_WORKER)){if(typeof fetch=="function")/' "$here/../../core/ir/wasm/irengine.mjs"
ls -la "$here/../../core/ir/wasm/"
