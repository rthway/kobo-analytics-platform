import { expect, test, type Page } from "@playwright/test";

const { E2E_EMAIL = "", E2E_PASSWORD = "", E2E_WORKBOOK = "", E2E_SHOTS } = process.env;

async function signIn(page: Page) {
  await page.goto("/");
  await page.getByLabel("Email").fill(E2E_EMAIL);
  await page.getByLabel("Password").fill(E2E_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
}
const shot = async (page: Page, name: string) => {
  if (E2E_SHOTS) await page.screenshot({ path: `${E2E_SHOTS}/${name}-${test.info().project.name}.png`, fullPage: true });
};

test("import, explore and download", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Data Import" }).click();
  const template = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download template" }).click();
  expect((await template).suggestedFilename()).toBe("nutrition-import-template.xlsx");
  await page.getByLabel(/Choose an .xlsx/).setInputFiles(E2E_WORKBOOK);
  await expect(page.getByLabel("Column for weight")).toHaveValue("weight", { timeout: 20_000 });
  await page.getByLabel(/Only the columns I choose/).check();
  await expect(page.getByRole("button", { name: "Confirm matches and preview" })).toBeDisabled();
  await page.getByLabel("Update weight").check();
  await shot(page, "matching");
  await page.getByLabel(/All matched columns/).check();
  await page.getByRole("button", { name: "Confirm matches and preview" }).click();
  await expect(page.getByRole("heading", { name: "Preview" })).toBeVisible({ timeout: 20_000 });
  await shot(page, "import");
  await page.getByRole("button", { name: "Import 2 submissions" }).click();
  await expect(page.getByRole("heading", { name: "Import finished" })).toBeVisible({ timeout: 20_000 });

  await page.getByRole("link", { name: "Data Explorer" }).click();
  await page.getByLabel("Search", { exact: true }).fill("Synthetic Child 2");
  await expect(page.getByRole("region", { name: "Children" })).toContainText("Synthetic Child 2");
  for (const rows of ["500", "100000"]) {
    await page.getByLabel("Rows per page").selectOption(rows);
    await expect(page.locator('[aria-busy="false"]')).toBeVisible();
    await expect(page.getByRole("region", { name: "Children" })).toContainText("Synthetic Child 2");
  }
  await page.getByLabel("Screening status").selectOption("normal");
  await page.getByLabel("From date (BS)").click();
  await page.getByLabel("Year (BS)").selectOption("2082");
  await page.getByLabel("Month", { exact: true }).selectOption("9");
  await shot(page, "bs-picker");
  await page.getByRole("button", { name: /^21 Poush 2082 BS/ }).click();
  await expect(page).toHaveURL(/date_from=2026-01-05/);
  await page.getByRole("button", { name: "Download" }).click();
  await page.getByRole("group", { name: "All columns" }).getByRole("menuitem", { name: "CSV" }).click();
  // Newest first: row 0 is the header. Older downloads may be listed below it.
  const save = page.getByRole("region", { name: "Your downloads" }).getByRole("row").nth(1).getByRole("button", { name: "Save file" });
  await expect(save).toBeVisible({ timeout: 30_000 });
  const [file] = await Promise.all([page.waitForEvent("download"), save.click()]);
  expect(file.suggestedFilename()).toMatch(/^children-.*-BS\.csv$/);

  await page.getByRole("link", { name: "Audit Logs" }).click();
  await expect(page.getByRole("region", { name: "Audit log" })).toContainText("export.downloaded");
});

test("the session survives a reload and ends on sign-out", async ({ page }) => {
  await signIn(page);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await page.goto("/data");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("responsive: every page fits the screen and logs no errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && !m.text().includes("401") && errors.push(m.text()));
  await signIn(page);
  for (const path of ["", "data", "analytics", "reports", "import", "imports", "users", "organizations", "audit", "settings"]) {
    await page.goto(`/${path}`);
    await expect(page.locator("h1")).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "Loading" })).toHaveCount(0, { timeout: 15_000 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, `/${path} scrolls sideways`).toBeLessThanOrEqual(0);
    await shot(page, path || "dashboard");
  }
  if (await page.getByRole("button", { name: "Open menu" }).isVisible()) {
    await page.getByRole("button", { name: "Open menu" }).click();
    await page.getByRole("link", { name: "Analytics" }).click();
    await expect(page.getByRole("heading", { name: "Analytics" })).toBeVisible();
  }
  expect(errors).toEqual([]);
});
