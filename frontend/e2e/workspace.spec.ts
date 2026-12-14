import { expect, test } from '@playwright/test'

for (const [width, height] of [
  [1440, 900],
  [1280, 720],
  [768, 1024],
  [390, 844],
]) {
  test(`hiring workspace ${width}`, async ({ page }, info) => {
    const errors: string[] = []
    page.on('pageerror', (err) => errors.push(err.message))
    const shot = async (name: string, fullPage = false) => {
      await page.evaluate(() => document.fonts.ready)
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
      await page.screenshot({ path: info.outputPath(`${name}.png`), fullPage })
    }
    await page.setViewportSize({ width, height })
    await page.goto('/')
    const field = page.getByLabel('Hiring request')
    await expect(field).toBeVisible()
    await shot('home')
    if (width <= 768) {
      await page.getByLabel('Open navigation').click()
      await expect(page.getByRole('dialog').getByText('Guest workspace')).toBeVisible()
      await shot('navigation')
      await page.keyboard.press('Escape')
    }
    await page.getByRole('button', { name: 'Data Analyst in Bangalore' }).click()
    await expect(field).toHaveValue('Data Analyst in Bangalore')
    await field.fill(' a ')
    await expect(page.getByRole('button', { name: 'Start analysis' })).toBeDisabled()
    await field.fill('Engineer, Texas')
    await page.getByRole('switch', { name: 'Review plan' }).click()
    await shot('filled')
    await field.press('Enter')
    await expect(page.getByText('A few details first')).toBeVisible()
    const url = page.url()
    await page.reload()
    await expect(page.getByText('A few details first')).toBeVisible()
    await shot('clarify')
    await page.getByPlaceholder('Your answer').first().fill('Software Engineering')
    await page.getByPlaceholder('Your answer').last().fill('Austin')
    await page.getByText('Continue').click()
    await page.getByLabel('Target postings').fill('25')
    await page.getByLabel('Job titles').fill('Software Engineer\nEngineer, Payments')
    await shot('plan')
    await page.getByText('Approve and search').click()
    await expect(page.getByText('Analysing your market')).toBeVisible()
    await shot('progress')
    await expect(page.getByText('Compensation', { exact: true })).toBeVisible()
    expect(page.url()).toBe(url)
    await shot('report', true)
    await page.getByRole('button', { name: /Median annual midpoint \$/ }).click()
    await expect(page.getByRole('heading', { name: /25 supporting postings/ })).toBeVisible()
    await shot('evidence')
    await page.keyboard.press('Escape')
    await page.getByRole('button', { name: 'SQL 24 · 75%', exact: true }).click()
    await expect(page.getByRole('dialog').getByText(/Extracted terms: .*SQL/).first()).toBeVisible()
    await page.keyboard.press('Escape')
    for (const format of ['JSON', 'Markdown']) {
      await page.getByText('Export').click()
      const [download] = await Promise.all([
        page.waitForEvent('download'),
        page.getByText(`Download ${format}`).click(),
      ])
      expect(download.suggestedFilename()).toBe(format === 'JSON' ? 'brief.json' : 'brief.md')
      const text = await (await download.createReadStream()).toArray()
      const content = Buffer.concat(text).toString()
      if (format === 'JSON') {
        const brief = JSON.parse(content)
        expect(brief.notes.plan.titles).toEqual(['Software Engineer', 'Engineer, Payments'])
        expect(brief.compensation.median).toBe(116000)
      } else expect(content).toContain('USD 116,000.00')
      await expect(page.getByText(`Download ${format}`)).toBeHidden()
    }
    await page.getByRole('button', { name: 'New analysis' }).last().click()
    await page.getByLabel('Dark theme').click()
    await shot('dark')
    await field.fill('Limited')
    await field.press('Enter')
    await expect(page.getByText('No comparable salaries were disclosed in this currency.')).toBeVisible({
      timeout: 10000,
    })
    await shot('limited', true)
    await page.getByRole('button', { name: 'New analysis' }).last().click()
    await field.fill('Failure')
    await field.press('Enter')
    await expect(page.getByRole('alert')).toHaveText('Test provider unavailable.')
    await shot('error')
    expect(errors).toEqual([])
  })
}
