/** Apoio dos testes: falam com o Supabase local pela rede, exatamente como o aplicativo. */
import { assertEquals } from "@std/assert";
import postgres from "postgres";
import type { PlacedWord } from "../functions/_shared/engine/board.ts";

const env = (name: string) => {
  const value = Deno.env.get(name);
  if (!value) throw new Error(`Falta ${name}: rode os testes com supabase/testar.sh`);
  return value;
};
export const API_URL = env("API_URL");
export const PUBLISHABLE_KEY = env("PUBLISHABLE_KEY");
const SECRET_KEY = env("SECRET_KEY");

/** Acesso de dono do banco, só para preparar cenários e conferir o que foi gravado. */
export const sql = postgres(env("DB_URL"), { max: 4, onnotice: () => {} });

// deno-lint-ignore no-explicit-any
export type Json = any;
export interface Reply {
  status: number;
  body: Json;
}

async function call(path: string, init: RequestInit): Promise<Reply> {
  const response = await fetch(`${API_URL}${path}`, init);
  const text = await response.text();
  return { status: response.status, body: text ? JSON.parse(text) : null };
}

const base64url = (data: Uint8Array | string) =>
  btoa(typeof data === "string" ? data : String.fromCharCode(...data)).replace(/=+$/, "").replaceAll("+", "-").replaceAll("/", "_");

/** Token igual ao do login. Evita esbarrar no limite de cadastros por hora do Auth. */
async function tokenFor(userId: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(env("JWT_SECRET")), { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const now = Math.floor(Date.now() / 1000);
  const claims = { sub: userId, role: "authenticated", aud: "authenticated", iat: now, exp: now + 3600 };
  const unsigned = `${base64url('{"alg":"HS256","typ":"JWT"}')}.${base64url(JSON.stringify(claims))}`;
  const signature = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(unsigned));
  return `${unsigned}.${base64url(new Uint8Array(signature))}`;
}

/** Cliente da API. Sem token, é um aplicativo sem login. */
export class Client {
  constructor(readonly id: string, readonly token: string | null) {}

  #headers(extra: Record<string, string> = {}) {
    return {
      apikey: PUBLISHABLE_KEY,
      "content-type": "application/json",
      ...(this.token ? { authorization: `Bearer ${this.token}` } : {}),
      ...extra,
    };
  }

  rpc(name: string, args: Json = {}): Promise<Reply> {
    return call(`/rest/v1/rpc/${name}`, { method: "POST", headers: this.#headers(), body: JSON.stringify(args) });
  }

  edge(name: string, body: Json = {}): Promise<Reply> {
    return call(`/functions/v1/${name}`, { method: "POST", headers: this.#headers(), body: JSON.stringify(body) });
  }

  rest(method: string, path: string, body?: Json): Promise<Reply> {
    return call(`/rest/v1/${path}`, {
      method, headers: this.#headers({ prefer: "return=representation" }), body: body && JSON.stringify(body),
    });
  }

  async stats(): Promise<Json> {
    const { body } = await this.rest("GET", "player_stats?select=*");
    return body[0];
  }
}

export const visitor = new Client("", null);

export async function newPlayer(): Promise<Client> {
  const { status, body } = await call("/auth/v1/admin/users", {
    method: "POST",
    headers: { apikey: SECRET_KEY, authorization: `Bearer ${SECRET_KEY}`, "content-type": "application/json" },
    body: JSON.stringify({ email: `${crypto.randomUUID()}@teste.invalid`, email_confirm: true }),
  });
  assertEquals(status, 200, JSON.stringify(body));
  return new Client(body.id, await tokenFor(body.id));
}

export const newPlayers = (count: number) => Promise.all(Array.from({ length: count }, newPlayer));

/** Corpo de uma resposta que precisa ter dado certo. */
export async function ok(reply: Promise<Reply>): Promise<Json> {
  const { status, body } = await reply;
  if (status < 200 || status > 299) throw new Error(`Esperava sucesso, veio ${status}: ${JSON.stringify(body)}`);
  return body;
}

/** Confere que o pedido foi recusado com este código. */
export async function refused(reply: Promise<Reply>, code: string): Promise<void> {
  const { status, body } = await reply;
  assertEquals({ refused: status >= 400 && status < 500, code: body?.error ?? body?.message }, { refused: true, code });
}

export type Event = [number, "h"] | [number, "s", number, number, number, number];

export function stroke(word: PlacedWord): [number, number, number, number] {
  const last = word.letters.length - 1;
  return [word.row, word.col, word.row + word.dRow * last, word.col + word.dCol * last];
}

/** Partida perfeita: acha as palavras na ordem, uma a cada [gapMs]. */
export const solve = (words: readonly PlacedWord[], gapMs = 2000): Event[] =>
  words.map((word, i) => [gapMs * (i + 1), "s", ...stroke(word)]);

/** O saldo e o XP precisam bater com a soma do livro-caixa. */
export async function assertBooksBalance(...players: Client[]): Promise<void> {
  const rows = await sql`
    select s.user_id, s.xp::int, s.coins, coalesce(sum(l.xp), 0)::int as ledger_xp,
      coalesce(sum(l.coins), 0)::int as ledger_coins,
      coalesce((select sum(points)::int from period_scores p where p.user_id = s.user_id and kind = 'semana'), 0) as week
    from player_stats s left join reward_ledger l using (user_id)
    where s.user_id in ${sql(players.map((p) => p.id))} group by s.user_id, s.xp, s.coins`;
  assertEquals(rows.length, players.length);
  for (const row of rows) {
    assertEquals([row.xp, row.coins, row.week], [row.ledger_xp, row.ledger_coins, row.ledger_xp]);
  }
}
