import { describe, expect, it } from "vitest";

import { ApiError } from "../../src/frontend/src/api";
import {
  dispositionFileName,
  downloadCsv,
  exportCsvUrl,
  exportFileName,
} from "../../src/frontend/src/export";

const T0 = Date.UTC(2025, 0, 6, 11, 0) / 1000; // 12:00 in Amsterdam
const target = { dashboard: "koeling", panel: "vloer 1", from: T0, to: T0 + 86400 };

describe("panel export", () => {
  it("builds a relative CSV URL with the chart resolution", () => {
    const url = exportCsvUrl(target, ["a", "b"], "raw");
    expect(url.startsWith("api/export.csv?")).toBe(true);
    const q = new URLSearchParams(url.split("?")[1]);
    expect(q.get("sensors")).toBe("a,b");
    expect(q.get("from")).toBe(String(T0));
    expect(q.get("bucket")).toBe("raw");
    expect(q.get("panel")).toBe("vloer 1");
    expect(new URLSearchParams(exportCsvUrl(target, ["a"]).split("?")[1]).has("bucket")).toBe(false);
  });

  it("names the PNG like the backend names the CSV (local times)", () => {
    expect(exportFileName(target, "Europe/Amsterdam", "png")).toBe(
      "wijv_koeling_vloer_1_20250106-1200_20250107-1200.png",
    );
    expect(exportFileName({ ...target, dashboard: "" }, "UTC", "png")).toBe(
      "wijv_vloer_1_20250106-1100_20250107-1100.png",
    );
  });

  it("reads the file name from Content-Disposition", () => {
    expect(dispositionFileName('attachment; filename="wijv_x.csv"')).toBe("wijv_x.csv");
    expect(dispositionFileName(null)).toBeUndefined();
  });

  it("rejects with the Dutch message of an error response", async () => {
    const fake = (() =>
      Promise.resolve(
        new Response(JSON.stringify({ error: "too_large", message: "Te groot" }), { status: 400 }),
      )) as unknown as typeof fetch;
    await expect(downloadCsv("api/export.csv", fake)).rejects.toEqual(new ApiError("Te groot"));
  });
});
