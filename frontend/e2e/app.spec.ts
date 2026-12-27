import { expect, test as base, type APIRequestContext } from '@playwright/test'

// A test fails when its page throws.
const test = base.extend({
  page: async ({ page }, run) => {
    const errors: string[] = []
    page.on('pageerror', (error) => errors.push(error.message))
    await run(page)
    expect(errors).toEqual([])
  },
})

/** The path of the demo repository, which is scanned if it is not there yet. */
async function demo(request: APIRequestContext): Promise<string> {
  const repo = await (await request.post('/api/v1/repositories', { data: { url: 'https://github.com/octo/demo' } })).json()
  const state = async () => (await (await request.get(`/api/v1/repositories/${repo.id}`)).json()).latest_analysis?.status
  if ((await state()) !== 'completed') {
    await request.post(`/api/v1/repositories/${repo.id}/analyses`, { data: {} })
    await expect.poll(state, { timeout: 20_000 }).toBe('completed')
  }
  return `/repositories/${repo.id}`
}

test('connects a repository and explains the system', async ({ page, request }) => {
  await request.delete(`/api/v1${await demo(request)}`)
  await page.goto('/')
  await page.getByLabel('GitHub repository').fill('https://github.com/octo/demo')
  await page.getByRole('button', { name: 'Analyze repository' }).click()
  const system = page.locator('.system')
  await expect(system).toContainText('PostgreSQL', { timeout: 20_000 })
  await expect(system).toContainText('Backend')
})

test('answers about the box that was clicked on the map', async ({ page, request }) => {
  await page.goto(`${await demo(request)}/architecture`)
  await page.getByRole('button', { name: 'How to read the map' }).click()
  await expect(page.getByRole('heading', { name: 'How to read the map' })).toBeVisible()
  await page.keyboard.press('Escape')

  await page.locator('.box', { hasText: 'PostgreSQL' }).click()
  await expect(page.locator('.asking')).toContainText('About PostgreSQL')
  await page.getByPlaceholder('Ask about PostgreSQL').fill('What is this for?')
  await page.keyboard.press('Enter')
  await expect(page.locator('.flow-thread')).toContainText('The answer starts at the first piece of evidence.')
  await expect(page.locator('.told-boxes [data-lit=true]')).toHaveText(['web', 'Backend'])
})

test('opens a file and shows its source', async ({ page, request }) => {
  await page.goto(`${await demo(request)}/code`)
  await page.getByLabel('Find a file or definition').fill('read_notes')
  await page.getByRole('option', { name: /read_notes/ }).first().click()
  await expect(page.getByRole('region', { name: 'Source code' })).toContainText('def read_notes():')
})

test('follows a route to the code behind it', async ({ page, request }) => {
  await page.goto(`${await demo(request)}/flows`)
  await page.getByRole('button', { name: /GET.*\/api\/notes/ }).click()
  await expect(page.locator('main')).toContainText('list_notes')
  await expect(page.locator('main')).toContainText('read_notes')
})

test('shows what a change reaches', async ({ page, request }) => {
  await page.goto(`${await demo(request)}/impact`)
  await page.getByLabel('What do you want to change?').fill('read_notes')
  await page.getByRole('option', { name: /read_notes/ }).first().click()
  await expect(page.locator('main')).toContainText('Changing read_notes reaches')
  await expect(page.locator('main')).toContainText('list_notes')
})

test('the assistant answers with its sources', async ({ page, request }) => {
  await page.goto(`${await demo(request)}/assistant`)
  await page.getByLabel('Your question').fill('What happens if I change read_notes?')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('region', { name: 'Conversation' })).toContainText(/The answer starts|Changing read_notes/)
})

test('a flow is still there after a visit to the Assistant', async ({ page, request }) => {
  await page.goto(`${await demo(request)}/flows`)
  const menu = page.getByRole('navigation', { name: 'Main' })
  await page.getByLabel('Ask how a feature works').fill('How do notes load?')
  await page.getByRole('button', { name: 'Show the flow' }).click()
  const step = page.locator('.step-details h2')
  await expect(page.getByRole('heading', { name: 'How notes load' })).toBeVisible()
  await page.getByRole('button', { name: 'Step 2: Read the notes' }).click()
  await expect(step).toContainText('Read the notes')

  await menu.getByRole('link', { name: 'Assistant' }).click()
  await page.getByLabel('Your question').fill('how do notes load')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('link', { name: 'Show as a diagram' })).toBeVisible()
  await menu.getByRole('link', { name: 'Execution flows' }).click()
  await expect(page.getByRole('heading', { name: 'How notes load' })).toBeVisible()
  await expect(step).toContainText('Read the notes')
  // The answer to the same question is next to the diagram.
  await expect(page.locator('.told-before')).toContainText('The answer starts at the first piece of evidence.')

  await menu.getByRole('link', { name: 'Assistant' }).click()
  await expect(page.getByRole('region', { name: 'Conversation' })).toContainText('The answer starts')
  await page.getByRole('link', { name: 'Show as a diagram' }).click()
  await expect(page.getByRole('heading', { name: 'How notes load' })).toBeVisible()
})

test('an answer arrives while another page is open', async ({ page, request }) => {
  await page.goto(`${await demo(request)}/assistant`)
  const menu = page.getByRole('navigation', { name: 'Main' })
  let answer = () => {}
  const wait = new Promise<void>((done) => (answer = done))
  await page.route('**/questions', async (route) => {
    await wait
    await route.continue()
  })
  await page.getByLabel('Your question').fill('Where are notes stored?')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', { name: 'Stop' })).toBeVisible()
  await menu.getByRole('link', { name: 'Impact analyzer' }).click()
  const done = page.waitForResponse('**/questions')
  answer()
  await done
  await menu.getByRole('link', { name: 'Assistant' }).click()
  await expect(page.getByRole('region', { name: 'Conversation' })).toContainText('The answer starts')
  await expect(page.getByRole('button', { name: 'Ask', exact: true })).toBeVisible()
})

test('panes hide and come back', async ({ page, request }) => {
  await page.goto(`${await demo(request)}/architecture`)
  const panel = page.getByRole('complementary', { name: 'Chat about the map' })
  await page.getByRole('button', { name: 'Hide: the chat' }).click()
  await expect(panel).toBeHidden()
  await page.getByRole('button', { name: 'Show: the chat' }).click()
  await expect(panel).toBeVisible()
})

test('no page is wider than a phone', async ({ page, request }) => {
  const repo = await demo(request)
  await page.setViewportSize({ width: 390, height: 844 })
  for (const path of ['/', '/repositories', '/settings', '/nowhere', repo, ...['architecture', 'code', 'flows', 'impact', 'assistant'].map((p) => `${repo}/${p}`)]) {
    await page.goto(path)
    await expect(page.locator('h1, h2').first()).toBeAttached()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), path).toBeLessThanOrEqual(0)
  }
})
