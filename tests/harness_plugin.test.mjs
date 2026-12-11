import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { createHmac } from 'node:crypto'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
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

test('the official bridge probe signs the immutable chat id and workspace', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'memory-dsh-proof-'))
  t.after(() => rm(dir, {recursive: true, force: true}))
  const command = join(dir, 'synapsys-memory-harness-client')
  const registry = join(dir, 'bridge')
  const workspace = join(dir, 'general')
  const id = 'session-proof-test'
  await writeFile(command, `#!/bin/sh
printf '%s\\n' "$@" > "$3.args"
printf '%s' "$SYMEM_HARNESS_PROOF" > "$3.proof"
exit 3
`, {mode: 0o700})
  const moduleUrl = new URL('../src/synapsys_memory/integrations/harness/index.mjs', import.meta.url)
  const script = `
    import { bindSessions } from ${JSON.stringify(moduleUrl.href)}
    const agent = {id: ${JSON.stringify(id)}, session: {header: {cwd: ${JSON.stringify(workspace)}}}}
    const ctx = {agents: {list: () => [agent]}, tools: {guard() {}}, effect() {}, inject() {}, on() {},
      logger: {warn: message => { throw new Error(message) }}}
    await bindSessions(ctx, ${JSON.stringify({command, registry})}, {})
  `
  const key = Buffer.alloc(32, 9)
  const run = spawnSync(process.execPath, ['--input-type=module', '-e', script], {
    input: key, env: { SYMEM_HARNESS_BOOTSTRAP: 'stdin' },
  })
  assert.equal(run.status, 0)
  assert.deepEqual((await readFile(registry + '.args', 'utf8')).trimEnd().split('\n'),
    ['probe', '--registry', registry, '--workspace', workspace, '--session', id])
  const [stamp, nonce, mac] = (await readFile(registry + '.proof', 'utf8')).split('.')
  assert.equal(mac, createHmac('sha256', key)
    .update(['probe', workspace, id, '0', stamp, nonce].join('\0')).digest('hex'))
})

// Exercise the Host boundary without storing a credential or requiring a
// running broker, model, personal Harness profile or third-party JS package.
test('one backend per immutable root, including on resume and permission changes', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'memory-dsh-plugin-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  const command = join(dir, 'owner-helper')
  await writeFile(command, `#!/bin/sh
[ "$1" = probe ] && [ "$2" = --registry ] && [ "$4" = --workspace ] || exit 2
[ -f "$3-down" ] && exit 2
case "$5" in */general) [ -f "$3-linked" ] && exit 0; exit 3;; */nested) exit 4;; */invalid) exit 2;; *) exit 0;; esac
`, { mode: 0o700 })
  const generalMemory = { serverName: 'engram', transport: 'stdio', command }
  const events = new Map()
  const mounts = []
  const sections = new Map()
  const waterfalls = new Map()
  let guard
  let cleanup
  let commandDefinition
  let statusSection
  const warnings = []
  let unavailable
  const native = {}
  function agent(id, options = {}) {
    const state = { mode: 'workspace-write', preset: 'custom-builder' }
    const services = {
      sandboxPolicy: { resolve: () => ({ mode: state.mode }) },
      agentPresets: {
        presetForSession: () => state.preset,
        serviceFor: (agent, name) => {
          assert.equal(agent.id, id)
          if (name === 'planMode') return state.presetPlan
          if (name === 'ptcRuntime') return state.programRuntime
        },
      },
    }
    return {
      id, state, session: { header: { cwd: join(dir, id), ...options } },
      ctx: {
        get: service => service === 'planMode' ? state.globalPlan : services[service],
        plugin: (plugin, config) => {
          assert.equal(plugin, native)
          const systemPrompt = {
            section: section => sections.set(id, section),
            getSectionOrder: name => name === 'MCP_SERVERS' ? 100 : undefined,
          }
          const fiber = {
            config,
            ctx: { inject: (services, register) => {
              assert.deepEqual(services, ['systemPrompt'])
              register({ systemPrompt, on: (event, fn) => {
                assert.equal(event, 'system-prompt/assemble')
                waterfalls.set(id, fn)
              } })
            } },
            dispose() { this.closed = true },
          }
          if (config.serverName === unavailable) {
            fiber.then = (_ok, fail) => fail(new Error('simulated private diagnostic'))
          }
          mounts.push(fiber)
          return fiber
        },
      },
    }
  }
  const a = agent('a')
  // A chat can resume in Plan. Its underlying grant is still capped by
  // its project and the original sandbox after it leaves planning.
  let planState = { active: true }
  a.state.presetPlan = { get: current => { assert.equal(current, a); return planState } }
  const b = agent('b')
  b.state.preset = 'auditor-senior'
  const general = agent('general')
  const child = agent('child', { origin: 'subagent', cwd: a.session.header.cwd })
  const nested = agent('nested')
  const missing = agent('missing', { cwd: undefined })
  const host = {
    logger: { warn: message => warnings.push(message) },
    inject: ([service], register) => {
      if (service === 'commands') register({ commands: { register: definition => { commandDefinition = definition } } })
      else register({ systemPrompt: {
        getSectionOrder: () => 100,
        section: section => { statusSection = section },
      } })
    },
    agents: { list: () => [a] },
    tools: {
      guard: fn => { guard = fn },
      get: (name, scope, toolSet) => toolSet.get(scope)?.get(name),
    },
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
  assert.deepEqual([...sections.keys()], ['a', 'b'])
  const text = (agent, scope, ...names) => {
    const tools = new Map(names.map(name => ['mcp__synapsys_memory__' + name, {}]))
    return sections.get(agent.id).text({ scope, toolSet: new Map([[scope, tools]]) })
  }
  const catalog = ['memory_context', 'memory_recent', 'memory_recall', 'memory_get', 'memory_update', 'memory_remember']
  async function programText(agent, modeSectionText, names) {
    const tools = new Map(names.map(name => ['mcp__synapsys_memory__' + name, {}]))
    const toolSet = new Map([[agent, tools]])
    const section = Object.freeze({ name: 'synapsys-memory:continuidad', text: text(agent, agent, ...names) })
    const assembly = Object.freeze({ sections: Object.freeze([section, { name: 'tools:ptc-only', text: modeSectionText }]) })
    const result = await waterfalls.get(agent.id)(assembly, { scope: agent, toolSet }, async () => assembly)
    return result.sections[0].text
  }
  a.state.programRuntime = { language: 'typescript' }
  assert.doesNotMatch(await programText(a, '', catalog), /run_code/)
  const tsProgram = await programText(a, 'Only run_code is callable.', catalog)
  assert.match(tsProgram, /llamada real a la herramienta run_code/)
  assert.match(tsProgram, /await tools\.mcp__synapsys_memory__memory_context\(\{\}\)/)
  assert.match(tsProgram, /console\.log/)
  a.state.programRuntime = { language: 'python' }
  const pyProgram = await programText(a, 'Only run_code is callable.', ['memory_recent'])
  assert.match(pyProgram, /await tools\.mcp__synapsys_memory__memory_recent/)
  assert.match(pyProgram, /print\(/)
  assert.doesNotMatch(pyProgram, /console\.log|memory_context/)
  a.state.programRuntime = undefined
  const permission = (agent, name) => guard({ agent, name })
  const save = 'mcp__synapsys_memory__memory_remember'
  const get = 'mcp__synapsys_memory__memory_get'
  const context = 'mcp__synapsys_memory__memory_context'
  function assertPlanning() {
    for (const action of ['remember', 'update', 'forget', 'cross_query_request', 'cross_query_request_multi', 'cross_query_collect', 'future_action']) {
      assert.match(permission(a, 'mcp__synapsys_memory__memory_' + action), /planificación/)
    }
    for (const action of ['context', 'get', 'recall', 'recent', 'stats', 'audit']) {
      assert.equal(permission(a, 'mcp__synapsys_memory__memory_' + action), undefined)
    }
  }
  assertPlanning()
  assert.match(text(a, a, ...catalog), /modo de planificación/)
  assert.doesNotMatch(text(a, a, ...catalog), /memory_remember|memory_update/)
  planState = { active: true, pending: false }
  assertPlanning()
  // The host assembles the proposed next request before committing a step.
  assert.match(text(a, a, ...catalog), /memory_remember/)
  planState = { active: false }
  assert.equal(permission(a, save), undefined)
  planState = { active: false, pending: true }
  assertPlanning()
  assert.doesNotMatch(text(a, a, ...catalog), /memory_remember|memory_update/)
  planState = { active: false }
  const instructions = text(a, a, ...catalog)
  assert.match(instructions, /memory_context una sola vez/)
  assert.match(instructions, /truncated=true.+siguiente paso.+memory_get una sola vez con el id de ese resumen/)
  assert.doesNotMatch(text(a, a, 'memory_context'), /memory_get/)

  assert.doesNotMatch(instructions, /memory_recent/)
  assert.match(instructions, /tema concreto.*memory_recall/)
  assert.match(instructions, /petición explícita/)
  assert.match(instructions, /memory_update.*mismo id.*expected_revision/)
  assert.match(instructions, /conflicto de revisión, detente/)
  assert.match(instructions, /Nunca crees un duplicado/)
  assert.match(instructions, /memory_remember/)
  assert.equal(text(a, general, ...catalog), '')
  const legacy = text(a, a, 'memory_recent', 'memory_recall', 'memory_remember')
  assert.match(legacy, /memory_recent una sola vez con limit=3/)
  for (const prompt of [instructions, legacy, text(b, b, ...catalog)]) {
    assert.match(prompt, /Si solo te preguntan «¿por dónde seguimos\?».+sin un tema concreto/)
    assert.match(prompt, /responde en texto en el mismo turno/)
    assert.match(prompt, /Si no hay recuerdos, dilo/)
    assert.match(prompt, /Para esa petición termina ahí, sin explorar archivos ni pedir aclaraciones/)
  }
  assert.doesNotMatch(legacy, /memory_context|memory_update/)
  assert.match(legacy, /actualización no está disponible/)
  const updateOnly = text(a, a, 'memory_update')
  assert.match(updateOnly, /falta acceso de lectura/)
  assert.doesNotMatch(updateOnly, /expected_revision/)
  assert.doesNotMatch(text(a, a), /memory_context|memory_recent|memory_recall|memory_remember|memory_update/)
  assert.doesNotMatch(text(b, b, ...catalog), /memory_remember|memory_update/)
  assert.equal(permission(b, context), undefined)
  for (const other of [general, nested, child, missing]) assert.ok(permission(other, context))
  assert.equal(permission(a, save), undefined)
  const request = 'mcp__synapsys_memory__memory_cross_query_request'
  assert.equal(permission(a, request), undefined)
  assert.equal(permission(b, request), undefined)
  const requestMulti = 'mcp__synapsys_memory__memory_cross_query_request_multi'
  assert.equal(permission(a, requestMulti), undefined)
  assert.equal(permission(b, requestMulti), undefined)
  a.state.presetPlan = undefined
  a.state.globalPlan = { get: () => { throw new Error('projection unavailable') } }
  assertPlanning()
  a.state.globalPlan = undefined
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
  assert.doesNotMatch(text(a, a, ...catalog), /memory_remember|memory_update/)
  b.state.preset = 'programador-senior'
  assert.ok(permission(b, save), 'a read-only connector cannot be upgraded in place')
  const cmd = (agent, rawInput = '') => commandDefinition.handler({ agent, rawInput, signal: new AbortController().signal })
  assert.equal(commandDefinition.name, 'memory')
  assert.equal(commandDefinition.recordInput, false)
  const invalid = agent('invalid')
  await created(invalid)
  assert.equal(mounts.length, 3, 'a broken registry must not redirect a chat to Engram')
  assert.equal(permission(invalid, 'read_file'), undefined, 'ordinary chat tools still work')
  assert.ok(permission(invalid, get))
  assert.ok(permission(invalid, 'mcp__engram__mem_save'))
  assert.match(warnings.at(-1), /registro/)
  assert.match(statusSection.text({ scope: invalid }), /registro.*reintentar con \/memory/)

  const generalStatus = await cmd(general)
  assert.match(generalStatus.text, /Chat general con Engram/)
  assert.deepEqual(JSON.parse(generalStatus.text.split('\n')[1]), {session: general.id, workspace: general.session.header.cwd})
  assert.equal(mounts.length, 3, 'inspecting a healthy chat keeps its transport')
  assert.equal((await cmd(general, ' project-a')).kind, 'error')
  general.status = 'running'
  assert.equal((await cmd(general)).kind, 'error')
  general.status = 'idle'
  assert.equal((await cmd(child)).kind, 'error')
  assert.match((await cmd(nested)).text, /proyecto anterior se ha retirado/)

  await writeFile(join(dir, 'registry-down'), '')
  assert.match((await cmd(general)).text, /registro/)
  assert.ok(generalMount.closed)
  assert.ok(permission(general, 'mcp__engram__mem_search'))
  const offline = agent('offline')
  await created(offline)
  assert.ok(permission(offline, get))
  await rm(join(dir, 'registry-down'))
  await writeFile(join(dir, 'registry-linked'), '')
  unavailable = 'synapsys_memory'
  assert.equal((await cmd(offline)).kind, 'error')
  assert.ok(permission(offline, get))
  assert.ok(mounts.at(-1).closed)
  assert.doesNotMatch(warnings.at(-1), /private diagnostic/)
  unavailable = undefined
  assert.match((await cmd(offline)).text, /SynapSyS Memory vinculada/)
  assert.equal(permission(offline, get), undefined)
  assert.equal(statusSection.text({ scope: offline }), '')
  const linked = await cmd(general)
  assert.match(linked.text, /SynapSyS Memory vinculada/)
  assert.equal(permission(general, get), undefined)
  assert.ok(permission(general, 'mcp__engram__mem_search'))
  await rm(join(dir, 'registry-linked'))
  assert.match((await cmd(general)).text, /vinculación anterior/)
  assert.ok(permission(general, get))
  assert.ok(permission(general, 'mcp__engram__mem_search'))
  events.get('agent/disposed')({ agent: a })
  assert.ok(permission(a, get))
  assert.equal(text(a, a, ...catalog), '')
  await cleanup()
  assert.ok(bMount.closed && generalMount.closed)
})
