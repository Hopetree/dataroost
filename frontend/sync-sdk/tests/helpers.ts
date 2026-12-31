import { execFileSync, spawn, type ChildProcess } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { ClientState, StorageAdapter } from '../src/types'
import { cloneState } from '../src/state'

const here = dirname(fileURLToPath(import.meta.url))
export const repoRoot = resolve(here, '../../..')
export const PYTHONPATH = join(repoRoot, 'server')
const venvPython = join(repoRoot, '.venv', 'bin', 'python')
export const PYTHON_BIN =
  process.env.PYTHON_BIN ?? (existsSync(venvPython) ? venvPython : 'python3.12')

export function getFreePort(): Promise<number> {
  return new Promise((resolvePort, reject) => {
    const server = createServer()
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const address = server.address()
      if (!address || typeof address === 'string') {
        server.close()
        reject(new Error('无法获取空闲端口'))
        return
      }
      const port = address.port
      server.close(() => resolvePort(port))
    })
  })
}

export function runCli(dataDir: string, args: string[], input?: string): string {
  return execFileSync(PYTHON_BIN, ['-B', '-m', 'dataroost', '--data-dir', dataDir, ...args], {
    env: { ...process.env, PYTHONPATH },
    input,
    encoding: 'utf8',
    stdio: ['pipe', 'pipe', 'pipe'],
  })
}

export function initServerData(dataDir: string, password = 'sdk-test-password'): void {
  runCli(dataDir, ['init', '--password-stdin'], `${password}\n`)
}

export function createTokenCli(dataDir: string, name: string, collections?: string[]): string {
  const args = ['create-token', '--name', name, '--kind', 'app']
  for (const collection of collections ?? []) args.push('--collection', collection)
  const output = runCli(dataDir, args)
  const match = output.match(/dr_[A-Za-z0-9_-]+/)
  if (!match) throw new Error(`无法从 CLI 输出解析 Token: ${output}`)
  return match[0]
}

export function execSqlite(dbPath: string, sql: string): void {
  const script = [
    'import sqlite3, sys',
    'conn = sqlite3.connect(sys.argv[1], timeout=5.0, isolation_level=None)',
    "conn.execute('PRAGMA busy_timeout=5000')",
    'conn.executescript(sys.argv[2])',
    'conn.close()',
  ].join('\n')
  execFileSync(PYTHON_BIN, ['-c', script, dbPath, sql], { stdio: ['ignore', 'pipe', 'pipe'] })
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolveSleep) => setTimeout(resolveSleep, ms))
}

export interface TestServer {
  baseUrl: string
  dataDir: string
  dbPath: string
  token: (name?: string, collections?: string[]) => string
  sql: (sql: string) => void
  stop: () => Promise<void>
  logs: () => string
}

export async function startTestServer(): Promise<TestServer> {
  const dataDir = mkdtempSync(join(tmpdir(), 'dataroost-sdk-test-'))
  initServerData(dataDir)
  const port = await getFreePort()
  const appsPort = await getFreePort()
  const configPath = join(dataDir, 'config.toml')
  writeFileSync(
    configPath,
    `[server]\nhost = "127.0.0.1"\nport = ${port}\napps_port = ${appsPort}\n`,
    'utf8',
  )
  const child: ChildProcess = spawn(
    PYTHON_BIN,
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
    {
      env: { ...process.env, PYTHONPATH },
      stdio: ['ignore', 'pipe', 'pipe'],
    },
  )
  let output = ''
  child.stdout?.on('data', (chunk: Buffer) => {
    output += chunk.toString()
  })
  child.stderr?.on('data', (chunk: Buffer) => {
    output += chunk.toString()
  })

  const baseUrl = `http://127.0.0.1:${port}`
  let ready = false
  const deadline = Date.now() + 15000
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(`测试服务提前退出（code=${child.exitCode}）:\n${output}`)
    }
    try {
      const response = await fetch(`${baseUrl}/api/v1/health`)
      if (response.ok) {
        ready = true
        break
      }
    } catch {
      // not ready yet
    }
    await sleep(50)
  }
  if (!ready) {
    child.kill('SIGKILL')
    throw new Error(`测试服务启动超时:\n${output}`)
  }

  const dbPath = join(dataDir, 'dataroost.db')
  return {
    baseUrl,
    dataDir,
    dbPath,
    token: (name = 'sdk-client', collections) => createTokenCli(dataDir, name, collections),
    sql: (sql) => execSqlite(dbPath, sql),
    logs: () => output,
    stop: async () => {
      if (child.exitCode === null) {
        const exited = new Promise<void>((resolveExit) => child.once('exit', () => resolveExit()))
        child.kill('SIGTERM')
        const timeout = sleep(4000).then(() => {
          if (child.exitCode === null) child.kill('SIGKILL')
        })
        await Promise.race([exited, timeout])
      }
      rmSync(dataDir, { recursive: true, force: true })
    },
  }
}

/** Shared in-process storage used to simulate multiple clients or crashes. */
export function sharedMemoryStorage(name = 'shared'): StorageAdapter {
  let state: ClientState | null = null
  return {
    name,
    async read() {
      return state ? cloneState(state) : null
    },
    async write(next) {
      state = cloneState(next)
    },
  }
}

export function counter(prefix: string): () => string {
  let value = 0
  return () => {
    value += 1
    return `${prefix}.${value}`
  }
}

export function uniqueCollection(testName: string): string {
  const safe = testName.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
  return `sdk.${safe}.${Date.now().toString(36)}${Math.floor(Math.random() * 1e4)}`
}
