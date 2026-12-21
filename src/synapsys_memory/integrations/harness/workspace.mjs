// Per-agent MCP for desktop Harness web. No project parameter is exposed to the model.
import { createHash, createHmac } from 'node:crypto'
import { readFileSync, realpathSync, statSync } from 'node:fs'
import { createRequire } from 'node:module'
import { basename, dirname, isAbsolute, join } from 'node:path'
import { pathToFileURL } from 'node:url'

export const name = 'synapsys-memory-workspace'
export const inject = ['agents', 'tools']

export function identity(header) {
  if (!header || header.origin === 'subagent' || (header.delegationDepth ?? 0) !== 0 ||
      typeof header.cwd !== 'string' || !isAbsolute(header.cwd)) return null
  try {
    const path = realpathSync.native(header.cwd)
    const stat = statSync(path, { bigint: true })
    if (!stat.isDirectory() || path === '/') return null
    return createHash('sha256').update(JSON.stringify([path, String(stat.dev), String(stat.ino)])).digest('hex')
  } catch { return null }
}

function capability(config, project) {
  const pos = config.args.indexOf('--token-file')
  if (pos < 0 || !isAbsolute(config.args[pos + 1])) throw new Error('Invalid Memory link')
  const dir = dirname(config.args[pos + 1])
  const key = readFileSync(join(dir, 'workspace.key'), 'utf8').trim()
  if (!/^[0-9a-f]{64}$/.test(key)) throw new Error('Invalid Memory key')
  const mac = createHmac('sha256', key).update('workspace-v1:' + project).digest('hex')
  return [basename(dir), project, mac].join('.')
}

function canWrite(agent) {
  try {
    const { ctx, session } = agent
    const presets = ctx.get('agentPresets')
    const preset = presets?.presetForSession(session) ?? session.header.agentPreset
    const mode = ctx.get('sandboxPolicy')?.resolve({ session })?.mode
    const plan = (presets?.serviceFor?.(agent, 'planMode') ?? ctx.get('planMode'))?.get(agent)
    return preset !== 'auditor-senior' && ['workspace-write', 'danger-full-access'].includes(mode)
      && (!plan || (plan.active === false && !plan.pending))
  } catch { return false }
}

export async function apply(ctx, config) {
  const require = createRequire(realpathSync(process.argv[1]))
  const native = await import(pathToFileURL(require.resolve('@deepseek-ai/dsh-mcp-client')).href)
  const slots = new Map()
  ctx.tools.guard(({ name, agent }) => {
    if (!name.startsWith('mcp__synapsys_memory__')) return
    const slot = slots.get(agent)
    if (!slot?.ready || slot.project !== identity(agent.session.header))
      return 'Proyecto sin identificar o carpeta cambiada. Abre un chat en la carpeta correcta.'
    if (/__memory_(autosave|handoff|remember)$/.test(name) && !canWrite(agent))
      return 'Esta conversación solo permite leer Memory.'
  })
  async function attach(agent) {
    const project = identity(agent.session.header)
    if (!project || slots.has(agent)) return
    const slot = { project, ready: false }
    slots.set(agent, slot)
    try {
      const adapter = {
        name: 'synapsys-memory-workspace-mcp', Config: native.Config, inject: native.inject,
        apply: (scope, options) => native.apply(scope, {
          ...options,
          get env() {
            if (identity(agent.session.header) !== project) throw new Error('Workspace changed')
            return { ...options.env, SYMEM_WORKSPACE_PROOF: capability(config, project) }
          },
        }),
      }
      slot.fiber = agent.ctx.plugin(adapter, { ...config, failOnStartupError: true })
      await slot.fiber
      slot.ready = true
    } catch {
      ctx.logger.warn('Memory no pudo vincular este proyecto. Se omite el relevo.')
    }
  }
  ctx.on('agent/disposed', ({ agent }) => slots.delete(agent))
  ctx.effect(() => async () => {
    const fibers = [...slots.values()].map(slot => slot.fiber)
    slots.clear()
    await Promise.allSettled(fibers.map(fiber => fiber?.dispose()))
  })
  ctx.on('agent/created', ({ agent }) => attach(agent))
  await Promise.all(ctx.agents.list().map(attach))
}
