import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { buildFeedback, advanceFailureStreak, readEvidenceTail } from './feedback.mjs';

const session = 'current';
const produce = { kind: 'produce', actor_id: 10, unit_type: 'e1' };
const move = { kind: 'attack_move', actor_ids: [2, 3], x: 40, y: 50 };
const soldier = { id: 2, owned: true, type: 'e1', x: 1, y: 1, health: 100, idle: false, movable: true, can_attack: true };
const state = (tick, extra = {}) => ({ session_id: session, tick, actors: [soldier], queues: [], cash: 1000,
  power: { provided: 100, drained: 50 }, ...extra });
const event = (kind, action, extra = {}) => ({ event: kind, session_id: session, sequence: 1,
  observed_tick: 10, tick: 12, ...(action ? { action } : {}), ...extra });
function fixture(action = produce) {
  return { session, sequence: 1, command: { session_id: session, sequence: 1, observed_tick: 10, actions: [action] },
    before: state(10), after: state(30), events: [event('order_issued', action)] };
}

test('issued orders are acknowledged but not completed or successful observations', () => {
  const result = buildFeedback(fixture());
  assert.equal(result.acknowledgement, 'received');
  assert.equal(result.actions[0].status, 'issued');
  assert.equal(result.successful_observation, false);
  assert.equal(result.failure, false);
});

test('production queued and ready still require a new actor observation', () => {
  const input = fixture();
  for (const [done, status] of [[false, 'queued'], [true, 'production_ready']]) {
    input.after.queues = [{ actor_id: 10, queued: [{ name: 'e1', done }] }];
    const result = buildFeedback(input);
    assert.equal(result.actions[0].status, status);
    assert.equal(result.successful_observation, false);
  }
  input.after.actors.push({ ...soldier, id: 20 });
  const result = buildFeedback(input);
  assert.deepEqual(result.actions[0].observed.new_actor_ids, [20]);
  assert.equal(result.successful_observation, true);
});

test('one new actor is not counted twice for repeated production actions', () => {
  const input = fixture();
  input.command.actions.push({ ...produce });
  input.after.actors.push({ ...soldier, id: 20 });
  const result = buildFeedback(input);
  assert.equal(result.actions.filter(action => action.status === 'observed').length, 1);
});

test('ignores different sessions, sequences, observation ticks, targets, and future events', () => {
  for (const override of [{ session_id: 'old' }, { sequence: 2 }, { observed_tick: 9 },
    { tick: 9 }, { tick: 31 }, { action: { ...produce, actor_id: 11 } }]) {
    const input = fixture();
    input.events = [event('order_issued', produce, override)];
    input.after.actors.push({ ...soldier, id: 20 });
    const result = buildFeedback(input);
    assert.equal(result.actions[0].status, 'pending');
    assert.equal(result.acknowledgement, 'pending');
    assert.equal(result.successful_observation, false);
  }
});

test('a different-session command and stale or foreign snapshots cannot produce effects', () => {
  const input = fixture();
  input.command.session_id = 'old';
  assert.equal(buildFeedback(input).actions.length, 0);
  input.command.session_id = session;
  for (const after of [state(5), state(30, { session_id: 'old', actors: [{ ...soldier, id: 20 }] })]) {
    input.after = after;
    assert.equal(buildFeedback(input).successful_observation, false);
  }
});

test('observes only applied group members, preserving the exact requested action', () => {
  const input = fixture(move);
  input.before.actors.push({ ...soldier, id: 3 });
  input.after.actors = [{ ...soldier, x: 8 }, { ...soldier, id: 3, x: 9 }];
  input.events[0].applied_actor_ids = [2];
  const result = buildFeedback(input);
  assert.deepEqual(result.actions[0].action, move);
  assert.deepEqual(result.actions[0].observed.moved_actor_ids, [2]);
  assert.equal(result.successful_observation, true);
});

test('damage and missing units are observations but not successful attacks or confirmed deaths', () => {
  const input = fixture(move);
  input.before.actors.push({ ...soldier, id: 3 });
  input.after.actors = [{ ...soldier, health: 70 }];
  const result = buildFeedback(input);
  assert.deepEqual(result.actions[0].observed.damaged_actor_ids, [2]);
  assert.deepEqual(result.actions[0].observed.missing_actor_ids, [3]);
  assert.equal(result.successful_observation, false);
  assert.equal(result.failure, false);
});

test('stop requires a previously active unit to become idle', () => {
  const input = fixture({ kind: 'stop', actor_id: 2 });
  input.after.actors = [{ ...soldier, idle: true }];
  assert.equal(buildFeedback(input).successful_observation, true);
  input.before.actors = [{ ...soldier, idle: true }];
  assert.equal(buildFeedback(input).successful_observation, false);
});

test('rejection reasons reach feedback and partial rejection is not a failed round', () => {
  const input = fixture();
  input.events = [event('order_rejected', produce, { reason: 'production_queue_busy' })];
  assert.equal(buildFeedback(input).failure, true);
  assert.equal(buildFeedback(input).actions[0].reason, 'production_queue_busy');
  input.command.actions.push(move);
  input.events.push(event('order_issued', move));
  assert.equal(buildFeedback(input).failure, false);
  input.events = [event('command_rejected', null, { reason: 'stale_or_future_observation' })];
  assert.equal(buildFeedback(input).acknowledgement, 'rejected');
  assert.equal(buildFeedback(input).failure, true);
});

test('ack timeout fails only while acknowledgement is missing; duplicate replay rejection is harmless', () => {
  const input = fixture();
  input.events = [event('ack_timeout')];
  assert.equal(buildFeedback(input).failure, true);
  input.events.push(event('order_issued', produce));
  assert.equal(buildFeedback(input).failure, false);
  input.events.push(event('command_rejected', null, { reason: 'duplicate_or_out_of_order' }));
  assert.equal(buildFeedback(input).actions[0].status, 'issued');
  input.events = [];
  input.after.last_sequence = 1;
  assert.equal(buildFeedback(input).acknowledgement, 'received');
});

test('failure streak deduplicates polling, ignores pending, stops at three, and resets on observed progress', () => {
  const failed = buildFeedback({ session, controllerError: new Error('Unknown candidate ID.') });
  const pending = buildFeedback(fixture());
  let streak = advanceFailureStreak(null, failed, 'round-1');
  assert.equal(advanceFailureStreak(streak, failed, 'round-1').count, 1);
  assert.equal(advanceFailureStreak(streak, pending, 'round-2').count, 1);
  streak = advanceFailureStreak(streak, failed, 'round-2');
  streak = advanceFailureStreak(streak, failed, 'round-3');
  assert.equal(streak.stop, true);
  const input = fixture(move);
  input.after.actors = [{ ...soldier, x: 8 }];
  streak = advanceFailureStreak(streak, buildFeedback(input), 'round-4');
  assert.equal(streak.count, 0);
  assert.equal(streak.stop, false);
  assert.equal(advanceFailureStreak({ ...streak, count: 2 }, { ...failed, session_id: 'new' }, 'round-1').count, 1);
});

test('bounded tail loading ignores foreign sessions, malformed JSON, and unfinished appends', async () => {
  const directory = await mkdtemp(path.join(tmpdir(), 'llm-feedback-'));
  try {
    const file = path.join(directory, 'evidence.jsonl');
    const records = [event('order_issued', produce, { session_id: 'old' }), event('order_issued', produce),
      event('order_rejected', move, { reason: 'invalid_target' })];
    await writeFile(file, records.map(record => JSON.stringify(record) + '\n').join('') + '{bad}\n{"event":');
    const result = await readEvidenceTail(file, { session, maxEvents: 1 });
    assert.equal(result.events.length, 1);
    assert.equal(result.events[0].event, 'order_rejected');
    assert.equal(result.truncated, true);
    assert.equal(result.unavailable, null);
    assert.equal((await readEvidenceTail(file)).unavailable, 'missing_session');
    const bounded = await readEvidenceTail(file, { session, maxBytes: 80 });
    assert.equal(bounded.events.length, 0);
    assert.equal(bounded.truncated, true);
    assert.ok((await readEvidenceTail(directory, { session })).unavailable);
    assert.equal((await readEvidenceTail(path.join(directory, 'missing'), { session })).unavailable, 'ENOENT');
  } finally { assert.equal(path.dirname(path.resolve(directory)), path.resolve(tmpdir())); await rm(directory, { recursive: true, force: true }); }
});

test('aggregate changes expose army losses, building growth, cash and power without declaring kills', () => {
  const input = fixture();
  input.after = state(30, { cash: 700, power: { provided: 100, drained: 80 }, actors: [
    { id: 20, owned: true, type: 'brik', is_building: true },
    { id: 21, owned: true, type: 'brik', is_building: true },
  ] });
  const changes = buildFeedback(input).state_changes;
  assert.deepEqual(changes.owned_combat, { before: 1, after: 0, delta: -1 });
  assert.equal(changes.owned_buildings.delta, 2);
  assert.equal(changes.cash.delta, -300);
  assert.equal(changes.power.after.drained, 80);
  assert.equal(changes.missing_owned_actor_count, 1);
  assert.equal(changes.new_owned_actor_count, 2);
  assert.deepEqual(changes.type_changes.find(item => item.type === 'brik'), { type: 'brik', before: 0, after: 2, delta: 2 });
});
