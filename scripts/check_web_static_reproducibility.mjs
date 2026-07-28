#!/usr/bin/env node
import { mkdtemp, readdir, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, relative, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'

const root = resolve(import.meta.dirname, '..')
const web = join(root, 'web')
const tracked = join(root, 'FlightDynamics', 'Home', 'static')
const temporary = await mkdtemp(join(tmpdir(), 'atp-web-static-'))
const textExtensions = new Set(['.css', '.html', '.js', '.json', '.map', '.svg', '.txt', '.xml'])

function isTextFile(name) {
  const dot = name.lastIndexOf('.')
  return dot >= 0 && textExtensions.has(name.slice(dot).toLowerCase())
}

function assertNormalizedText(name, content) {
  const text = content.toString('utf8')
  if (/\r/.test(text)) throw new Error(`generated text contains CR newline: ${name}`)
  if (/[ \t]+$/m.test(text)) throw new Error(`generated text contains trailing whitespace: ${name}`)
  if (name.endsWith('.js') && (!text.endsWith('\n') || text.endsWith('\n\n'))) {
    throw new Error(`generated JavaScript must end with exactly one newline: ${name}`)
  }
}

async function files(directory, base = directory) {
  const entries = await readdir(directory, { withFileTypes: true })
  const nested = await Promise.all(entries.map(async entry => {
    const path = join(directory, entry.name)
    return entry.isDirectory() ? files(path, base) : [relative(base, path)]
  }))
  return nested.flat().sort()
}

try {
  const result = spawnSync('npm', ['run', 'build', '--', '--outDir', temporary], {
    cwd: web,
    encoding: 'utf8',
    stdio: 'inherit',
  })
  if (result.status !== 0) process.exit(result.status ?? 1)

  const [actualFiles, trackedFiles] = await Promise.all([files(temporary), files(tracked)])
  if (JSON.stringify(actualFiles) !== JSON.stringify(trackedFiles)) {
    throw new Error(`static file list differs:
built: ${actualFiles.join(', ')}
tracked: ${trackedFiles.join(', ')}`)
  }
  for (const name of actualFiles) {
    const [actual, expected] = await Promise.all([
      readFile(join(temporary, name)),
      readFile(join(tracked, name)),
    ])
    if (isTextFile(name)) {
      assertNormalizedText(`built/${name}`, actual)
      assertNormalizedText(`tracked/${name}`, expected)
    }
    if (!actual.equals(expected)) throw new Error(`static content differs: ${name}`)
  }
  console.log('Tracked package static assets are reproducible.')
} finally {
  await rm(temporary, { recursive: true, force: true })
}
