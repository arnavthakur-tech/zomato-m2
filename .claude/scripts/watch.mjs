/* Shows Claude's work live in a terminal: this project's chat and every workflow agent.

  node .claude/scripts/watch.mjs           follow the latest workflow and its chat (Ctrl+C to stop)
  node .claude/scripts/watch.mjs --once    print what has happened so far, then stop

It only reads Claude Code's own logs on this computer. Stopping it doesn't stop Claude.
*/
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const once = process.argv.includes('--once')
const logs = path.join(os.homedir(), '.claude', 'projects', process.cwd().replace(/[^A-Za-z0-9]/g, '-'))
const COLOURS = [36, 33, 35, 32, 34, 96, 93, 95, 92, 94]
const paint = (code, text) => process.stdout.isTTY ? `\x1b[${code}m${text}\x1b[0m` : text
// Logs can hold public review text, so control characters are removed before anything is printed.
const clean = value => String(value ?? '').replace(/[\u0000-\u001f\u007f-\u009f]+/g, ' ').replace(/\s+/g, ' ').trim()
const list = dir => { try { return fs.readdirSync(dir) } catch { return [] } }
let catchingUp = true // the journal has no times, so what happened before watching began is shown without one
const time = stamp => !stamp && catchingUp ? 'earlier ' : (stamp ? new Date(stamp) : new Date()).toTimeString().slice(0, 8)

function show(stamp, who, colour, text, tone) {
  const room = Math.max(60, (process.stdout.columns || 160) - 30)
  const line = clean(text)
  if (!line) return
  const short = line.length > room ? line.slice(0, room - 3) + '...' : line
  console.log(`${paint(90, time(stamp))} ${paint(colour, who.padEnd(20).slice(0, 20))} ${tone ? paint(tone, short) : short}`)
}

function newestRun() {
  const found = list(logs).flatMap(session => {
    const base = path.join(logs, session, 'subagents', 'workflows')
    return list(base).filter(n => n.startsWith('wf_')).map(n => ({ dir: path.join(base, n), session }))
  }).filter(r => fs.existsSync(path.join(r.dir, 'journal.jsonl')))
  return found.sort((a, b) => fs.statSync(b.dir).birthtimeMs - fs.statSync(a.dir).birthtimeMs)[0]
}

const read = new Map() // file -> bytes already shown
function* fresh(file, tail) {
  let size
  try { size = fs.statSync(file).size } catch { return }
  let from = read.get(file)
  if (from === undefined) from = tail ? Math.max(0, size - tail) : 0
  const cut = from > 0 && !read.has(file) // started in the middle of a line
  if (size <= from) { read.set(file, from); return }
  const bytes = Buffer.alloc(size - from), handle = fs.openSync(file, 'r')
  const got = fs.readSync(handle, bytes, 0, bytes.length, from)
  fs.closeSync(handle)
  const end = bytes.subarray(0, got).lastIndexOf(10) + 1 // leave a half-written line for next time
  read.set(file, from + end)
  for (const line of bytes.subarray(0, end).toString('utf8').split('\n').slice(cut ? 1 : 0)) {
    try { if (line) yield JSON.parse(line) } catch { /* not a complete entry */ }
  }
}

function activity(entry, who, colour) {
  const parts = entry.message?.content
  if (!Array.isArray(parts)) return
  for (const p of parts) {
    if (entry.type === 'assistant' && p.type === 'text') show(entry.timestamp, who, colour, 'says: ' + p.text, 97)
    if (entry.type === 'assistant' && p.type === 'tool_use') {
      const i = p.input || {}
      if (p.name === 'StructuredOutput') show(entry.timestamp, who, colour, 'hands in its answer', 92)
      else {
        const what = i.command || i.file_path || i.pattern || i.query || i.skill || i.scriptPath || ''
        show(entry.timestamp, who, colour, `${p.name}: ${i.description || what}`)
        if (i.description && i.command) show(entry.timestamp, '', 90, '  > ' + i.command, 90)
      }
    }
    if (entry.type === 'user' && p.type === 'tool_result' && p.is_error) {
      const text = Array.isArray(p.content) ? p.content.map(c => c.text || '').join(' ') : p.content
      show(entry.timestamp, who, colour, 'error: ' + text, 91)
    }
  }
}

let run
const agents = new Map()
function step() {
  const latest = newestRun()
  if (latest && latest.dir !== run?.dir) {
    run = latest
    agents.clear()
    console.log(paint(1, `\n=== Workflow ${path.basename(run.dir)} ===`))
  }
  if (!run) return
  for (const e of fresh(path.join(run.dir, 'journal.jsonl'))) {
    if (e.type === 'started') {
      agents.set(e.agentId, { who: e.label, colour: COLOURS[agents.size % COLOURS.length] })
      show(null, e.label, agents.get(e.agentId).colour, `STARTED (stage: ${e.phase})`, 1)
    } else if (e.type === 'result') {
      const a = agents.get(e.agentId)
      if (a) a.done = e.result == null ? 'STOPPED without an answer' : 'FINISHED'
    }
  }
  for (const [id, a] of agents) {
    for (const e of fresh(path.join(run.dir, `agent-${id}.jsonl`))) activity(e, a.who, a.colour)
    if (a.done && !a.told) { a.told = true; show(null, a.who, a.colour, a.done, a.done === 'FINISHED' ? 92 : 91) }
  }
  for (const e of fresh(path.join(logs, `${run.session}.jsonl`), 60000)) if (!e.isSidechain) activity(e, 'Claude (chat)', 37)
}

if (!fs.existsSync(logs)) { console.error(`No Claude logs found for this folder. Run it from the project folder. (${logs})`); process.exit(1) }
console.log('Watching Claude work. Ctrl+C stops watching, not Claude.')
step()
catchingUp = false
if (!run) console.log('No workflow has run yet. Waiting for one to start.')
if (!once) setInterval(step, 1000)
