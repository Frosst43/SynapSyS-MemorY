import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'
import test from 'node:test'
import { pathToFileURL } from 'node:url'
import { bindSessions } from '../src/synapsys_memory/integrations/harness/index.mjs'

test('the DSH human command and plan controller preserve the chat and its permissions', async t => {
  const app = process.env.HARNESS_APP
  if (!app || process.platform !== 'linux') return t.skip('Requires the Linux Harness app in HARNESS_APP')
  const fromHarness = createRequire(resolve(app, 'package.json'))
  try {
    fromHarness.resolve('@deepseek-ai/dsh-plan-mode')
  } catch (error) {
    if (error.code === 'MODULE_NOT_FOUND') return t.skip('The selected HARNESS_APP has no DSH plan controller')
    throw error
  }
  const load = name => import(pathToFileURL(fromHarness.resolve('@deepseek-ai/' + name)).href)
  const [{ Context }, { ToolsService }, { PlanModeController }, { SessionStore }, { SessionProjectionRegistry }, { SystemPrompt }, { CommandRuntime }] =
    await Promise.all(['cordis', 'dsh-tools', 'dsh-plan-mode', 'dsh-session', 'dsh-session-projection', 'dsh-system-prompt', 'dsh-commands'].map(load))

  const root = new Context()
  t.after(() => root.fiber.dispose())
  await root.plugin(SessionStore)
  await root.plugin(SessionProjectionRegistry)
  const id = 'test-plan'
  const session = root.sessions.create(id, { meta: { cwd: '/synthetic/workspace' } })
  const agent = { id, ctx: root, session, inject() {} }
  let openTurnStartSeq = null
  root.provide('agents', { list: () => [agent], turnBoundaryOf: () => ({ openTurnStartSeq }) })
  root.provide('sandboxPolicy', { resolve: () => ({ mode: 'workspace-write' }) })
  await root.plugin(CommandRuntime)
  await root.plugin(SystemPrompt)
  await root.plugin(ToolsService)
  await root.plugin(PlanModeController, { section: 'Planning only.' })
  // The registration probe succeeds. No MCP transport, broker, user files
  // or model are needed to exercise DSH's real pre-dispatch guard.
  await bindSessions(root, { command: '/usr/bin/true', registry: '/synthetic/registry' }, () => {})
  const inspect = await root.commands.execute(agent, '/memory', [], new AbortController().signal)
  assert.equal(inspect.result.kind, 'success')
  assert.deepEqual(JSON.parse(inspect.result.text.split('\n')[1]), {session: id, workspace: '/synthetic/workspace'})
  assert.equal((await root.commands.execute(agent, '/memory some-target', [], new AbortController().signal)).result.kind, 'error')
  const denial = tool => root.tools.checkGuards({ agent, name: 'mcp__synapsys_memory__memory_' + tool })
  assert.equal(denial('remember'), undefined)
  assert.equal(root.planMode.set(agent, true), 'committed')
  assert.match(denial('remember').reason, /planificación/)
  assert.equal(denial('context'), undefined)
  openTurnStartSeq = session.seq
  assert.equal(root.planMode.set(agent, false), 'queued')
  assert.match(denial('remember').reason, /planificación/)
  assert.equal(root.planMode.set(agent, true), 'cancelled')
  openTurnStartSeq = null
  assert.equal(root.planMode.set(agent, false), 'committed')
  assert.equal(denial('remember'), undefined)
})
