import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseObject } from './ollama.mjs';

const roles = ['economy', 'production', 'combat'];
const signature = action => JSON.stringify({
  kind: action.kind,
  ...(action.kind === 'produce'
    ? { actor_id: action.actor_id, unit_type: action.unit_type }
    : { actor_ids: (action.actor_ids?.length ? action.actor_ids : [action.actor_id]).slice().sort((a, b) => a - b) }),
  ...(['move', 'attack_move', 'harvest'].includes(action.kind)
    ? action.target_id ? { target_id: action.target_id } : { x: action.x, y: action.y } : {}),
});
const sameActions = (left, right) => left.length === right.length &&
  left.every((action, index) => signature(action) === signature(right[index]));
function responseMatches(event) {
  try {
    const answer = parseObject(event.raw);
    return typeof event.model === 'string' && event.model.length > 0 &&
      typeof answer.summary === 'string' && answer.summary === event.answer?.summary &&
      Array.isArray(answer.choices) && Array.isArray(event.selected) &&
      JSON.stringify([...new Set(answer.choices)].sort()) ===
        JSON.stringify(event.selected.map(item => item.id).sort());
  } catch { return false; }
}

// Audit only the latest controller run. Success requires four model responses, accepted
// multi-role game orders, a new actor matching a production order, and later movement
// or damage of a commanded combat actor. These are correlated live-game effects,
// not evidence of winning strength or improvement over a single model.
export function verifyEvidence(decisions, evidence) {
  let run = 0, currentSession = null;
  const tagged = decisions.map(event => {
    if (event.event === 'controller_started') { run++; currentSession = null; }
    if (event.event === 'game_connected') currentSession = event.session_id;
    return { ...event, audit_run: run, audit_session: event.session_id || currentSession };
  });
  const connection = tagged.filter(event => event.event === 'game_connected' && event.audit_run === run).at(-1);
  const session = connection?.audit_session;
  const events = tagged.filter(event => connection && event.audit_run === connection.audit_run &&
    event.audit_session === session);
  const bridge = evidence.filter(event => session && event.session_id === session);
  const observations = bridge.filter(event => event.event === 'observation').flatMap(event => {
    try {
      const state = typeof event.state === 'string' ? JSON.parse(event.state) : event.state;
      return state?.session_id === session && Array.isArray(state.actors) ? [state] : [];
    } catch { return []; }
  }).sort((a, b) => a.tick - b.tick);
  const rounds = events.filter(event => event.event === 'coordinator_decision');
  const chains = [];
  for (const round of rounds) {
    if (!responseMatches(round)) continue;
    const proposals = roles.map(role => events.filter(event => event.event === 'specialist_proposal' &&
      event.round === round.round && event.role === role && responseMatches(event)).at(-1));
    if (proposals.some(proposal => !proposal)) continue;
    const offered = new Map(proposals.flatMap(proposal =>
      proposal.selected.map(item => [item.id, { ...item, role: proposal.role }])));
    if (round.selected.some(item => !offered.has(item.id) ||
      signature(item.action) !== signature(offered.get(item.id).action))) continue;
    const written = events.find(event => event.event === 'command_written' &&
      event.sequence === round.sequence && event.round === round.round &&
      event.observed_tick === round.observed_tick &&
      sameActions(event.actions || [], round.selected.map(item => item.action)));
    if (!written) continue;
    const expected = [...proposals.map(proposal => ({
      role: proposal.role, model: proposal.model, summary: proposal.answer.summary,
    })), { role: 'coordinator', model: round.model, summary: round.answer.summary }];
    const received = bridge.find(event => event.event === 'collaboration_received' &&
      event.sequence === round.sequence && event.observed_tick === round.observed_tick &&
      event.tick >= round.observed_tick && expected.every(contribution =>
        event.collaboration?.some(item => item.role === contribution.role &&
          item.model === contribution.model && item.summary === contribution.summary)));
    if (!received) continue;
    const issued = round.selected.flatMap(item => {
      const order = bridge.find(event => event.event === 'order_issued' &&
        event.sequence === round.sequence && event.observed_tick === round.observed_tick &&
        event.tick >= received.tick && signature(event.action) === signature(item.action));
      return order ? [{ ...order, role: offered.get(item.id).role }] : [];
    });
    chains.push({ round: round.round, sequence: round.sequence, issued });
  }
  const orders = chains.flatMap(chain => chain.issued);
  const firstSeen = new Map();
  for (const state of observations)
    for (const actor of state.actors)
      if (!firstSeen.has(actor.id)) firstSeen.set(actor.id, { ...actor, tick: state.tick });
  const production = [];
  const unmatchedProduction = orders.filter(item => item.action.kind === 'produce')
    .sort((left, right) => left.tick - right.tick);
  for (const actor of firstSeen.values()) {
    if (!actor.owned || actor.tick <= (observations[0]?.tick ?? Infinity)) continue;
    const index = unmatchedProduction.findIndex(item =>
      item.action.unit_type === actor.type && item.tick < actor.tick);
    if (index >= 0) {
      const [order] = unmatchedProduction.splice(index, 1);
      production.push({ actor_id: actor.id, type: actor.type,
        first_seen_tick: actor.tick, sequence: order.sequence });
    }
  }
  const combat = [];
  for (const order of orders.filter(item => ['move', 'attack_move'].includes(item.action.kind))) {
    for (const id of order.action.actor_ids?.length ? order.action.actor_ids : [order.action.actor_id]) {
      let prior;
      for (const state of observations) {
        const actor = state.actors.find(item => item.id === id);
        if (!actor) continue;
        if (prior && state.tick > order.tick && actor.owned && actor.movable && actor.can_attack) {
          const moved = actor.x !== prior.x || actor.y !== prior.y;
          const damaged = Number.isFinite(actor.health) && Number.isFinite(prior.health) &&
            actor.health < prior.health;
          if (moved || damaged) {
            combat.push({ actor_id: id, sequence: order.sequence, tick: state.tick, moved, damaged });
            break;
          }
        }
        prior = actor;
      }
    }
  }
  const multiRole = chains.filter(chain => new Set(chain.issued.map(order => order.role)).size >= 2);
  const gains = {};
  for (const actor of production) gains[actor.type] = (gains[actor.type] || 0) + 1;
  const started = tagged.find(event => event.event === 'controller_started' &&
    event.audit_run === connection?.audit_run);
  return {
    session_id: session || null, sessions: session ? [session] : [], run,
    actual_game_observations: observations.length,
    first_tick: observations[0]?.tick, last_tick: observations.at(-1)?.tick,
    models: started?.roles,
    specialist_responses: events.filter(event => event.event === 'specialist_proposal').length,
    coordinator_decisions: rounds.length, correlated_sequences: chains.map(chain => chain.sequence),
    rounds_accepting_multiple_roles: multiRole.length, issued_orders: orders.length,
    rejected_orders: bridge.filter(event => ['order_rejected', 'command_rejected'].includes(event.event)),
    building_placements: bridge.filter(event => event.event === 'building_placement_issued').length,
    observed_actor_gains: gains, production_witnesses: production, combat_witnesses: combat,
    observed_combat_units_moved: new Set(combat.filter(item => item.moved).map(item => item.actor_id)).size,
    observed_actors_damaged: new Set(combat.filter(item => item.damaged).map(item => item.actor_id)).size,
    failures: events.filter(event => event.event === 'round_failed'),
    final_win_state: observations.at(-1)?.win_state,
    cooperation_verified: observations.length > 1 && multiRole.length > 0 &&
      production.length > 0 && combat.length > 0,
  };
}

async function records(file) {
  try {
    return (await readFile(file, 'utf8')).split(/\r?\n/).filter(Boolean)
      .flatMap(line => { try { return [JSON.parse(line)]; } catch { return []; } });
  } catch { return []; }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const directory = path.resolve(process.argv[2] || 'Support/llm-live');
  const decisions = await records(path.join(directory, 'decisions.jsonl'));
  const evidence = await records(path.join(directory, 'Llm', 'evidence.jsonl'));
  const summary = { directory, ...verifyEvidence(decisions, evidence) };
  await writeFile(path.join(directory, 'verification.json'), JSON.stringify(summary, null, 2));
  console.log(JSON.stringify(summary, null, 2));
  if (!summary.cooperation_verified) process.exitCode = 1;
}
