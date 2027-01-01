/** Recompensas pagas uma vez só, compras sem cobrança dupla e nomes aceitáveis. */
import { assertEquals } from "@std/assert";
import { assertBooksBalance, type Client, newPlayers, ok, refused, sql } from "./support.ts";

const grant = (player: Client, id: string, xp: number, coins: number) =>
  sql`select private.grant_reward(${player.id}, 'jogo', ${id}, ${xp}, ${coins}) as paid`.then((r) => r[0].paid);

Deno.test("a mesma recompensa pedida vinte vezes ao mesmo tempo é paga uma", async () => {
  const [me] = await newPlayers(1);
  const paid = await Promise.all(Array.from({ length: 20 }, () => grant(me, "mesma", 100, 10)));
  assertEquals(paid.filter(Boolean).length, 1);
  const stats = await me.stats();
  assertEquals([stats.xp, stats.coins, stats.level], [100, 10, 2]);
  await assertBooksBalance(me);
});

Deno.test("nível segue a curva 50·L·(L−1)", async () => {
  const rows = await sql`select l, private.level_for_xp(50 * l * (l - 1)) as exact,
    private.level_for_xp(50 * l * (l - 1) - 1) as before from generate_series(2::bigint, 3000) l`;
  for (const r of rows) assertEquals([r.exact, r.before], [Number(r.l), Number(r.l) - 1]);
  assertEquals((await sql`select private.level_for_xp(0) as l`)[0].l, 1);
});

Deno.test("comprar duas vezes ao mesmo tempo cobra uma", async () => {
  const [me] = await newPlayers(1);
  await grant(me, "saldo", 0, 400);
  const replies = await Promise.all(Array.from({ length: 8 }, () => ok(me.rpc("purchase_item", { p_item: "coruja" }))));
  assertEquals(replies.filter((r) => r.purchased).length, 1);
  assertEquals((await me.stats()).coins, 250);
  await assertBooksBalance(me);
});

Deno.test("dois itens ao mesmo tempo nunca deixam o saldo negativo", async () => {
  const [me] = await newPlayers(1);
  await grant(me, "saldo", 0, 300);
  const replies = await Promise.all(["tucano", "foguete", "lavanda"].map((p_item) => me.rpc("purchase_item", { p_item })));
  assertEquals(replies.map((r) => r.status).sort(), [200, 400, 400]);
  assertEquals((await me.stats()).coins, 0);
  assertEquals((await me.rest("GET", "player_items")).body.length, 1);
  await assertBooksBalance(me);
});

Deno.test("a loja recusa o que não pode vender e só equipa o que é do jogador", async () => {
  const [me] = await newPlayers(1);
  await refused(me.rpc("purchase_item", { p_item: "coroa" }), "moedas_insuficientes");
  await refused(me.rpc("purchase_item", { p_item: "lupa" }), "item_indisponivel");
  await refused(me.rpc("purchase_item", { p_item: "nao-existe" }), "item_indisponivel");
  await refused(me.rpc("equip_item", { p_item: "coroa" }), "item_nao_possuido");
  await ok(me.rpc("equip_item", { p_item: "estrela" }));
  await grant(me, "saldo", 0, 200);
  await ok(me.rpc("purchase_item", { p_item: "menta" }));
  await ok(me.rpc("equip_item", { p_item: "menta" }));
  const { body } = await me.rest("GET", "profiles?select=avatar,palette");
  assertEquals(body, [{ avatar: "estrela", palette: "menta" }]);
});

Deno.test("medalhas saem na hora certa e uma vez só", async () => {
  const [me] = await newPlayers(1);
  await sql`update player_stats set words_found = 1000, match_wins = 1 where user_id = ${me.id}`;
  const award = async () =>
    (await sql`select private.award_achievements(${me.id}) as a`)[0].a.map((a: { id: string; medal: string }) => `${a.id}:${a.medal}`);
  assertEquals(await award(), ["palavras:bronze", "palavras:prata", "duelos:bronze"]);
  assertEquals(await award(), []);
  assertEquals((await me.stats()).coins, 20 + 60 + 20);
  await assertBooksBalance(me);
});

Deno.test("toda conquista mede uma coluna que existe", async () => {
  const missing = await sql`select metric from achievements where metric not in
    (select column_name from information_schema.columns where table_schema = 'public' and table_name = 'player_stats')`;
  assertEquals(missing.length, 0);
});

Deno.test("nomes: aceita os comuns e recusa ofensas disfarçadas", async () => {
  const [me] = await newPlayers(1);
  assertEquals(await ok(me.rpc("rename_player", { p_name: "  José   da Silva " })), "José da Silva");
  for (const name of ["Computador", "Picasso", "Manu_2010", "Ana-Lú", "João Pinto", "Zé"]) {
    if (name.length < 3) await refused(me.rpc("rename_player", { p_name: name }), "nome_invalido");
    else await ok(me.rpc("rename_player", { p_name: name }));
  }
  for (const name of ["Puta", "P.u.t.o", "m3rd4", "Pôrra louca", "Admin", "Suporte 01", "word hunter", "xx porra"]) {
    await refused(me.rpc("rename_player", { p_name: name }), "nome_proibido");
  }
  for (const name of ["", "ab", "a".repeat(21), "<b>oi</b>", "ola\u202Eolo", "😀😀😀", "joao@casa.com"]) {
    await refused(me.rpc("rename_player", { p_name: name }), "nome_invalido");
  }
});
