import { redeemBuyerCode, sendBuyerCode } from "../../src/identity/buyer";
import type { Env } from "../../src/types";

const cookiePair = (header: string) => header.split(";")[0]!;

/** Sign in through the real code exchange. Returns the session cookie. */
export async function buyerCookie(env: Env, email = "parent@family.example"): Promise<string> {
  let code = "";
  const sent = await sendBuyerCode(new Request("https://x.example"), env, email, async (c) => { code = c; });
  if (sent.status !== "sent") throw Error(sent.status);
  const session = await redeemBuyerCode(new Request("https://x.example", { headers: { cookie: cookiePair(sent.cookie) } }), env, code);
  return cookiePair(session!.cookies[0]!);
}

/** The same checkout request from a signed-in parent who ticked the box. */
export async function asBuyer(env: Env, req: Request, email?: string): Promise<Request> {
  const headers = new Headers(req.headers);
  headers.set("cookie", await buyerCookie(env, email));
  headers.set("content-type", "application/x-www-form-urlencoded");
  const body = new URLSearchParams();
  for (const [name, value] of await req.formData()) body.set(name, String(value));
  body.set("adult", "yes");
  return new Request(req.url, { method: "POST", headers, body: body.toString() });
}
