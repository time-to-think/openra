import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, appendFile, rm, rmdir, symlink, utimes, readFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { completeRecords, resolveRun, readRun, listRuns } from './monitor-data.mjs';
import { options, requestHandler } from './monitor-server.mjs';

async function fixture(t) {
  const root = await mkdtemp(path.join(os.tmpdir(), 'openra-monitor-'));
  t.after(async () => {
    assert.equal(path.dirname(path.resolve(root)), path.resolve(os.tmpdir()));
    assert.ok(path.basename(root).startsWith('openra-monitor-'));
    await rm(root, { recursive: true, force: true });
  });
  const runs = path.join(root, 'runs');
  const run = path.join(runs, 'live-01');
  await mkdir(path.join(run, 'Llm'), { recursive: true });
  return { root, runs, run };
}
const line = value => JSON.stringify(value) + '\n';
test('JSONL ignores streaming partial lines and malformed complete records', () => {
  assert.deepEqual(completeRecords('{"event":"one"}\ninvalid\n{"event":"partial"'), [{ event: 'one' }]);
  assert.deepEqual(completeRecords('cut"}\n{"event":"kept"}\n', true), [{ event: 'kept' }]);
  assert.deepEqual(completeRecords('{"event":"not-committed"}'), []);
});
test('run paths reject traversal, absolute names, and missing children', async t => {
  const { runs } = await fixture(t);
  for (const name of ['..', '../outside', 'a/b', 'a\\b', 'C:\\private', '/private', ''])
    await assert.rejects(resolveRun(runs, name), error => error.status === 400);
  await assert.rejects(resolveRun(runs, 'missing'), error => error.status === 404);
});
test('junctions and file links cannot expose files outside the selected run', async t => {
  const { root, runs, run } = await fixture(t);
  const outside = path.join(root, 'outside');
  await mkdir(outside);
  await writeFile(path.join(outside, 'state.json'), '{"secret":"must-not-read"}');
  await symlink(outside, path.join(runs, 'escape'), 'junction');
  await assert.rejects(resolveRun(runs, 'escape'), error => error.status === 403);
  await rmdir(path.join(run, 'Llm'));
  await symlink(outside, path.join(run, 'Llm'), 'junction');
  const result = await readRun(runs, 'live-01');
  assert.equal(result.state, null);
  assert.ok(result.errors.some(error => error.startsWith('state.json:')));
  assert.equal(JSON.stringify(result).includes('must-not-read'), false);
});
test('live data filters observation payloads and exposes new complete events after append', async t => {
  const { runs, run } = await fixture(t);
  const decisions = path.join(run, 'decisions.jsonl');
  await writeFile(decisions, line({ event: 'controller_started', roles: { economy: 'model' } }) +
    '{"event":"specialist_proposal","raw":"unfinished');
  await writeFile(path.join(run, 'Llm/evidence.jsonl'), line({ event: 'observation', state: 'large' }) +
    line({ event: 'order_issued', sequence: 1 }));
  await writeFile(path.join(run, 'Llm/state.json'), '{"tick":25,"cash":100}');
  let result = await readRun(runs, 'live-01');
  assert.equal(result.decisions.length, 1);
  assert.deepEqual(result.evidence.map(event => event.event), ['order_issued']);
  assert.equal(result.state.tick, 25);
  assert.ok(result.state_updated_at);
  await appendFile(decisions, '"}\n');
  result = await readRun(runs, 'live-01');
  assert.equal(result.decisions[1].raw, 'unfinished');
});
test('large logs stay bounded while retaining role and session context', async t => {
  const { runs, run } = await fixture(t);
  const context = line({ event: 'controller_started', roles: { combat: 'deepseek' } }) +
    line({ event: 'game_connected', session_id: 'session-a' });
  const body = Array.from({ length: 900 }, (_, index) =>
    line({ event: 'specialist_proposal', round: index, raw: 'x'.repeat(6000) })).join('');
  await writeFile(path.join(run, 'decisions.jsonl'), context + body);
  const result = await readRun(runs, 'live-01');
  assert.equal(result.decisions.length, 500);
  assert.equal(result.decisions[0].event, 'controller_started');
  assert.equal(result.decisions[1].event, 'game_connected');
  assert.equal(result.decisions.at(-1).round, 899);
});
test('run listing sorts by live file activity and skips escaping directories', async t => {
  const { root, runs, run } = await fixture(t);
  const newer = path.join(runs, 'live-02');
  await mkdir(newer);
  await writeFile(path.join(run, 'decisions.jsonl'), '');
  await utimes(path.join(run, 'decisions.jsonl'), new Date(), new Date(Date.now() + 60000));
  await symlink(root, path.join(runs, 'escape'), 'junction');
  const result = await listRuns(runs);
  assert.equal(result.latest, 'live-01');
  assert.deepEqual(result.runs.map(item => item.id), ['live-01', 'live-02']);
});
async function request(handler, url, method = 'GET', headers = {}) {
  let status, body;
  await handler({ url, method, headers: { host: '127.0.0.1:18765', ...headers } }, {
    writeHead(value) { status = value; },
    end(value) { body = JSON.parse(value); },
  });
  return { status, body };
}
test('HTTP handler protects host, origin, methods, and non-allowlisted paths without starting a server', async t => {
  const { runs } = await fixture(t);
  const handler = requestHandler({ runs, port: 18765 });
  assert.deepEqual(await request(handler, '/api/health'), {
    status: 200, body: { ok: true, service: 'openra-llm-monitor' },
  });
  assert.equal((await request(handler, '/api/health', 'GET', { host: 'attacker.example:18765' })).status, 403);
  assert.equal((await request(handler, '/api/health', 'GET', { origin: 'https://attacker.example' })).status, 403);
  assert.equal((await request(handler, '/api/run?name=live-01', 'POST')).status, 405);
  assert.equal((await request(handler, '/AGENTS.local.md')).status, 404);
  assert.equal((await request(handler, '/api/run?name=..%2Fprivate')).status, 400);
});
test('CLI options use the expected local defaults and validate ports', () => {
  assert.equal(options([]).port, 18765);
  assert.equal(options(['--port18766']).port, 18766);
  assert.equal(options(['--port', '18767']).port, 18767);
  assert.throws(() => options(['--port', '0']));
});
test('reads a completed live-game fixture when present without mutating it', async t => {
  const runs = options([]).runs;
  try { await readFile(path.join(runs, 'live-04/decisions.jsonl')); }
  catch { t.skip('Recorded live-04 fixture is unavailable.'); return; }
  const result = await readRun(runs, 'live-04');
  assert.ok(result.decisions.some(event => event.event === 'specialist_proposal'));
  assert.ok(result.evidence.every(event => event.event !== 'observation'));
  assert.equal(typeof result.state.tick, 'number');
});


test('reports event truncation even when the log stays below its byte window', async t => {
  const { runs, run } = await fixture(t);
  await writeFile(path.join(run, 'decisions.jsonl'), Array.from({ length: 501 }, (_, round) =>
    line({ event: 'specialist_proposal', round })).join(''));
  await writeFile(path.join(run, 'Llm/evidence.jsonl'), Array.from({ length: 501 }, (_, sequence) =>
    line({ event: 'order_issued', sequence })).join(''));
  const result = await readRun(runs, 'live-01');
  assert.deepEqual(result.truncated, { decisions: true, evidence: true });
  assert.equal(result.decisions.length, 500);
  assert.equal(result.evidence.length, 500);
});

test('preserves early evidence beyond 4 MiB and explicitly reports the 16 MiB boundary', async t => {
  const { runs, run } = await fixture(t);
  const file = path.join(run, 'Llm/evidence.jsonl');
  const observation = line({ event: 'observation', state: 'x'.repeat(6000) });
  await writeFile(file, line({ event: 'order_issued', sequence: 1 }) + observation.repeat(900) +
    line({ event: 'order_issued', sequence: 2 }));
  let result = await readRun(runs, 'live-01');
  assert.equal(result.truncated.evidence, false);
  assert.deepEqual(result.evidence.map(event => event.sequence), [1, 2]);
  await appendFile(file, observation.repeat(2100) + line({ event: 'order_issued', sequence: 3 }));
  result = await readRun(runs, 'live-01');
  assert.equal(result.truncated.evidence, true);
  assert.deepEqual(result.evidence.map(event => event.sequence), [2, 3]);
});
