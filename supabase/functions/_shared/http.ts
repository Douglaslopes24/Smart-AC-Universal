/** Base das funções: confere o login, lê o corpo e fala com o banco. Sem dependências. */

const URL_BASE = Deno.env.get("SUPABASE_URL")!;
const SERVER_HEADERS = serverHeaders();
const MAX_BODY_BYTES = 512 * 1024;

/**
 * Credencial do servidor, entregue pelo Supabase às funções; nunca vai para o aplicativo.
 * As chaves novas (`sb_secret_…`) não são tokens e vão só em `apikey`; a antiga vai nos dois.
 */
function serverHeaders(): Record<string, string> {
  const secretKeys = JSON.parse(Deno.env.get("SUPABASE_SECRET_KEYS") ?? "{}");
  const modern = secretKeys.default ?? Object.values(secretKeys)[0];
  if (modern) return { apikey: modern };
  const legacy = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (!legacy) throw new Error("A função não recebeu a chave do servidor");
  return { apikey: legacy, authorization: `Bearer ${legacy}` };
}

/**
 * Pedido ao próprio Supabase. Se a conexão cair no meio, tenta mais uma vez: tudo o que as
 * funções chamam pode ser repetido sem contar em dobro.
 */
async function callSupabase(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(URL_BASE + path, init);
  } catch (error) {
    console.warn(`${path}: nova tentativa`, error);
    return await fetch(URL_BASE + path, init);
  }
}

/** Erro com código que o aplicativo traduz para o jogador. */
export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string) {
    super(code);
  }
}

// O aplicativo Android não precisa de CORS, e sem ele nenhum site consegue chamar as funções
// usando a sessão de um jogador.
function json(status: number, body: unknown): Response {
  return Response.json(body, { status, headers: { "cache-control": "no-store" } });
}

/** Publica um endereço que só aceita POST de quem está com login válido. */
export function serve(handle: (userId: string, body: unknown) => Promise<unknown>): void {
  Deno.serve(async (request) => {
    try {
      if (request.method !== "POST") throw new ApiError(405, "metodo_invalido");
      const userId = await authenticate(request);
      return json(200, await handle(userId, await readBody(request)));
    } catch (error) {
      if (error instanceof ApiError) return json(error.status, { error: error.code });
      console.error(error);
      return json(500, { error: "erro_interno" });
    }
  });
}

/** Pergunta ao Supabase Auth de quem é o token, o que também recusa contas já apagadas. */
async function authenticate(request: Request): Promise<string> {
  const token = request.headers.get("authorization")?.match(/^Bearer (\S+)$/i)?.[1];
  if (!token) throw new ApiError(401, "login_necessario");
  const response = await callSupabase("/auth/v1/user", {
    headers: { ...SERVER_HEADERS, authorization: `Bearer ${token}` },
  });
  if (response.status >= 500) throw new Error(`Auth respondeu ${response.status}`);
  const user = await response.json();
  if (!response.ok || typeof user.id !== "string") throw new ApiError(401, "login_necessario");
  return user.id;
}

async function readBody(request: Request): Promise<unknown> {
  const chunks: Uint8Array[] = [];
  let size = 0;
  for await (const chunk of request.body ?? []) {
    size += chunk.byteLength;
    if (size > MAX_BODY_BYTES) throw new ApiError(413, "pedido_grande_demais");
    chunks.push(chunk);
  }
  if (size === 0) return {};
  try {
    return JSON.parse(await new Blob(chunks as BlobPart[]).text());
  } catch {
    throw new ApiError(400, "pedido_invalido");
  }
}

/** Chama uma função `service_*` do banco. */
export async function rpc<T>(name: string, args: Record<string, unknown>): Promise<T> {
  const response = await callSupabase(`/rest/v1/rpc/${name}`, {
    method: "POST",
    headers: { ...SERVER_HEADERS, "content-type": "application/json" },
    body: JSON.stringify(args),
  });
  const text = await response.text();
  if (response.ok) return (text ? JSON.parse(text) : null) as T;
  // P0001 é um `raise exception` nosso: a mensagem é um código feito para o aplicativo.
  const problem = JSON.parse(text || "{}");
  if (problem.code === "P0001") throw new ApiError(400, problem.message);
  throw new Error(`${name}: ${response.status} ${text}`);
}

export async function deleteUser(userId: string): Promise<void> {
  const response = await callSupabase(`/auth/v1/admin/users/${userId}`, {
    method: "DELETE",
    headers: SERVER_HEADERS,
  });
  await response.body?.cancel();
  // 404: uma tentativa anterior já apagou.
  if (!response.ok && response.status !== 404) throw new Error(`Apagar conta: ${response.status}`);
}
