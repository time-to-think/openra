import { readFile, writeFile, readdir, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { configuration } from './config.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const sha = value => createHash('sha256').update(value).digest('hex');
const wallTypes = new Set(['brik', 'sbag', 'fenc', 'cycl', 'barb']);
const sum = values => values.reduce((a, b) => a + b, 0);
export function makePlan(seeds = [104729, 130363, 155921]) {
  if (seeds.length < 3 || new Set(seeds).size !== seeds.length ||
    seeds.some(seed => !Number.isInteger(seed) || seed < 0 || seed > 2147483647))
    throw new Error('Use at least three distinct nonnegative Int32 seeds.');
  return seeds.flatMap((seed, index) => (index % 2 ? ['multi', 'single'] : ['single', 'multi'])
    .map(mode => ({ id: 'seed-' + seed + '-' + mode, mode, seed })));
}
function distribution(values) {
  const sorted = values.filter(Number.isFinite).sort((a, b) => a - b), n = sorted.length;
  return { count: n, median_ms: n ? (sorted[Math.floor((n - 1) / 2)] + sorted[Math.floor(n / 2)]) / 2 : null,
    p95_ms: n ? sorted[Math.ceil(n * .95) - 1] : null, total_ms: sum(sorted) };
}
function census(state, predicate = actor => actor.owned) {
  const actors = (state?.actors || []).filter(predicate);
  return { army: actors.filter(a => a.movable && a.can_attack && !a.harvester).length,
    harvesters: actors.filter(a => a.harvester).length,
    buildings: actors.filter(a => a.is_building && !wallTypes.has(a.type)).length,
    walls: actors.filter(a => wallTypes.has(a.type)).length };
}
export function analyzeRun(decisions, evidence, expected = {}) {
  const startIndex = decisions.findLastIndex(e => e.event === 'controller_started');
  const events = startIndex < 0 ? [] : decisions.slice(startIndex);
  const start = events[0] || {}, connected = events.find(e => e.event === 'game_connected');
  const session = connected?.session_id, bridge = evidence.filter(e => session && e.session_id === session);
  const states = bridge.filter(e => e.event === 'observation').flatMap(e => {
    try { const s = typeof e.state === 'string' ? JSON.parse(e.state) : e.state;
      return s?.session_id === session && Array.isArray(s.actors) ? [s] : []; } catch { return []; }
  }).sort((a, b) => a.tick - b.tick);
  const target = expected.max_tick || start.max_tick || null;
  const terminal = states.find(s => ['Won', 'Lost'].includes(s.win_state) && (!target || s.tick <= target));
  const end = terminal || (target && states.find(s => s.tick >= target)) || states.at(-1);
  const first = states[0], observed = states.filter(s => s.tick <= (end?.tick ?? -1));
  const commands = events.filter(e => e.event === 'command_written');
  const issued = bridge.filter(e => e.event === 'order_issued' && e.tick <= (end?.tick ?? -1));
  const calls = events.filter(e => e.event === 'model_call_started');
  const completed = events.filter(e => e.event === 'model_call_finished');
  const failed = events.filter(e => e.event === 'model_call_failed');
  const finished = events.findLast(e => e.event === 'controller_finished');
  const initial = census(first), final = census(end);
  const initialIds = new Set((first?.actors || []).filter(a => a.owned).map(a => a.id));
  const newActors = new Map(observed.flatMap(s => s.actors.filter(a => a.owned && !initialIds.has(a.id))).map(a => [a.id, a]));
  const newCounts = census({ actors: [...newActors.values()] });
  const resultState = end && (!target || end.tick <= target) ? end.win_state : null;
  const outcome = resultState === 'Won' ? 'win' : resultState === 'Lost' ? 'loss' : 'unfinished';
  const problems = [];
  if (!session || !first || !finished) problems.push('Incomplete controller or observation record.');
  if (expected.mode && start.mode !== expected.mode) problems.push('Controller mode differs from manifest.');
  if (expected.seed !== undefined && (start.seed !== expected.seed || first?.random_seed !== expected.seed))
    problems.push('Requested and observed shared seed do not match.');
  if (expected.seed !== undefined && first?.bot_random_seed !== (expected.seed ^ 0x5EED1234))
    problems.push('Observed normal-bot seed does not match.');
  if (target && (end?.tick ?? -1) < target && outcome === 'unfinished') problems.push('Game stopped before the common tick horizon.');
  if (target && end?.tick > target + 125) problems.push('First endpoint observation is more than 125 ticks late.');
  if (expected.decision_ticks && start.decision_ticks !== expected.decision_ticks) problems.push('Decision tick schedule differs.');
  if (expected.max_tick && start.max_tick !== expected.max_tick) problems.push('Controller tick horizon differs.');
  if (expected.roles && (Object.keys(start.roles || {}).length !== Object.keys(expected.roles).length ||
    Object.entries(expected.roles).some(([role, model]) => start.roles?.[role] !== model))) problems.push('Model role profile differs.');
  const rows = [...new Set(calls.map(e => e.role))].map(role => {
    const successes = completed.filter(e => e.role === role), failures = failed.filter(e => e.role === role);
    const known = successes.filter(e => Number.isFinite(e.input_tokens) && Number.isFinite(e.output_tokens));
    return { role, calls: calls.filter(e => e.role === role).length, failures: failures.length,
      token_reporting_calls: known.length, input_tokens: known.length ? sum(known.map(e => e.input_tokens)) : null,
      output_tokens: known.length ? sum(known.map(e => e.output_tokens)) : null,
      latency: distribution([...successes, ...failures].map(e => e.milliseconds)) };
  });
  const initialState = first && { cash: first.cash, power: first.power, actors: first.actors.map(a =>
    ({ id: a.id, type: a.type, x: a.x, y: a.y, owner: a.owner, health: a.health })).sort((a, b) => a.id - b.id) };
  return { mode: expected.mode || start.mode || null, seed: expected.seed ?? start.seed ?? null,
    observed_seed: first?.random_seed ?? null, observed_bot_seed: first?.bot_random_seed ?? null,
    session_id: session || null, models: start.roles || {},
    connected: !!connected, finished: !!finished, outcome, metric_tick: end?.tick ?? null, last_tick: states.at(-1)?.tick ?? null,
    target_tick: target, horizon_reached: !!target && states.some(s => s.tick >= target), valid: problems.length === 0, problems,
    initial_state_hash: initialState ? sha(JSON.stringify(initialState)) : null,
    commands_written: commands.length, issued_orders: issued.length,
    order_rejections: bridge.filter(e => ['order_rejected', 'command_rejected'].includes(e.event)).length,
    response_rejections: events.filter(e => e.event === 'model_response_rejected').length,
    failed_rounds: events.filter(e => e.event === 'round_failed').length,
    model_calls: calls.length, model_call_failures: failed.length, calls_audited: calls.length > 0, per_role: rows,
    latency: distribution([...completed, ...failed].map(e => e.milliseconds)),
    initial: { ...initial, cash: first?.cash ?? null }, final: { ...final, cash: end?.cash ?? null },
    delta: Object.fromEntries(Object.keys(initial).map(k => [k, final[k] - initial[k]])),
    observed_new_owned_actors: newCounts, enemy_final: census(end, a => a.enemy),
    execution_verified: !!connected && commands.length > 0 && issued.length > 0 };
}
async function json(file, fallback = null) {
  try { return JSON.parse((await readFile(file, 'utf8')).replace(/^\uFEFF/, '')); }
  catch (error) { if (error.code === 'ENOENT') return fallback; throw error; }
}
async function lines(file) {
  try { return (await readFile(file, 'utf8')).split(/\r?\n/).filter(Boolean).map(JSON.parse); }
  catch (error) { if (error.code === 'ENOENT') return []; throw error; }
}
export async function summarizeRun(directory, expected = {}) {
  const [decisions, evidence, execution] = await Promise.all([lines(path.join(directory, 'decisions.jsonl')),
    lines(path.join(directory, 'Llm/evidence.jsonl')), json(path.join(directory, 'execution.json'))]);
  return { directory, ...analyzeRun(decisions, evidence, expected), execution };
}
async function filesBelow(directory) {
  const files = [];
  for (const entry of await readdir(path.join(root, directory), { withFileTypes: true })) {
    const name = directory + '/' + entry.name;
    if (entry.isDirectory()) files.push(...await filesBelow(name));
    else if (entry.isFile()) files.push(name);
  }
  return files;
}
async function fingerprint() {
  const files = [...await filesBelow('mods/ra'), ...await filesBelow('mods/common'),
    ...['config.mjs', 'coordinator.mjs', 'planning.mjs', 'feedback.mjs', 'candidates.mjs', 'prompts.mjs',
      'ollama.mjs', 'local-runtime.mjs', 'warmup.mjs', 'verify.mjs', 'benchmark.mjs', 'Run-Cooperation.ps1',
      'Run-Comparison.ps1', 'Launch-Demo.ps1', 'Start-Local-Ollama.ps1'].map(f => 'tools/llm-live/' + f),
    ...(await readdir(path.join(root, 'bin'))).filter(f => /^OpenRA.*\.dll$/.test(f)).map(f => 'bin/' + f)].sort();
  return Object.fromEntries(await Promise.all(files.map(async file => [file, sha(await readFile(path.join(root, file)))])));
}
async function runtime() {
  const config = configuration([]), url = Object.values(config.roles)[0].url;
  const get = async route => { const r = await fetch(url + route, { redirect: 'error', signal: AbortSignal.timeout(10000) });
    if (!r.ok) throw new Error('Ollama metadata request failed: ' + r.status); return r.json(); };
  const [tags, version] = await Promise.all([get('/api/tags'), get('/api/version')]);
  const names = [...new Set([...Object.values(config.roles).map(s => s.model), 'qwen3:4b-instruct'])].sort();
  const models = names.map(name => { const model = tags.models.find(m => m.name === name);
    if (!model?.digest) throw new Error('Missing local model digest: ' + name);
    return { name, digest: model.digest, size: model.size }; });
  return { node: process.version, ollama: version.version, endpoint: url, models };
}
async function initialize(directory, args) {
  if (await json(path.join(directory, 'manifest.json'))) throw new Error('Use a fresh campaign directory.');
  const options = Object.fromEntries(args.reduce((a, value, index) => index % 2 ? a : [...a, [value.replace(/^--/, ''), args[index + 1]]], []));
  const protocol = { map: 'llm-cooperation-demo', opponent: 'normal', max_tick: Number(options['max-tick'] || 9000),
    decision_ticks: Number(options['decision-ticks'] || 250), seconds: Number(options.seconds || 900),
    seeds: (options.seeds || '104729,130363,155921').split(',').map(Number),
    profiles: { single: { baseline: 'qwen3:4b-instruct' },
      multi: Object.fromEntries(Object.entries(configuration([]).roles).map(([role, spec]) => [role, spec.model])) } };
  if (![protocol.max_tick, protocol.decision_ticks, protocol.seconds].every(n => Number.isInteger(n) && n > 0) || protocol.max_tick < 3000)
    throw new Error('Use positive integer limits and a tick horizon of at least 3000.');
  const prefix = 'cmp-' + path.basename(directory).replace(/[^a-zA-Z0-9._-]/g, '-').slice(0, 60) + '-';
  const runs = makePlan(protocol.seeds).map(entry => ({ ...entry,
    directory: path.relative(directory, path.join(root, 'Support/llm-live/runs', prefix + entry.id)).split(path.sep).join('/') }));
  for (const entry of runs) {
    try { await readdir(path.resolve(directory, entry.directory)); throw new Error('Comparison run directory already exists.'); }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
  }
  const files = await fingerprint(), software = await runtime();
  const manifest = { version: 1, created_at: new Date().toISOString(), protocol, runs, files, runtime: software,
    config_hash: sha(JSON.stringify({ protocol, files, software })) };
  await mkdir(directory, { recursive: true });
  await writeFile(path.join(directory, 'manifest.json'), JSON.stringify(manifest, null, 2));
  return manifest;
}
async function check(manifest) {
  if (JSON.stringify(manifest.files) !== JSON.stringify(await fingerprint())) throw new Error('Campaign source or binary files changed.');
  if (JSON.stringify(manifest.runtime) !== JSON.stringify(await runtime())) throw new Error('Campaign runtime or model digests changed.');
}
export function renderReport(report) {
  const lines = ['# Paired local OpenRA comparison', '', 'Configuration SHA-256: `' + report.config_hash + '`.', '',
    'The same map, normal enemy, starting conditions, tick horizon, and decision schedule are used for each pair. ' +
    'Pair order alternates; three pairs cannot exactly balance which mode runs first. A cutoff is unfinished, never a draw.', '',
    '| Seed | Mode | Outcome | Metric tick | Calls / failed | Issued / rejected | Final army | New army | New buildings / walls | Final cash | Valid |',
    '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |'];
  for (const r of report.runs) lines.push(`| ${r.seed} | ${r.mode} | ${r.outcome} | ${r.metric_tick ?? '—'} | ${r.model_calls} / ${r.model_call_failures} | ${r.issued_orders} / ${r.order_rejections} | ${r.final.army} | ${r.observed_new_owned_actors.army} | ${r.observed_new_owned_actors.buildings} / ${r.observed_new_owned_actors.walls} | ${r.final.cash ?? '—'} | ${r.valid ? 'yes' : 'no'} |`);
  lines.push('', 'Calls, known input/output tokens, latency distributions, economic actors, initial/final counts, and validation problems are in `report.json`. ' +
    'Tokens cover only responses that reported usage; failed requests can consume unreported tokens. Cash balance is not income. ' +
    'New owned actors include any observed ownership changes; disappearance is not counted as a confirmed kill.', '',
    'This small paired pilot does not establish a general win-rate improvement. Different model-call counts and response times are part of the systems being compared. ' +
    'Fixed seeds and schedules do not guarantee identical decisions or wall-clock execution.', '');
  for (const r of report.runs) if (r.problems.length) lines.push('- ' + r.id + ': ' + r.problems.join(' '));
  return lines.join('\n') + '\n';
}
async function report(directory) {
  const manifest = await json(path.join(directory, 'manifest.json'));
  if (!manifest) throw new Error('Campaign manifest is missing.');
  let drift = null; try { await check(manifest); } catch (error) { drift = error.message; }
  const runs = [];
  for (const entry of manifest.runs) {
    const expected = { ...manifest.protocol, ...entry, roles: manifest.protocol.profiles[entry.mode] };
    let result;
    try { result = await summarizeRun(path.resolve(directory, entry.directory), expected); }
    catch (error) { result = analyzeRun([], [], expected); result.problems.push('Unreadable run log: ' + error.message); }
    if (result.execution?.config_hash !== manifest.config_hash) result.problems.push('Run manifest binding is missing or differs.');
    runs.push({ id: entry.id, ...result });
  }
  for (const seed of manifest.protocol.seeds) {
    const pair = runs.filter(r => r.seed === seed);
    if (pair.length !== 2 || !pair[0].initial_state_hash || pair[0].initial_state_hash !== pair[1].initial_state_hash)
      for (const run of pair) run.problems.push('Paired initial game states differ or are missing.');
  }
  for (const run of runs) { if (drift) run.problems.push(drift); run.valid = run.problems.length === 0; }
  const result = { config_hash: manifest.config_hash, protocol: manifest.protocol, runs };
  await writeFile(path.join(directory, 'report.json'), JSON.stringify(result, null, 2));
  await writeFile(path.join(directory, 'REPORT.md'), renderReport(result));
  return result;
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [operation, location, ...args] = process.argv.slice(2), directory = path.resolve(location || '.');
  let result;
  if (operation === 'init') result = await initialize(directory, args);
  else if (operation === 'check') { await check(await json(path.join(directory, 'manifest.json'))); result = { unchanged: true }; }
  else if (operation === 'report') result = await report(directory);
  else if (operation === 'inspect') { result = await summarizeRun(directory); if (!result.execution_verified) process.exitCode = 1; }
  else throw new Error('Use init, check, report, or inspect followed by a directory.');
  console.log(JSON.stringify(result, null, 2));
}
