/** O Supabase local só entrega a chave antiga às funções; projetos novos entregam a `sb_secret_…`. */
import { assertEquals } from "@std/assert";
import { API_URL, Client, newPlayers, ok, sql } from "./support.ts";

async function runWith(env: Record<string, string>, name: string, player: Client, body: unknown): Promise<unknown> {
  const probe = Deno.listen({ hostname: "127.0.0.1", port: 0 });
  const { port } = probe.addr;
  probe.close();
  const child = new Deno.Command(Deno.execPath(), {
    args: ["run", "--quiet", "--no-config", "--allow-env", "--allow-net", `../functions/${name}/index.ts`],
    cwd: new URL(".", import.meta.url),
    env: { ...env, SUPABASE_URL: API_URL, DENO_SERVE_ADDRESS: `tcp:127.0.0.1:${port}`, NO_PROXY: "127.0.0.1" },
    clearEnv: true, stdout: "null", stderr: "null",
  }).spawn();
  try {
    for (let i = 0; i < 100; i++) {
      await new Promise((resolve) => setTimeout(resolve, 50));
      const response = await fetch(`http://127.0.0.1:${port}`, {
        method: "POST", headers: { authorization: `Bearer ${player.token}` }, body: JSON.stringify(body),
      }).catch(() => null);
      if (response) return [response.status, await response.json()];
    }
    throw new Error("a função não respondeu");
  } finally {
    child.kill();
    await child.status;
  }
}

Deno.test("as funções trabalham com a chave nova e com a antiga", async () => {
  const keys: Record<string, string>[] = [
    { SUPABASE_SECRET_KEYS: JSON.stringify({ default: Deno.env.get("SECRET_KEY") }) },
    { SUPABASE_SERVICE_ROLE_KEY: Deno.env.get("SERVICE_ROLE_KEY")! },
  ];
  await Promise.all((await newPlayers(2)).map(async (player, i) => {
    await ok(player.rpc("current_match"));
    // Apagar a conta usa os três caminhos: conferir o login, chamar o banco e administrar contas.
    assertEquals(await runWith(keys[i], "delete-account", player, { confirm: "apagar" }), [200, { deleted: true }]);
    assertEquals((await sql`select 1 from auth.users where id = ${player.id}`).length, 0);
  }));
});
