import { expect, test } from "@playwright/test";

test("初始化前停用解鎖表單，Enter 不會把密碼帶進網址", async ({ page }) => {
  const sample = "graphvoice-test-only-123";
  const urls: string[] = [];
  page.on("request", request => urls.push(request.url()));
  page.on("framenavigated", frame => urls.push(frame.url()));

  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/_next/static/**", async route => {
    if (route.request().resourceType() === "script") await gate;
    await route.continue();
  });
  const input = page.getByLabel("工作台密碼");
  const button = page.getByRole("button", { name: "解鎖工作台" });
  try {
    await page.goto("/unlock", { waitUntil: "commit" });
    await expect(page.locator("form")).toHaveAttribute("method", "post");
    await expect(page.locator("form")).toHaveAttribute("aria-busy", "true");
    await expect(page.getByRole("status")).toContainText("正在載入");
    expect(await input.getAttribute("name")).toBeNull();
    await expect(input).toBeDisabled();
    await expect(button).toBeDisabled();
    await page.keyboard.press("Tab");
    await page.keyboard.type(sample);
    await page.keyboard.press("Enter");
    await expect(input).toHaveValue("");
    await expect(page).toHaveURL(/\/unlock$/);
  } finally {
    release();
  }

  await expect(input).toBeEnabled();
  await expect(button).toBeEnabled();
  await expect(page.locator("form")).toHaveAttribute("aria-busy", "false");
  await input.fill(sample);
  await input.press("Enter");
  await expect(input).toHaveValue("");
  expect([...urls, page.url()].some(url => decodeURIComponent(url).includes(sample))).toBe(false);
});
