import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { bindSessions } from '../src/synapsys_memory/integrations/harness/index.mjs'

test('host bootstrap is single-use and proofs bind all fields with new nonces', () => {
  const moduleUrl = new URL('../src/synapsys_memory/integrations/harness/host-proof.mjs', import.meta.url)
  const example = Buffer.alloc(32, 13) // Synthetic fixture, never an installation key.
  const script = `
    import { createHmac } from 'node:crypto'
    import { hostSigner } from ${JSON.stringify(moduleUrl.href)}
    const sign = hostSigner()
    const first = sign('serve', '/workspace/A', 'chat-id', true)
    const [ts, nonce, mac] = first.split('.')
    const expected = createHmac('sha256', Buffer.alloc(32, 13)).update(
      ['serve', '/workspace/A', 'chat-id', '1', ts, nonce].join('\\0')
    ).digest('hex')
    const second = hostSigner()('serve', '/workspace/A', 'chat-id', true)
    if (expected !== mac || nonce.length !== 32 || first === second
        || process.env.SYMEM_HARNESS_BOOTSTRAP) process.exit(1)
  `
  const args = ['--input-type=module', '-e', script]
  const env = { SYMEM_HARNESS_BOOTSTRAP: 'stdin' }
  assert.equal(spawnSync(process.execPath, args, { input: example, env }).status, 0)
  assert.notEqual(spawnSync(process.execPath, args, { input: example.subarray(0, 8), env }).status, 0)
  assert.notEqual(spawnSync(process.execPath, args, { input: example, env: {} }).status, 0)
})

// Exercise the Host boundary without storing a credential or requiring a
// running broker, model, personal Harness profile or third-party JS package.
test('one backend per immutable root, including on resume and permission changes', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'memory-dsh-plugin-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  const command = join(dir, 'owner-helper')
  await writeFile(command, `#!/bin/sh
[ "$1" = probe ] && [ "$2" = --registry ] && [ "$4" = --workspace ] || exit 2
case "$5" in */general) exit 3;; */nested) exit 4;; */invalid) exit 2;; *) exit 0;; esac
`, { mode: 0o700 })
  const generalMemory = { serverName: 'engram', transport: 'stdio', command }
  const events = new Map()
  const mounts = []
  let guard
  let cleanup
  const native = {}
  function agent(id, options = {}) {
    const state = { mode: 'workspace-write', preset: 'programador-senior' }
    return {
      id, state, session: { header: { cwd: join(dir, id), ...options } },
      ctx: {
        get: service => service === 'sandboxPolicy'
          ? { resolve: () => ({ mode: state.mode }) } : { presetForSession: () => state.preset },
        plugin: (plugin, config) => {
          assert.equal(plugin, native)
          const fiber = { config, ctx: { inject() {} }, dispose() { this.closed = true } }
          mounts.push(fiber)
          return fiber
        },
      },
    }
  }
  const a = agent('a')
  const b = agent('b')
  b.state.preset = 'auditor-senior'
  const general = agent('general')
  const child = agent('child', { origin: 'subagent', cwd: a.session.header.cwd })
  const nested = agent('nested')
  const missing = agent('missing', { cwd: undefined })
  const host = {
    agents: { list: () => [a] },
    tools: { guard: fn => { guard = fn } },
    effect: create => { cleanup = create() },
    on: (event, fn) => events.set(event, fn),
  }
  await bindSessions(host, { command, registry: join(dir, 'registry'), generalMemory }, native)
  const created = agent => events.get('agent/created')({ agent })
  for (const entry of [a, b, general, child, nested, missing]) await created(entry)
  const [aMount, bMount, generalMount] = mounts
  assert.equal(mounts.length, 3)
  assert.equal(aMount.config.serverName, 'synapsys_memory')
  assert.deepEqual(aMount.config.args.slice(-4), ['--workspace', a.session.header.cwd, '--session', 'a'])
  assert.equal(bMount.config.args.at(-1), '--read-only')
  assert.equal(generalMount.config.serverName, 'engram')
  assert.equal(generalMount.config.failOnStartupError, true)
  const permission = (agent, name) => guard({ agent, name })
  const save = 'mcp__synapsys_memory__memory_remember'
  const get = 'mcp__synapsys_memory__memory_get'
  assert.equal(permission(a, save), undefined)
  assert.ok(permission(b, save))
  assert.equal(permission(b, get), undefined)
  assert.ok(permission(a, 'mcp__engram__mem_save'))
  assert.ok(permission(general, get))
  assert.ok(permission(child, get))
  assert.ok(permission(nested, get))
  assert.ok(permission(nested, 'mcp__engram__mem_search'))
  a.state.mode = 'read-only'
  assert.ok(permission(a, save))
  b.state.preset = 'programador-senior'
  assert.ok(permission(b, save), 'a read-only connector cannot be upgraded in place')
  await assert.rejects(created(agent('invalid')), /registro/)
  assert.equal(mounts.length, 3, 'a broken registry must not redirect a chat to Engram')
  events.get('agent/disposed')({ agent: a })
  assert.ok(permission(a, get))
  await cleanup()
  assert.ok(bMount.closed && generalMount.closed)
})
