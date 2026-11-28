import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import { mkdtemp, mkdir, writeFile, appendFile, readFile, rename, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { planRound } from './planning.mjs';

const directory = path.dirname(fileURLToPath(import.meta.url));
const initialState = () => ({ session_id: 'integration-session', tick: 10, last_sequence: 0, cash: 5000,
  power: { provided: 200, drained: 100 }, map: { left: 0, top: 0, right: 96, bottom: 96 },
  actors: [{ id: 2, type: 'e1', owned: true, movable: true, can_attack: true, x: 10, y: 10, health: 100 }],
  queues: [
    { actor_id: 10, type: 'Building', queued: [], buildable: [{ name: 'powr', cost: 300 }] },
    { actor_id: 11, type: 'Infantry', queued: [], buildable: [{ name: 'e1', cost: 100 }] },
    { actor_id: 12, type: 'Vehicle', queued: [], buildable: [{ name: '2tnk', cost: 800 }] },
  ] });

async function runController(answer, onCommand, mode = 'single') {
  const temporary = await mkdtemp(path.join(tmpdir(), 'openra-controller-test-'));
  const player = path.join(temporary, 'Llm'), state = initialState();
  const requests = [], commands = [], errors = [];
  let child, timer, watchdog, bridge = Promise.resolve(), busy = false, seen = 0, timedOut = false, stderr = '';
  const server = http.createServer(async (request, response) => {
    try {
      let raw = '';
      for await (const chunk of request) raw += chunk;
      const body = JSON.parse(raw);
      response.setHeader('Content-Type', 'application/json');
      if (request.url === '/api/show') return response.end(JSON.stringify({ details: { format: 'gguf' } }));
      assert.equal(request.url, '/api/chat');
      assert.equal(request.headers.authorization, undefined);
      const input = JSON.parse(body.messages[1].content);
      requests.push({ body, input });
      response.end(JSON.stringify({ model: body.model, done_reason: 'stop',
        prompt_eval_count: 20, eval_count: 10, message: { content: JSON.stringify(answer(input, requests.length)) } }));
    } catch (error) { errors.push(error); response.writeHead(500); response.end('fixture error'); }
  });
  const publish = async () => {
    await writeFile(path.join(player, 'state.pending.json'), JSON.stringify(state));
    for (let attempt = 0; ; attempt++) {
      try { await rename(path.join(player, 'state.pending.json'), path.join(player, 'state.json')); break; }
      catch (error) {
        if (attempt >= 9 || !['EPERM', 'EACCES', 'EBUSY'].includes(error.code)) throw error;
        await delay(10);
      }
    }
  };
  const step = async () => {
    state.tick++;
    let command;
    try { command = JSON.parse(await readFile(path.join(player, 'command.json'), 'utf8')); }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
    if (command && command.sequence > seen) {
      seen = command.sequence; commands.push(command); state.last_sequence = seen;
      const events = onCommand ? onCommand(command, state) : (state.game_over = true, []);
      for (const event of events || []) await appendFile(path.join(player, 'evidence.jsonl'), JSON.stringify({
        session_id: state.session_id, sequence: seen, observed_tick: command.observed_tick, tick: state.tick, ...event,
      }) + '\n');
    }
    await publish();
  };
  try {
    await mkdir(player); await publish();
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    child = spawn(process.execPath, [path.join(directory, 'coordinator.mjs'), '--dir', temporary,
      '--mode', mode, '--seconds', '7', '--interval', '1', '--timeout', '2', '--failure-limit', '3'], {
      cwd: directory, windowsHide: true,
      env: { ...process.env, OLLAMA_LOCAL_URL: 'http://127.0.0.1:' + server.address().port },
      stdio: ['ignore', 'ignore', 'pipe'],
    });
    const completion = once(child, 'close');
    child.stderr.on('data', chunk => { stderr += chunk; });
    timer = setInterval(() => {
      if (busy) return;
      busy = true;
      bridge = step().catch(error => errors.push(error)).finally(() => { busy = false; });
    }, 30);
    watchdog = setTimeout(() => { timedOut = true; child.kill(); }, 12000);
    const [code] = await completion;
    assert.equal(timedOut, false, 'Controller exceeded the bounded test deadline.');
    assert.deepEqual(errors, []);
    const events = (await readFile(path.join(temporary, 'decisions.jsonl'), 'utf8')).trim().split(/\r?\n/).map(JSON.parse);
    return { code, requests, commands, events, stderr };
  } finally {
    clearInterval(timer); clearTimeout(watchdog); await bridge;
    if (child?.exitCode === null && child.signalCode === null) child.kill();
    server.closeAllConnections(); await new Promise(resolve => server.close(resolve));
    assert.equal(path.dirname(path.resolve(temporary)), path.resolve(tmpdir()));
    await rm(temporary, { recursive: true, force: true });
  }
}

test('child loop delivers invalid-plan feedback and stops after three failures without any command', { timeout: 15000 }, async () => {
  const result = await runController(() => ({ choices: ['invented-id'], summary: 'invalid fixture choice' }));
  assert.equal(result.code, 1, result.stderr);
  assert.equal(result.requests.length, 3);
  assert.equal(result.commands.length, 0);
  assert.equal(result.events.filter(event => event.event === 'command_written').length, 0);
  assert.equal(result.requests[0].input.previous, null);
  for (const request of result.requests.slice(1)) {
    assert.equal(request.input.previous.feedback.failure, true);
    assert.ok(request.input.previous.feedback.notes.some(note => note.includes('Unknown candidate ID')));
  }
  const finished = result.events.findLast(event => event.event === 'controller_finished');
  assert.equal(finished.stop_reason, 'failure_limit');
  assert.equal(finished.failure_streak, 3);
  assert.equal(finished.rounds, 3);
});

test('single mode uses one actual chat call for a legal four-action plan', { timeout: 15000 }, async () => {
  const result = await runController(input => ({ summary: 'One shared bounded plan.', choices: [
    input.menu.find(item => item.id.startsWith('e')).id,
    ...input.menu.filter(item => item.id.startsWith('p')).map(item => item.id),
    input.menu.find(item => item.id.startsWith('c')).id,
  ] }));
  assert.equal(result.code, 0, result.stderr);
  assert.equal(result.requests.length, 1);
  assert.equal(result.commands.length, 1);
  assert.equal(result.commands[0].actions.length, 4);
  assert.deepEqual(result.commands[0].collaboration.map(item => item.role), ['baseline']);
  assert.equal(result.events.filter(event => event.event === 'model_call_started').length, 1);
  assert.equal(result.events.findLast(event => event.event === 'controller_finished').stop_reason, 'game_ended');
});

test('current-session order rejection reaches the next model request; foreign evidence does not', { timeout: 15000 }, async () => {
  const result = await runController((input, count) => ({ summary: 'Adapt to bridge feedback.',
    choices: count === 1 ? [input.menu.find(item => item.id.startsWith('p')).id] : [] }), (command, state) => {
    if (command.sequence > 1) { state.game_over = true; return []; }
    return [
      { event: 'order_rejected', action: command.actions[0], reason: 'production_queue_busy' },
      { event: 'order_rejected', session_id: 'foreign-session', action: command.actions[0], reason: 'foreign-reason' },
    ];
  });
  assert.equal(result.code, 0, result.stderr);
  assert.equal(result.requests.length, 2);
  const previous = result.requests[1].input.previous;
  assert.equal(previous.feedback.failure, true);
  assert.equal(previous.consecutive_failures, 1);
  assert.equal(previous.feedback.actions[0].status, 'rejected');
  assert.equal(previous.feedback.actions[0].reason, 'production_queue_busy');
  assert.equal(JSON.stringify(previous).includes('foreign-reason'), false);
});

test('single planner enforces the same per-role and total action caps', async () => {
  const config = { mode: 'single', timeout: 1, roles: { baseline: { model: 'fixture', url: 'http://127.0.0.1:1' } } };
  const menus = { economy: ['e1', 'e2'], production: ['p1', 'p2', 'p3'], combat: ['c1', 'c2'] };
  for (const role of Object.keys(menus)) menus[role] = menus[role].map(id => ({ id, description: id, cost: 0 }));
  for (const choices of [['e1', 'e2'], ['p1', 'p2', 'p3'], ['c1', 'c2'], ['e1', 'p1', 'p2', 'p3', 'c1']]) {
    let calls = 0;
    await assert.rejects(planRound(config, { tick: 10 }, menus, null, async () => {}, async () => {
      calls++; const answer = { choices, summary: 'Exceed the common action caps.' };
      return { model: 'fixture', raw: JSON.stringify(answer), answer };
    }), /action limit|Too many selected actions/);
    assert.equal(calls, 1);
  }
});

test('multi-mode rejection feedback reaches all three specialists and the final coordinator', { timeout: 15000 }, async () => {
  const result = await runController(input => ({ summary: 'Coordinate or adapt after rejection.',
    choices: input.proposals ? input.proposals.flatMap(proposal => proposal.selected.map(item => item.id))
      : input.previous?.feedback.failure ? [] : input.menu.slice(0, 1).map(item => item.id),
  }), (command, state) => {
    if (command.sequence > 1) { state.game_over = true; return []; }
    return command.actions.map(action => ({ event: 'order_rejected', action, reason: 'fixture_rejected' }));
  }, 'multi');
  assert.equal(result.code, 0, result.stderr);
  assert.equal(result.requests.length, 8);
  assert.equal(new Set(result.requests.map(request => request.body.model)).size, 4);
  assert.equal(result.requests.filter(request => request.input.proposals).length, 2);
  assert.equal(result.commands[0].actions.length, 3);
  for (const request of result.requests.slice(4)) {
    assert.equal(request.input.previous.feedback.failure, true);
    assert.ok(request.input.previous.feedback.actions.every(action => action.reason === 'fixture_rejected'));
  }
});
