import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const app = process.env.HARNESS_APP
const skip = !app || process.platform !== 'linux' ? 'Requiere Linux y HARNESS_APP, la carpeta app de DeepSeek Harness con yaml instalado.' : false
const installer = fileURLToPath(new URL('../scripts/configure_harness.mjs', import.meta.url))
const plugin = fileURLToPath(new URL('../src/synapsys_memory/integrations/harness/index.mjs', import.meta.url))
const prefix = '# comentario del propietario\n- id: console\n  config:\n    hosts: !!js "[...ctx.trustedHosts]"\n'
const engram = `- insert:
    - id: memory-engram
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: engram
        transport: stdio
        command: /test/engram
        args: [mcp, --project, general]
        env: { EXAMPLE: value }
    - id: independent
      name: unrelated
`
function lab(t, patch, named = false) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'memory-harness-profile-'))
  t.after(() => fs.rmSync(home, { recursive: true, force: true }))
  const profile = named ? path.join(home, 'profiles', 'web') : home
  if (named) fs.mkdirSync(profile, { recursive: true, mode: 0o700 })
  const config = path.join(profile, 'cordis.patch.yml')
  const registry = path.join(profile, 'registry.json')
  if (patch != null) fs.writeFileSync(config, patch, { mode: 0o600 })
  fs.writeFileSync(registry, '{"version":1,"projects":{}}', { mode: 0o600 })
  const run = (action, mode = 'off', ...extra) => spawnSync(process.execPath, [installer, action, '--profile', profile, '--harness-app', app,
    ...(action === 'enable' ? ['--module', plugin, '--command', process.execPath, '--registry', registry, '--general-memory', mode] : []), ...extra], { encoding: 'utf8' })
  return { home, profile, config, registry, run, text: () => fs.readFileSync(config, 'utf8') }
}
function pass(result) { assert.equal(result.status, 0, result.stderr) }

test('presets propios de solo lectura conservan los permisos anteriores y el perfil es reversible', { skip }, t => {
  const { profile, run, text } = lab(t, prefix)
  const guide = path.join(profile, 'AGENTS.md')
  fs.writeFileSync(guide, 'Guía del propietario\n')
  assert.notEqual(run('enable', 'off', '--read-only-preset', '').status, 0)
  assert.equal(text(), prefix)
  pass(run('enable', 'off', '--read-only-preset', 'segundo', '--read-only-preset', 'mi-revisor'))
  const active = text()
  assert.match(active, /readOnlyPresets:\s*\n\s*- auditor-senior\s*\n\s*- mi-revisor\s*\n\s*- segundo/)
  pass(run('enable', 'off', '--read-only-preset', 'mi-revisor', '--read-only-preset', 'segundo', '--read-only-preset', 'mi-revisor'))
  assert.equal(text(), active)
  pass(run('disable'))
  assert.equal(text(), prefix)
  assert.equal(fs.readFileSync(guide, 'utf8'), 'Guía del propietario\n')
})

test('enable separa Engram, conserva tags y cambios de terceros; disable lo restituye', { skip }, t => {
  const { profile, config, run, text } = lab(t, prefix + engram)
  pass(run('enable', 'engram')); const active = text()
  assert.ok(active.startsWith(prefix)); assert.ok(active.includes('generalMemory:')); assert.ok(!active.includes('id: memory-engram'))
  assert.ok(active.includes('command: /test/engram')); assert.ok(active.includes('id: independent'))
  assert.equal(fs.statSync(path.join(profile, '.synapsys-memory-harness.rollback.json')).mode & 0o777, 0o600)
  pass(run('enable', 'engram')); assert.equal(text(), active)
  const addition = '- id: later-change\n  config: { x: 7 }\n'; fs.appendFileSync(config, addition)
  pass(run('disable')); assert.equal(text(), prefix + engram + addition); pass(run('disable'))
})
test('modo general off elimina Engram del perfil activo y disable recupera los bytes originales', { skip }, t => {
  const original = (prefix + engram).replaceAll('\n', '\r\n')
  const { run, text } = lab(t, original); pass(run('enable'))
  assert.ok(!text().includes('generalMemory:')); assert.ok(!text().includes('serverName: engram')); pass(run('disable')); assert.equal(text(), original)
})
test('un perfil vacío se puede instalar y desinstalar con la misma representación', { skip }, t => {
  for (const original of [null, '', '[]\n', '# unas notas\n', prefix]) {
    const { config, run, text } = lab(t, original); pass(run('enable')); assert.ok(text().includes('id: synapsys-memory-harness'))
    pass(run('disable')); if (original === null) assert.ok(!fs.existsSync(config)); else assert.equal(text(), original)
  }
})
test('la coexistencia de Engram global y los cambios manuales de la fila se señalan', { skip }, t => {
  const { profile, config, run, text } = lab(t, prefix + engram)
  const base = path.join(profile, 'cordis.yml'); fs.writeFileSync(base, engram)
  assert.equal(run('enable').status, 1); assert.equal(text(), prefix + engram); fs.unlinkSync(base)
  pass(run('enable')); const changed = text().replace('id: synapsys-memory-harness', 'id: manually-renamed')
  fs.writeFileSync(config, changed); assert.equal(run('disable').status, 1); assert.equal(text(), changed)
})
test('el proveedor común de DSH_HOME se detecta antes de modificar el perfil web', { skip }, t => {
  const { home, profile, run, text } = lab(t, prefix, true)
  const shared = path.join(home, 'cordis.patch.yml')
  fs.writeFileSync(shared, engram, { mode: 0o600 })
  const result = run('enable')
  assert.equal(result.status, 1)
  assert.match(result.stderr, /DSH_HOME\/cordis\.patch\.yml/)
  assert.equal(text(), prefix)
  assert.equal(fs.readFileSync(shared, 'utf8'), engram)
  assert.ok(!fs.existsSync(path.join(profile, '.synapsys-memory-harness.rollback.json')))
  fs.writeFileSync(shared, prefix)
  pass(run('enable'))
  fs.writeFileSync(shared, engram)
  pass(run('disable'))
  assert.equal(text(), prefix)
})
test('la detección de Engram rechaza alias opacos y el modo general conserva condiciones del propietario', { skip }, t => {
  const alias = '- insert:\n    - &plug { id: memory-engram, name: other }\n    - *plug\n'
  const ambiguous = lab(t, alias); assert.equal(ambiguous.run('enable').status, 1); assert.equal(ambiguous.text(), alias)
  const conditional = prefix + engram.replace('      config:', '      if: workspace-is-general\n      config:')
  const guarded = lab(t, conditional); assert.equal(guarded.run('enable', 'engram').status, 1); assert.equal(guarded.text(), conditional)
})
test('el piloto acepta el socket Unix del puente del propietario como registro', { skip }, async t => {
  const { profile, registry, run, text } = lab(t, prefix)
  const client = path.join(profile, 'synapsys-memory-harness-client')
  const direct = path.join(profile, 'synapsys-memory-harness')
  for (const helper of [client, direct]) fs.symlinkSync(process.execPath, helper)
  const enable = helper => run('enable', 'off', '--command', helper)
  assert.match(enable(client).stderr, /socket Unix/)
  assert.equal(text(), prefix)
  fs.unlinkSync(registry)
  const server = net.createServer()
  await new Promise((resolve, reject) => server.once('error', reject).listen(registry, resolve))
  try {
    assert.match(enable(direct).stderr, /archivo de registro/)
    assert.equal(text(), prefix)
    pass(enable(client))
    pass(run('disable'))
  } finally { await new Promise(resolve => server.close(resolve)) }
})
