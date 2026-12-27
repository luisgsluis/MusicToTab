import { expect, test, type Page } from "@playwright/test";
import { installMusicToTabMocks, PROJECT_ID, SCORE_BARS } from "./fixtures/music-to-tab";

async function openSong(page: Page) {
  await installMusicToTabMocks(page, { initialJobs: [] });
  await page.goto(`/projects/${PROJECT_ID}?view=prepare`);
  await page.locator(".song-row").first().waitFor({ state: "visible" });
}

async function expectInsideViewport(page: Page, selector: string) {
  const box = await page.locator(selector).boundingBox();
  const viewport = page.viewportSize();
  expect(box).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(-1);
  expect(box!.y).toBeGreaterThanOrEqual(-1);
  expect(box!.x + box!.width).toBeLessThanOrEqual(viewport!.width + 1);
  expect(box!.y + box!.height).toBeLessThanOrEqual(viewport!.height + 1);
}

test("«Now I want…» y «I want to change…» están en todas las vistas", async ({ page }) => {
  await installMusicToTabMocks(page);
  for (const view of ["prepare", "audio", "midi", "jobs"]) {
    await page.goto(`/projects/${PROJECT_ID}?view=${view}`);
    await expect(page.getByRole("button", { name: "Now I want…" })).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole("button", { name: "I want to change…" })).toBeInViewport({ ratio: 1 });
  }
});

test("pide un resultado sabiendo qué falta y cuánto tarda", async ({ page }) => {
  await openSong(page);
  await page.getByRole("button", { name: "Now I want…" }).click();
  const dialog = page.getByRole("dialog", { name: "Now I want…" });
  await expect(dialog.locator(".request-plan li")).toHaveCount(3);
  await expect(dialog.locator(".request-plan li").first()).toContainText("Ready");
  await expectInsideViewport(page, ".request-dialog");

  const sent = page.waitForRequest((r) => r.url().endsWith("/requests") && r.method() === "POST");
  await dialog.getByRole("button", { name: "Create it · ~9 min" }).click();
  expect((await sent).postDataJSON()).toMatchObject({ goal: "piano", use_vocals: true });
  await expect(dialog).toBeHidden();
});

test("toca con la partitura: un compás de entrada y dos líneas a la vista", async ({ page }) => {
  await openSong(page);
  await page.getByRole("button", { name: /^Play along with/ }).first().click();
  const reader = page.getByRole("dialog", { name: /^Play along with/ });
  const lines = reader.locator(".play-along-line");
  await expect(lines.first().locator("svg")).toBeVisible({ timeout: 30_000 });
  await expectInsideViewport(page, ".play-along");

  const shown = () =>
    lines.evaluateAll((items) => {
      const stage = document.querySelector(".play-along-stage")!.getBoundingClientRect();
      return items.flatMap((item, index) => {
        const box = item.getBoundingClientRect();
        const inside = box.top >= stage.top - 1 && box.bottom <= stage.bottom + 1;
        return getComputedStyle(item).visibility === "visible" && inside ? [index] : [];
      });
    });
  expect(await lines.count()).toBeGreaterThan(2);
  expect(await shown()).toEqual([0, 1]);

  // El compás de entrada va en su franja: la barra de la partitura espera.
  await reader.getByRole("button", { name: "▶ Play" }).click();
  await expect(reader.locator(".play-along-count.is-active")).toBeVisible();
  await expect(reader.locator(".play-along-head")).toHaveCSS("opacity", "0");
  await expect(reader.getByText(`Bar 1 of ${SCORE_BARS}`)).toBeVisible();
  await expect(reader.locator(".play-along-count.is-active")).toHaveCount(0);
  await expect(reader.locator(".play-along-head")).toHaveCSS("opacity", "1");
  await expect(reader.getByText(`Bar 3 of ${SCORE_BARS}`)).toBeVisible();

  await reader.getByRole("button", { name: "❚❚ Pause" }).click();
  await expect(reader.getByRole("button", { name: "▶ Play" })).toBeVisible();
  // En la segunda línea se ven la segunda y la tercera.
  await lines.nth(1).click({ position: { x: 60, y: 20 } });
  await expect.poll(shown).toEqual([1, 2]);

  await page.keyboard.press("Escape");
  await expect(reader).toBeHidden();
});
