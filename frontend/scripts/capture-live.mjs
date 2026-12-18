// Explicit opt-in live verification. No request interception or mocked responses.
// Requires a built frontend and the configured FastAPI server on localhost:8000.
import { chromium, expect } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const root = new URL("../../", import.meta.url);
const browser = await chromium.launch();
const evidence = { verified_at: new Date().toISOString(), checks: [] };
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
    deviceScaleFactor: 1,
    reducedMotion: "reduce",
  });
  await page.goto("http://127.0.0.1:8000");
  async function ask(question) {
    const response = page.waitForResponse(
      (r) => r.url().endsWith("/api/chat") && r.request().method() === "POST",
      { timeout: 100_000 },
    );
    await page.getByRole("textbox").fill(question);
    await page.getByRole("textbox").press("Enter");
    const result = await response;
    expect(result.status()).toBe(200);
    const body = await result.json();
    await expect(
      page.getByRole("button", { name: "Copy response" }),
    ).toBeVisible();
    evidence.checks.push({ question, ...body });
    return body;
  }
  const youtube = await ask("How do I add a YouTube video?");
  expect(youtube.answer).toMatch(/YouTube/i);
  expect(youtube.answer).toMatch(/Files|Assets|Apps/i);
  expect(youtube.citations.length).toBeGreaterThan(0);
  expect(youtube.citations.length).toBeLessThanOrEqual(3);
  const source = youtube.citations.find((c) =>
    /\/360051014713(?:-|\/|$)/.test(c.url),
  );
  expect(source).toBeTruthy();
  await expect(
    page
      .getByRole("link", { name: /How to Use YouTube with OptiSigns/ })
      .first(),
  ).toHaveAttribute("href", source.url);
  await page.evaluate(() => document.fonts.ready);
  await mkdir(new URL("docs/screenshots/", root), { recursive: true });
  await page.screenshot({
    path: fileURLToPath(
      new URL("docs/screenshots/youtube-answer-web.png", root),
    ),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole("button", { name: "New Conversation" }).click();
  const unrelated = await ask(
    "Give me a recipe for chocolate cake. This is unrelated to OptiSigns.",
  );
  expect(unrelated.answer).toBe(
    "I couldn't find sufficient support in the uploaded OptiSigns documentation to answer that question.",
  );
  expect(unrelated.citations).toEqual([]);
  console.log(
    "Live YouTube answer/source and out-of-scope refusal verified. Actual web screenshot captured.",
  );
} finally {
  await mkdir(new URL("data/web/", root), { recursive: true });
  await writeFile(
    new URL("data/web/live-verification.json", root),
    JSON.stringify(evidence, null, 2),
  );
  await browser.close();
}
