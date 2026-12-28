import { expect, test } from '@playwright/test';
import { RED, createDrill, signIn, signInAsAdmin, uniqueName } from './support';

test.use({ viewport: { width: 390, height: 844 }, isMobile: true });

const noHorizontalScroll = (page: import('@playwright/test').Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test('operator pages fit a phone and the menu opens', async ({ page }) => {
  await signInAsAdmin(page);
  for (const path of ['/app/', '/app/exercises', '/app/organizations', '/app/players', '/app/mission-control', '/app/settings']) {
    await page.goto(path);
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    expect(await noHorizontalScroll(page), path).toBeLessThanOrEqual(1);
  }
  await page.getByRole('tab', { name: 'Updates' }).click(); // the last tab: the bar scrolls
  await expect(page.getByRole('tab', { name: 'Updates' })).toBeInViewport({ ratio: 0.9 });
  await page.getByRole('button', { name: 'Toggle navigation' }).click();
  await expect(page.getByRole('dialog', { name: 'Navigation' })).toBeVisible();
});

test('the player mission screen fits a phone', async ({ page }) => {
  await signIn(page, RED);
  await expect(page).toHaveURL(/\/app\/mission$/);
  expect(await noHorizontalScroll(page)).toBeLessThanOrEqual(1);
});

test('on a phone an exercise opens in place of the list, and Back returns to it', async ({ page, request }) => {
  const title = uniqueName('Phone');
  await createDrill(request, title);
  await signInAsAdmin(page);
  await page.goto('/app/exercises');
  const row = page.getByRole('button', { name: new RegExp(title) });
  await row.click();
  await expect(page.getByRole('heading', { name: title })).toBeInViewport();
  await expect(row).toBeHidden();
  expect(await noHorizontalScroll(page)).toBeLessThanOrEqual(1);
  await page.getByRole('button', { name: 'All exercises' }).click();
  await expect(row).toBeVisible();
  await row.click();
  await expect(row).toBeHidden();
  await page.goBack();
  await expect(row).toBeVisible();
});
