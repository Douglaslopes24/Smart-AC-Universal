/** Partidas em tempo real: encontro, disputa das palavras, quedas, desempate e avisos. */
import { createClient } from "@supabase/supabase-js";
import { assert, assertEquals } from "@std/assert";
import {
  API_URL, assertBooksBalance, type Client, type Json, newPlayers, ok, PUBLISHABLE_KEY, refused, sql, stroke,
} from "./support.ts";

const quick = (player: Client) => ok(player.edge("match-create", { kind: "rapida" }));
const state = (player: Client, id: string) => ok(player.rpc("match_state", { p_match: id }));

/** Esvazia a fila, para um teste não encontrar quem sobrou de outro. */
const clearQueue = () =>
  sql`with gone as (update matches set status = 'cancelada', finished_at = now()
      where status = 'aguardando' and kind = 'rapida' returning id)
    update match_players set active = false where match_id in (select id from gone)`;

const words = async (id: string): Promise<Json> =>
  (await sql`select board from private.match_boards where match_id = ${id}`)[0].board.words;

/** Pula a contagem regressiva. */
const begin = (id: string) =>
  sql`update matches set starts_at = starts_at - interval '6 seconds' where id = ${id}`;

/** Libera o próximo lance sem esperar o intervalo mínimo de verdade. */
const rest = (id: string) => sql`update private.match_live set last_claim_at = null where match_id = ${id}`;

async function claim(player: Client, id: string, word: Json): Promise<Json> {
  const [p_r1, p_c1, p_r2, p_c2] = stroke(word);
  return await ok(player.rpc("claim_word", { p_match: id, p_r1, p_c1, p_r2, p_c2 }));
}

async function pair(): Promise<[Client, Client, string, Json]> {
  await clearQueue();
  const [a, b] = await newPlayers(2);
  const { id } = await quick(a);
  assertEquals((await quick(b)).id, id);
  await begin(id);
  return [a, b, id, await words(id)];
}

Deno.test("dois jogadores se encontram e recebem o mesmo tabuleiro", async () => {
  await clearQueue();
  const [a, b] = await newPlayers(2);
  const waiting = await quick(a);
  assertEquals([waiting.status, waiting.you, waiting.board, waiting.players.length], ["aguardando", 1, null, 1]);
  const joined = await quick(b);
  assertEquals([joined.id, joined.status, joined.you, joined.players.length], [waiting.id, "jogando", 2, 2]);
  const seen = await state(a, waiting.id);
  assertEquals(seen.board, joined.board);
  assertEquals([seen.board.size, seen.board.words.length], [10, 12]);
  assertEquals(Object.keys(seen.board.words[0]).sort(), ["display", "letters"]);
  const countdown = Date.parse(seen.starts_at) - Date.parse(seen.server_now);
  assert(countdown > 3_000 && countdown <= 5_000, `contagem: ${countdown}`);
  assertEquals(Date.parse(seen.ends_at) - Date.parse(seen.starts_at), 180_000);
  assertEquals((await claim(a, waiting.id, (await words(waiting.id))[0])).outcome, "cedo");
});

Deno.test("dez pessoas procurando ao mesmo tempo formam cinco partidas", async () => {
  await clearQueue();
  const players = await newPlayers(10);
  const replies = await Promise.all(players.map(quick));
  const ids = [...new Set(replies.map((r) => r.id))];
  assertEquals(ids.length, 5);
  const rows = await sql`select match_id, count(*)::int as n from match_players where match_id in ${sql(ids)} group by 1`;
  assertEquals(rows.map((r) => r.n), Array(5).fill(2));
});

Deno.test("consultar a sala ou a faxina no mesmo instante não esconde quem espera", async () => {
  for (let round = 0; round < 8; round++) {
    await clearQueue();
    const [a, b] = await newPlayers(2);
    const { id } = await quick(a);
    const noise = Array.from({ length: 12 }, () => [state(a, id), sql`select private.sweep_matches()`]).flat();
    assertEquals((await quick(b)).id, id, `rodada ${round}`);
    await Promise.all(noise);
  }
});

Deno.test("quem some da fila sai dela e, ao voltar, encontra quem chegou", async () => {
  await clearQueue();
  const [a, b] = await newPlayers(2);
  const { id } = await quick(a);
  await sql`update private.match_live set seen_at = clock_timestamp() - interval '16 seconds' where match_id = ${id}`;
  const other = await quick(b);
  assert(other.id !== id);
  assertEquals((await state(a, id)).status, "cancelada");
  assertEquals((await quick(a)).id, other.id);
});

Deno.test("tocar duas vezes em procurar não abre duas partidas nem joga contra si", async () => {
  await clearQueue();
  const [me] = await newPlayers(1);
  await Promise.all(Array.from({ length: 6 }, () => quick(me)));
  const open = await sql`select m.status from match_players p join matches m on m.id = p.match_id
    where p.user_id = ${me.id} and p.active`;
  assertEquals(open.map((r) => r.status), ["aguardando"]);
  const selfPlay = await sql`select 1 from match_players where user_id = ${me.id} group by match_id having count(*) > 1`;
  assertEquals(selfPlay.length, 0);
});

Deno.test("a mesma palavra traçada pelos dois ao mesmo tempo vale para um só", async () => {
  const [a, b, id, list] = await pair();
  for (const word of list.slice(0, 6)) {
    const replies = await Promise.all([claim(a, id, word), claim(b, id, word)]);
    assertEquals(replies.map((r) => r.outcome).sort(), ["achou", "ja_achada"]);
    await rest(id);
  }
  const { players, found } = await state(a, id);
  assertEquals(players[0].words + players[1].words, 6);
  assertEquals(found.length, 6);
  for (const p of players) {
    const points = found.filter((w: Json) => w.slot === p.slot).reduce((sum: number, w: Json) => sum + w.points, 0);
    assertEquals(p.score, points);
  }
});

Deno.test("traço errado quebra a sequência e lances seguidos demais são segurados", async () => {
  const [a, , id, list] = await pair();
  assertEquals((await claim(a, id, list[0])).combo, 0);
  assertEquals((await claim(a, id, list[1])).outcome, "rapido_demais");
  await rest(id);
  // No sentido contrário também vale.
  const [r1, c1, r2, c2] = stroke(list[1]);
  const reversed = await ok(a.rpc("claim_word", { p_match: id, p_r1: r2, p_c1: c2, p_r2: r1, p_c2: c1 }));
  assertEquals([reversed.outcome, reversed.combo], ["achou", 1]);
  await rest(id);
  assertEquals((await ok(a.rpc("claim_word", { p_match: id, p_r1: -1, p_c1: 99, p_r2: 0, p_c2: 0 }))).outcome, "errou");
  await rest(id);
  assertEquals((await claim(a, id, list[2])).combo, 0);
});

Deno.test("acaba sozinha na última palavra, com classificação e recompensa uma vez", async () => {
  const [a, b, id, list] = await pair();
  for (const [i, word] of list.entries()) {
    await claim(i % 4 === 3 ? b : a, id, word);
    await rest(id);
  }
  const end = await state(b, id);
  assertEquals([end.status, end.end_reason, end.ranked], ["encerrada", "palavras", true]);
  assertEquals(end.players.map((p: Json) => [p.result, p.rating_after, p.xp, p.coins]), [
    ["vitoria", 1016, 60, 15], ["derrota", 984, 20, 5],
  ]);
  const [sa, sb] = [await a.stats(), await b.stats()];
  assertEquals([sa.match_rating, sa.match_wins, sa.words_found, sb.match_rating, sb.match_losses], [1016, 1, 9, 984, 1]);
  assertEquals((await claim(a, id, list[0])).outcome, "encerrada");
  await ok(a.rpc("leave_match", { p_match: id }));
  assertEquals((await a.stats()).match_played, 1);
  await assertBooksBalance(a, b);

  const [entry] = await ok(a.rpc("match_history"));
  assertEquals([entry.result, entry.rating_change, entry.words, entry.opponent_words], ["vitoria", 16, 9, 3]);
  const ranking = await ok(a.rpc("leaderboard", { p_board: "multijogador" }));
  assertEquals(ranking.find((r: Json) => r.me).score, 1016);
});

Deno.test("desempate: pontos, palavras, última palavra mais cedo, empate", async () => {
  const cases: [number[], number[], (string | null)[]][] = [
    [[300, 3, 9000], [200, 5, 1000], ["vitoria", "derrota"]],
    [[300, 3, 1000], [300, 4, 9000], ["derrota", "vitoria"]],
    [[300, 3, 9000], [300, 3, 8000], ["derrota", "vitoria"]],
    [[300, 3, 9000], [300, 3, 9000], ["empate", "empate"]],
  ];
  await Promise.all(cases.map(async ([x, y, expected]) => {
    const [a, b] = await newPlayers(2);
    const { id, code } = await ok(a.edge("match-create", { kind: "privada" }));
    await ok(b.rpc("join_match", { p_code: code }));
    await ok(a.rpc("set_match_ready", { p_match: id, p_ready: true }));
    await ok(b.rpc("set_match_ready", { p_match: id, p_ready: true }));
    for (const [slot, [score, count, last]] of [[1, x], [2, y]] as const) {
      await sql`update match_players set score = ${score}, words = ${count}, last_word_ms = ${last} where match_id = ${id} and slot = ${slot}`;
    }
    await sql`update matches set ends_at = clock_timestamp() where id = ${id}`;
    const end = await state(a, id);
    assertEquals([end.status, end.end_reason, ...end.players.map((p: Json) => p.result)], ["encerrada", "tempo", ...expected]);
    // Sala privada é por diversão: não mexe na classificação nem paga.
    assertEquals([end.ranked, (await a.stats()).match_rating, (await a.stats()).xp], [false, 1000, 0]);
  }));
});

Deno.test("quem cai volta para a mesma partida com tudo no lugar", async () => {
  const [a, b, id, list] = await pair();
  await claim(a, id, list[0]);
  await claim(b, id, list[1]);
  await sql`update private.match_live set seen_at = clock_timestamp() - interval '30 seconds' where match_id = ${id} and slot = 1`;
  assertEquals((await state(b, id)).players.map((p: Json) => p.online), [false, true]);
  // O aplicativo reabre sem saber de nada e pergunta se há partida aberta.
  const back = await ok(a.rpc("current_match"));
  assertEquals([back.id, back.you, back.found.length, back.players[0].online], [id, 1, 2, true]);
  assert(back.board.rows.length === 10);
  // Procurar de novo também leva de volta, em vez de abrir outra.
  assertEquals((await quick(a)).id, id);
});

Deno.test("fora por 45 segundos perde por abandono", async () => {
  const [a, b, id, list] = await pair();
  await claim(a, id, list[0]);
  await sql`update private.match_live set seen_at = clock_timestamp() - interval '46 seconds' where match_id = ${id} and slot = 1`;
  const end = await state(b, id);
  assertEquals([end.status, end.end_reason, ...end.players.map((p: Json) => p.result)], ["encerrada", "abandono", "derrota", "vitoria"]);
  assertEquals((await b.stats()).match_rating, 1016);
  // Ganhar sem achar nenhuma palavra não paga recompensa.
  assertEquals((await b.stats()).xp, 0);
  assertEquals(await ok(a.rpc("current_match")), null);
});

Deno.test("se os dois caem juntos, voltar primeiro não dá a vitória", async () => {
  const [a, b, id] = await pair();
  await sql`update private.match_live set seen_at = clock_timestamp() - interval '60 seconds' where match_id = ${id}`;
  assertEquals((await state(a, id)).status, "jogando");
  assertEquals((await state(b, id)).players.map((p: Json) => p.online), [true, true]);
});

Deno.test("desistir dá a vitória ao outro; partida sem palavras não vale classificação", async () => {
  const [a, b, id] = await pair();
  const end = await ok(a.rpc("leave_match", { p_match: id }));
  assertEquals([end.end_reason, end.ranked, ...end.players.map((p: Json) => p.result)], ["desistencia", false, "derrota", "vitoria"]);
  assertEquals((await b.stats()).match_rating, 1000);
});

Deno.test("quarta partida do dia contra a mesma pessoa não vale classificação", async () => {
  const [a, b] = await newPlayers(2);
  const ranked: boolean[] = [];
  for (let i = 0; i < 4; i++) {
    await clearQueue();
    const { id } = await quick(a);
    await quick(b);
    await begin(id);
    await claim(a, id, (await words(id))[0]);
    ranked.push((await ok(b.rpc("leave_match", { p_match: id }))).ranked);
  }
  assertEquals(ranked, [true, true, true, false]);
  assertEquals((await a.stats()).match_played, 3);
});

Deno.test("sala privada: código, confirmação dos dois e sala cheia", async () => {
  const [host, guest, third] = await newPlayers(3);
  const room = await ok(host.edge("match-create", { kind: "privada", difficulty: "facil", themes: "musica+animais" }));
  assert(/^[BCDFGHJKMNPQRSTVWXYZ2-9]{6}$/.test(room.code), room.code);
  assertEquals([room.themes, room.size, room.word_count], ["animais+musica", 6, 5]);
  await refused(guest.rpc("join_match", { p_code: "AAAAAA" }), "sala_inexistente");
  // Aceita minúsculas e espaços, como alguém digitaria.
  const joined = await ok(guest.rpc("join_match", { p_code: ` ${room.code.toLowerCase()} ` }));
  assertEquals([joined.id, joined.you, joined.status, joined.board], [room.id, 2, "aguardando", null]);
  await refused(third.rpc("join_match", { p_code: room.code }), "sala_cheia");
  assertEquals((await ok(host.rpc("set_match_ready", { p_match: room.id, p_ready: true }))).status, "aguardando");
  const started = await ok(guest.rpc("set_match_ready", { p_match: room.id, p_ready: true }));
  assertEquals([started.status, started.board.size], ["jogando", 6]);
  await refused(third.rpc("join_match", { p_code: room.code }), "sala_inexistente");
});

Deno.test("sair da sala: convidado libera a vaga, anfitrião fecha", async () => {
  const [host, guest] = await newPlayers(2);
  const { id, code } = await ok(host.edge("match-create", { kind: "privada" }));
  await ok(guest.rpc("join_match", { p_code: code }));
  assertEquals(await ok(guest.rpc("leave_match", { p_match: id })), null);
  assertEquals((await state(host, id)).players.length, 1);
  await refused(guest.rpc("match_state", { p_match: id }), "partida_inexistente");
  await ok(guest.rpc("join_match", { p_code: code }));
  assertEquals((await ok(host.rpc("leave_match", { p_match: id }))).status, "cancelada");
  assertEquals((await state(guest, id)).status, "cancelada");
  await refused(guest.rpc("join_match", { p_code: code }), "sala_inexistente");
});

Deno.test("quem está de fora não vê nem mexe na partida", async () => {
  const [, , id, list] = await pair();
  const [stranger] = await newPlayers(1);
  const [p_r1, p_c1, p_r2, p_c2] = stroke(list[0]);
  await refused(stranger.rpc("match_state", { p_match: id }), "partida_inexistente");
  await refused(stranger.rpc("leave_match", { p_match: id }), "partida_inexistente");
  await refused(stranger.rpc("claim_word", { p_match: id, p_r1, p_c1, p_r2, p_c2 }), "partida_inexistente");
  for (const table of ["matches?id", "match_players?match_id", "match_words?match_id"]) {
    assertEquals((await stranger.rest("GET", `${table}=eq.${id}`)).body, []);
  }
});

Deno.test("a faxina encerra o que ficou para trás", async () => {
  const [, , id] = await pair();
  await sql`update matches set ends_at = clock_timestamp() - interval '1 second' where id = ${id}`;
  await sql`select private.sweep_matches()`;
  assertEquals((await sql`select status, end_reason from matches where id = ${id}`)[0], { status: "encerrada", end_reason: "tempo" });
  const [me] = await newPlayers(1);
  await clearQueue();
  const waiting = await quick(me);
  await sql`update private.match_live set seen_at = clock_timestamp() - interval '2 minutes' where match_id = ${waiting.id}`;
  await sql`select private.sweep_matches()`;
  assertEquals((await sql`select status from matches where id = ${waiting.id}`)[0].status, "cancelada");
});

Deno.test("avisos em tempo real chegam ao adversário e a mais ninguém", async () => {
  const [a, b, id, list] = await pair();
  const [stranger] = await newPlayers(1);
  const listen = async (player: Client) => {
    const client = createClient(API_URL, PUBLISHABLE_KEY, { auth: { persistSession: false, autoRefreshToken: false } });
    await client.realtime.setAuth(player.token!);
    const events: Json[] = [];
    const channel = client.channel(`partida-${player.id}`);
    for (const table of ["match_words", "match_players", "matches"]) {
      channel.on("postgres_changes", { event: "*", schema: "public", table }, (change) => events.push(change));
    }
    let ready = false;
    channel.on("system", {}, (message: Json) => {
      if (message.extension === "postgres_changes" && message.status === "ok") ready = true;
    });
    channel.subscribe();
    for (let i = 0; i < 200 && !ready; i++) await new Promise((resolve) => setTimeout(resolve, 50));
    assert(ready, "a assinatura não ficou pronta em 10 segundos");
    return { events, stop: () => client.realtime.disconnect() };
  };
  const [opponent, outsider] = await Promise.all([listen(b), listen(stranger)]);
  // Procura o aviso esperado: a assinatura também pode trazer mudanças feitas logo antes dela.
  const receives = async (what: string, test: (event: Json) => boolean) => {
    for (let i = 0; i < 100; i++) {
      if (opponent.events.some(test)) return;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    throw new Error(`não chegou: ${what}; vieram ${JSON.stringify(opponent.events)}`);
  };
  await claim(a, id, list[0]);
  await receives("palavra", (e) => e.table === "match_words" && e.new.letters === list[0].letters && e.new.slot === 1);
  await receives("placar", (e) => e.table === "match_players" && e.new.slot === 1 && e.new.words === 1);
  await ok(b.rpc("leave_match", { p_match: id }));
  await receives("fim", (e) => e.table === "matches" && e.new.status === "encerrada");
  assertEquals(outsider.events, []);
  await Promise.all([opponent.stop(), outsider.stop()]);
});
