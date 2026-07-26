import { expect, test } from '@playwright/test'

const pages = [
  { path: '/', marker: '模型证据剖面' },
  { path: '/runs/autonomous_round_001', marker: '模型证据矩阵' },
  { path: '/candidates/stable_casefold_empty_fields_sort', marker: '关联评测证据' },
]

for (const viewport of [{ width: 1440, height: 1000 }, { width: 390, height: 844 }]) {
  for (const pageCase of pages) {
    test(`${pageCase.path} fits ${viewport.width}px`, async ({ page }) => {
      const errors: string[] = []
      page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
      await page.setViewportSize(viewport)
      await page.goto(pageCase.path)
      await expect(page.getByText(pageCase.marker, { exact: true })).toBeVisible()
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
      expect(overflow).toBe(false)
      expect(errors).toEqual([])
    })
  }
}
