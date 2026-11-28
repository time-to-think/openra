import { readFile, stat, mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { verifyEvidence } from './verify.mjs';
import { buildCandidates } from './tuning-candidates.mjs';

const FILE_LIMIT = 64 * 1024 * 1024;
const OUTPUT_LIMIT = 8 * 1024 * 1024;
async function records(file) {
  try {
    const metadata = await stat(file);
    if (metadata.size > FILE_LIMIT) throw new Error('Audit input exceeds the 64 MiB file limit.');
    const content = await readFile(file, 'utf8');
    const end = content.lastIndexOf('\n');
    let malformed = 0;
    const values = (end < 0 ? '' : content.slice(0, end)).split(/\r?\n/).filter(Boolean).flatMap(line => {
      try { return [JSON.parse(line)]; } catch { malformed++; return []; }
    });
    return { values, malformed, partial_line_ignored: end < content.length - 1 };
  } catch (error) {
    if (error.code === 'ENOENT') return { values: [], missing: true, malformed: 0 };
    throw error;
  }
}
export async function auditRun(directory, limit = 200) {
  const [decisions, evidence] = await Promise.all([
    records(path.join(directory, 'decisions.jsonl')),
    records(path.join(directory, 'Llm/evidence.jsonl')),
  ]);
  const verified = verifyEvidence(decisions.values, evidence.values);
  const start = decisions.values.findLastIndex(event => event.event === 'controller_started');
  const events = decisions.values.slice(Math.max(0, start)).filter(event =>
    !event.session_id || event.session_id === verified.session_id);
  const mode = events[0]?.mode || 'multi';
  const bridge = evidence.values.filter(event => event.session_id === verified.session_id);
  const feedback = events.filter(event => event.event === 'feedback_recorded');
  const runId = path.basename(path.resolve(directory));
  const { samples, stats } = buildCandidates(decisions.values, evidence.values, verified, runId, limit);
  let finalState = null;
  try {
    const file = path.join(directory, 'Llm/state.json');
    if ((await stat(file)).size > 4 * 1024 * 1024) throw new Error('State exceeds the 4 MiB limit.');
    const state = JSON.parse(await readFile(file, 'utf8'));
    if (state.session_id === verified.session_id)
      finalState = { tick: state.tick, win_state: state.win_state, game_over: state.game_over,
        cash: state.cash, power: state.power };
  } catch { }
  const latencies = {};
  const measured = events.some(event => event.event === 'model_call_finished') ?
    events.filter(event => ['model_call_finished', 'model_call_failed'].includes(event.event)) :
    events.filter(event => ['specialist_proposal', 'coordinator_decision', 'baseline_decision'].includes(event.event));
  for (const event of measured) {
    if (Number.isFinite(event.milliseconds)) (latencies[event.model] ||= []).push(event.milliseconds);
  }
  const latency = Object.fromEntries(Object.entries(latencies).map(([model, values]) => {
    values.sort((a, b) => a - b);
    return [model, { responses: values.length, median_ms: (values[Math.floor((values.length - 1) / 2)] + values[Math.floor(values.length / 2)]) / 2,
      p95_ms: values[Math.ceil(values.length * 0.95) - 1] }];
  }));
  return {
    samples,
    summary: {
      run: runId, mode, session_id: verified.session_id, controller_run: verified.run, ...stats,
      cooperation_verified: mode === 'single' ? null : verified.cooperation_verified,
      verifier_scope: 'Four-role cooperation only; baseline effects remain unverified by this verifier.',
      correlated_sequences: verified.correlated_sequences.length,
      issued_orders: bridge.filter(event => event.event === 'order_issued').length,
      correlated_issued_orders: verified.issued_orders, rejected_orders: verified.rejected_orders.length,
      production_witnesses: verified.production_witnesses.length, combat_witnesses: verified.combat_witnesses.length,
      final_state: finalState, latency,
      feedback: { records: feedback.length, failures: feedback.filter(event => event.feedback?.failure).length,
        records_with_observed_effect: feedback.filter(event => event.feedback?.successful_observation).length,
        stop_reason: events.findLast(event => event.event === 'controller_finished')?.stop_reason || null },
      input_integrity: { decisions: { missing: !!decisions.missing, malformed: decisions.malformed,
        partial_line_ignored: !!decisions.partial_line_ignored }, evidence: { missing: !!evidence.missing,
        malformed: evidence.malformed, partial_line_ignored: !!evidence.partial_line_ignored } },
      recommendation: 'Do not train these model outputs as gold. Review strategy errors and compare controlled baselines first.',
    },
  };
}
export function argumentsForAudit(args) {
  const result = { runs: [], out: null, limit: 200 };
  for (let i = 0; i < args.length; i += 2) {
    if (!args[i + 1]) throw new Error('Use --run <directory> [repeat], --out <new directory>, --limit <1..1000>.');
    if (args[i] === '--run') result.runs.push(path.resolve(args[i + 1]));
    else if (args[i] === '--out') result.out = path.resolve(args[i + 1]);
    else if (args[i] === '--limit') result.limit = Number(args[i + 1]);
    else throw new Error('Unknown audit option.');
  }
  if (!result.runs.length || result.runs.length > 10 || !result.out ||
    !Number.isInteger(result.limit) || result.limit < 1 || result.limit > 1000)
    throw new Error('Provide 1..10 run directories, a new output directory, and a limit from 1 through 1000.');
  if (new Set(result.runs).size !== result.runs.length) throw new Error('Duplicate run directories are not allowed.');
  return result;
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const config = argumentsForAudit(process.argv.slice(2));
  const summaries = [], lines = [];
  let bytes = 0, outputLimited = 0;
  for (const directory of config.runs) {
    const { samples, summary } = await auditRun(directory, config.limit);
    summaries.push(summary);
    for (const sample of samples) {
      const line = JSON.stringify(sample) + '\n';
      if (bytes + Buffer.byteLength(line) > OUTPUT_LIMIT) { outputLimited++; continue; }
      lines.push(line); bytes += Buffer.byteLength(line);
    }
  }
  const report = { created_at: new Date().toISOString(), gold_samples: 0, review_candidates: lines.length,
    candidate_limit_per_run: config.limit, output_bytes: bytes, output_limit_bytes: OUTPUT_LIMIT,
    samples_excluded_by_output_limit: outputLimited, runs: summaries };
  await mkdir(config.out, { recursive: false });
  await writeFile(path.join(config.out, 'candidates.jsonl'), lines.join(''), { flag: 'wx' });
  await writeFile(path.join(config.out, 'summary.json'), JSON.stringify(report, null, 2), { flag: 'wx' });
  console.log(JSON.stringify({ output: config.out, gold_samples: 0, review_candidates: lines.length,
    runs: summaries.map(item => ({ run: item.run, excluded: item.excluded, round_failures: item.round_failures,
      selected_actions: item.selected_actions, final_state: item.final_state })) }, null, 2));
}
