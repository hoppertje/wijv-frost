import { describe, expect, it } from "vitest";

import { ApiError, fetchStatus } from "../../src/frontend/src/api";
import { nl } from "../../src/frontend/src/strings";

function fakeFetch(status: number, body: unknown): typeof fetch {
  return () => Promise.resolve(new Response(JSON.stringify(body), { status }));
}

describe("fetchStatus", () => {
  it("returns status and version", async () => {
    const result = await fetchStatus(fakeFetch(200, { status: "ok", version: "0.1.0" }));
    expect(result).toEqual({ status: "ok", version: "0.1.0" });
  });

  it("calls the relative api/status URL", async () => {
    let called = "";
    const spy: typeof fetch = (input) => {
      called = typeof input === "string" ? input : "";
      return Promise.resolve(new Response(JSON.stringify({ status: "ok", version: "1" })));
    };
    await fetchStatus(spy);
    expect(called).toBe("api/status");
  });

  it("rejects on an HTTP error", async () => {
    await expect(fetchStatus(fakeFetch(500, {}))).rejects.toBeInstanceOf(ApiError);
  });

  it("rejects on an unexpected body", async () => {
    await expect(fetchStatus(fakeFetch(200, { status: "ok" }))).rejects.toBeInstanceOf(ApiError);
  });
});

describe("Dutch strings", () => {
  it("formats the version lines", () => {
    expect(nl.backendVersion("0.1.0")).toBe("Add-on versie 0.1.0");
    expect(nl.frontendVersion("0.1.0")).toBe("Webpagina versie 0.1.0");
  });
});
