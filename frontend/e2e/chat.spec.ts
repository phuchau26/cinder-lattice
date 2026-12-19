import { test, expect } from "@playwright/test";
const url =
  "https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns";

test("desktop keyboard send, loading guard, sources, copy and new chat", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  let requests = 0;
  await page.route("**/api/chat", async (route) => {
    requests++;
    await new Promise((resolve) => setTimeout(resolve, 250));
    await route.fulfill({
      json: {
        answer: `- Open **Files/Assets**, then **Apps**.\n- Choose the **YouTube** app.\n- Paste the video URL and name your asset.\n- Set playback options if needed.\n- Save and assign the asset to your screen.\n\nArticle URL: ${url}`,
        citations: [{ title: "How to Use YouTube with OptiSigns", url }],
      },
    });
  });
  await page.goto("/");
  await page.getByRole("textbox").fill("How do I add a YouTube video?");
  await page.getByRole("textbox").press("Enter");
  await expect(page.getByRole("status")).toBeVisible();
  await page.getByRole("textbox").press("Enter");
  const source = page.getByRole("link", { name: /How to Use YouTube/ });
  await expect(source).toHaveAttribute("href", url);
  await expect(source).toHaveAttribute("target", "_blank");
  await page.getByRole("button", { name: "Copy response" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain(
    `Article URL: ${url}`,
  );
  expect(requests).toBe(1);
  await page.screenshot({
    path: "test-results/desktop-preview.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "New Conversation" }).click();
  await expect(
    page.getByRole("heading", { name: /Hi, I’m OptiBot/ }),
  ).toBeVisible();
});

test("mobile stays within viewport and retry preserves the question", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let requests = 0;
  await page.route("**/api/chat", async (route) => {
    requests++;
    await route.fulfill(
      requests === 1
        ? { status: 503, json: { detail: "Unavailable" } }
        : {
            json: {
              answer:
                "I could not find support for that in the uploaded documentation.",
              citations: [],
            },
          },
    );
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Open sidebar" }).click();
  await expect(page.getByText("Support User")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByText("Support User")).not.toBeVisible();
  await page.getByRole("button", { name: "Open sidebar" }).click();
  await page.getByRole("button", { name: "Close sidebar" }).click();
  await page
    .getByRole("button", { name: "How do I add a YouTube video?" })
    .click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(
    page.getByText(
      "I could not find support for that in the uploaded documentation.",
    ),
  ).toBeVisible();
  await expect(page.getByLabel("Your message")).toHaveCount(1);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(requests).toBe(2);
});
