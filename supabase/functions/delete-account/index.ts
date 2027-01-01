/** Apaga a conta e tudo o que é dela. Corpo: {confirm: "apagar"}, para nunca ser por engano. */
import { ApiError, deleteUser, rpc, serve } from "../_shared/http.ts";
import { isObject } from "../_shared/validation.ts";

serve(async (userId, body) => {
  if (!isObject(body) || body.confirm !== "apagar") throw new ApiError(400, "pedido_invalido");
  await rpc("service_leave_all", { p_user: userId });
  await deleteUser(userId);
  return { deleted: true };
});
