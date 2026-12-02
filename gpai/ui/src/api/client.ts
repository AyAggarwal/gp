import createClient from "openapi-fetch";
import type { paths } from "./schema";
import { token } from "@/lib/auth";

// The API's client: every call in the screens goes through this, carrying the signed-in person's bearer token.
export const api = createClient<paths>({ baseUrl: "" });

api.use({
  onRequest: async ({ request }) => {
    request.headers.set("Authorization", `Bearer ${await token()}`);
    return request;
  },
});
