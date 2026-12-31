/* Runs workflow.js without Claude's workflow tool.

  node run.mjs start "PERIOD"       begin a new run and print the first agents to start
  node run.mjs next RUN             carry on after those agents have finished
  node run.mjs skip RUN LABEL       record that an agent failed for good (the workflow then stops)

workflow.js alone decides which agents run and in what order. Every call replays it from the top, using
the answers saved so far, and prints the agents whose answers are missing. An answer counts only if it
matches the shape the workflow asked for. If an agent's instructions change, its old answer is not reused.
Runs are saved in data/compare/runs/, which git ignores.
*/
import fs from 'node:fs'
import path from 'node:path'
import { createHash } from 'node:crypto'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '../../../..')
const runs = path.join(root, 'data/compare/runs')
const say = value => console.log(JSON.stringify(value, null, 1))
const stop = message => { console.error(message); process.exit(1) }

const [command, first, second] = process.argv.slice(2)
let id = first
if (command === 'start') {
  if (!first?.trim()) stop('Give a period, such as: start "November 2026"')
  id = new Date().toISOString().replace(/\D/g, '').slice(0, 17)
  fs.mkdirSync(runs, { recursive: true })
  fs.mkdirSync(path.join(runs, id)) // fails if the run exists, so two runs can never share answers
  fs.writeFileSync(path.join(runs, id, 'run.json'), JSON.stringify({ args: first.trim() }))
} else if (!['next', 'skip'].includes(command)) stop('Use start, next or skip.')
const dir = path.join(runs, id || '')
if (!/^\d{17}$/.test(id || '') || !fs.existsSync(path.join(dir, 'run.json'))) stop(`There is no run called "${id}".`)
const run = JSON.parse(fs.readFileSync(path.join(dir, 'run.json'), 'utf8'))
const fileFor = (label, ending) => path.join(dir, label.replace(/[^\w-]/g, '-') + ending)
const shown = file => path.relative(root, file).replaceAll('\\', '/')
const kind = v => v === null ? 'null' : Array.isArray(v) ? 'array' : Number.isInteger(v) ? 'integer' : typeof v

// Covers the parts of JSON Schema that workflow.js uses.
function faults(value, schema, at = 'answer') {
  const type = kind(value)
  if (schema.type && type !== schema.type && !(schema.type === 'number' && type === 'integer')) return [`${at} should be ${schema.type}, not ${type}`]
  if (schema.enum && !schema.enum.includes(value)) return [`${at} should be one of ${schema.enum.join(', ')}`]
  if (type === 'array') return value.flatMap((v, i) => faults(v, schema.items || {}, `${at}[${i}]`))
  if (type !== 'object') return []
  return [...(schema.required || []).filter(k => !(k in value)).map(k => `${at}.${k} is missing`),
    ...Object.entries(schema.properties || {}).flatMap(([k, s]) => k in value ? faults(value[k], s, `${at}.${k}`) : [])]
}

const waiting = [], logs = [], labels = new Set()
function agent(prompt, options = {}) {
  const { label, schema = {}, phase: stage } = options
  if (!label || labels.has(label)) throw new Error(`Every agent needs its own label (${label}).`)
  labels.add(label)
  const answer = fileFor(label, '.answer.json'), task = fileFor(label, '.task.md'), skipped = fileFor(label, '.skipped')
  const text = `${prompt}\n\n---\nWhen you have finished, save your answer as JSON in ${shown(answer)}, matching this JSON Schema:\n${JSON.stringify(schema)}\n` +
    `Write the file with a script or the Write tool, as UTF-8, and check that it parses. That file is your real answer. Then reply with one line saying it is saved.\nFolder of this run: do not read or change any other file in it.\n`
  const mark = createHash('sha256').update(text).digest('hex')
  const old = fs.existsSync(task) ? fs.readFileSync(task, 'utf8') : null
  if (old !== null && createHash('sha256').update(old).digest('hex') !== mark) {
    for (const f of [answer, skipped]) fs.rmSync(f, { force: true })
  }
  let problem = ''
  if (old === text && fs.existsSync(skipped)) return Promise.resolve(null)
  if (old === text && fs.existsSync(answer)) {
    try {
      const value = JSON.parse(fs.readFileSync(answer, 'utf8').replace(/^\uFEFF/, ''))
      const wrong = faults(value, schema)
      if (!wrong.length) return Promise.resolve(value)
      problem = wrong.slice(0, 5).join('; ')
    } catch (error) { problem = `the answer is not valid JSON: ${error.message}` }
  }
  fs.writeFileSync(task, text)
  waiting.push({ label, stage, task: shown(task), ...(problem && { problem }) })
  return new Promise(() => {}) // never settles: this call ends once every waiting agent is known
}
const parallel = tasks => Promise.all(tasks.map(async task => { try { return await task() } catch { return null } }))

if (command === 'skip') {
  if (!second || !fs.existsSync(fileFor(second, '.task.md'))) stop(`No agent called "${second}" in this run.`)
  fs.writeFileSync(fileFor(second, '.skipped'), '')
}
const source = fs.readFileSync(path.join(here, 'workflow.js'), 'utf8').replace(/^export const meta/, 'const meta')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
let outcome
new AsyncFunction('agent', 'parallel', 'phase', 'log', 'args', source)(agent, parallel, () => {}, m => logs.push(m), run.args)
  .then(result => { outcome = { done: true, result } }, error => { outcome = { done: true, stopped: error.message } })
// Answers come from files read at once, so everything that can move on has done so after a few turns of the loop.
for (let i = 0; i < 50 && !outcome; i++) await new Promise(resolve => setImmediate(resolve))
if (outcome) say({ run: id, ...outcome, progress: logs })
else if (waiting.length) say({ run: id, done: false, start_together: waiting, progress: logs })
else stop('The workflow is waiting for something other than an agent. This is a fault in workflow.js or run.mjs.')
process.exit(0)
