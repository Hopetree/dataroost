import { execFileSync, spawn, type ChildProcess } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const repoRoot = resolve(here, '../../..')
const venvPython = join(repoRoot, '.venv', 'bin', 'python')
const pythonBin =
  process.env.PYTHON_BIN || (existsSync(venvPython) ? venvPython : 'python3.12')
const port = Number(process.env.E2E_PORT || 8899)
const appsPort = Number(process.env.E2E_APPS_PORT || port + 1)

function sleep(ms: number): Promise<void> {
  return new Promise((resolveSleep) => setTimeout(resolveSleep, ms))
}

async function waitForHealth(baseUrl: string, child: ChildProcess, getLogs: () => string): Promise<void> {
  const deadline = Date.now() + 20_000
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(`e2e backend exited early (${child.exitCode}):\n${getLogs()}`)
    }
    try {
      const response = await fetch(`${baseUrl}/api/v1/health`)
      if (response.ok) return
    } catch {
      // not ready yet
    }
    await sleep(80)
  }
  throw new Error(`e2e backend did not become healthy:\n${getLogs()}`)
}

export default async function globalSetup(): Promise<() => Promise<void>> {
  const root = mkdtempSync(join(tmpdir(), 'dataroost-e2e-'))
  const dataDir = join(root, 'data')
  const env = {
    ...process.env,
    PYTHONPATH: join(repoRoot, 'server'),
    PYTHONDONTWRITEBYTECODE: '1',
    XDG_DATA_HOME: join(root, 'xdg-data'),
    XDG_CONFIG_HOME: join(root, 'xdg-config'),
  }
  delete env.E2E_PORT

  execFileSync(
    pythonBin,
    ['-B', '-m', 'dataroost', '--data-dir', dataDir, 'init', '--password-stdin'],
    { env, input: 'e2e-password-123\n', encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'] },
  )

  // Hosted single-HTML example at /apps/todo/
  const appDir = join(dataDir, 'apps', 'todo')
  mkdirSync(appDir, { recursive: true })
  cpSync(
    join(repoRoot, 'frontend', 'examples', 'single-html', 'index.html'),
    join(appDir, 'index.html'),
  )
  cpSync(
    join(repoRoot, 'frontend', 'examples', 'single-html', 'app.json'),
    join(appDir, 'app.json'),
  )

  const configPath = join(root, 'config.toml')
  writeFileSync(
    configPath,
    `[server]\nhost = "127.0.0.1"\nport = ${port}\napps_port = ${appsPort}\n`,
    'utf8',
  )

  let logs = ''
  const child = spawn(
    pythonBin,
    [
      '-B',
      '-m',
      'dataroost',
      '--config',
      configPath,
      '--data-dir',
      dataDir,
      'serve',
      '--host',
      '127.0.0.1',
      '--port',
      String(port),
    ],
    { env, stdio: ['ignore', 'pipe', 'pipe'] },
  )
  child.stdout?.on('data', (chunk: Buffer) => {
    logs += chunk.toString()
  })
  child.stderr?.on('data', (chunk: Buffer) => {
    logs += chunk.toString()
  })

  await waitForHealth(`http://127.0.0.1:${port}`, child, () => logs)
  await waitForHealth(`http://127.0.0.1:${appsPort}`, child, () => logs)

  return async () => {
    if (child.exitCode === null) {
      const exited = new Promise<void>((resolveExit) => child.once('exit', () => resolveExit()))
      child.kill('SIGTERM')
      await Promise.race([exited, sleep(4000)])
      if (child.exitCode === null) child.kill('SIGKILL')
    }
    rmSync(root, { recursive: true, force: true })
  }
}
