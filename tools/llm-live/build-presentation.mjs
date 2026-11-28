import { readFile, writeFile, mkdir, stat } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const version = '6.0.2';
const runtime = path.join(root, 'Support/llm-live/revealjs-' + version);
const source = 'https://raw.githubusercontent.com/hakimel/reveal.js/' + version + '/';
const assets = {
  'dist/reveal.js': 'aa1bbbf2617b23a623b23612cb3c5bdb63de512e652bf20fcfa832b045d37844',
  'dist/reveal.css': '5c38071afd0e46673eda82211146fbcf4e66b671a8a86f9763e1c3b0a883c271',
  LICENSE: 'b2883e4b610bfa1b4d8fff84c4d4b825cc7d553cbd9fec4777c04068a2859dc0',
};
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
async function boundedRead(file, maximum) {
  const metadata = await stat(file);
  if (!metadata.isFile() || metadata.size > maximum) throw new Error('Input must be a bounded regular file: ' + path.basename(file));
  return readFile(file);
}
async function runtimeAsset(name) {
  const location = path.join(runtime, name);
  let bytes;
  try { bytes = await boundedRead(location, 2 * 1024 * 1024); }
  catch (error) {
    if (error.code !== 'ENOENT') throw error;
    const response = await fetch(source + name, { redirect: 'error', signal: AbortSignal.timeout(20000) });
    if (!response.ok) throw new Error('Official Reveal.js download failed: ' + response.status);
    bytes = Buffer.from(await response.arrayBuffer());
    if (bytes.length > 2 * 1024 * 1024) throw new Error('Reveal.js asset exceeds the allowed size.');
    if (digest(bytes) !== assets[name]) throw new Error('Official Reveal.js asset hash differs.');
    await mkdir(path.dirname(location), { recursive: true });
    await writeFile(location, bytes, { flag: 'wx' });
  }
  if (digest(bytes) !== assets[name]) throw new Error('Cached Reveal.js asset hash differs: ' + name);
  return bytes;
}
export function portableReport(report) {
  if (!report?.protocol || !Array.isArray(report.runs) || !report.runs.length || report.runs.length > 12 ||
    !Array.isArray(report.protocol.seeds) || !report.protocol.seeds.length ||
    report.protocol.seeds.some(seed => !Number.isInteger(seed)) || !/^[a-f0-9]{64}$/i.test(report.config_hash) ||
    report.runs.some(run => !['single', 'multi'].includes(run.mode) ||
      !['win', 'loss', 'unfinished'].includes(run.outcome) || typeof run.valid !== 'boolean' ||
      !report.protocol.seeds.includes(run.seed)))
    throw new Error('Use a completed benchmark report.json with one to twelve run summaries.');
  const numeric = value => Number.isFinite(value) ? value : null;
  // Keep only typed presentation fields. Raw errors, local paths, and game logs are not exported.
  return { config_hash: report.config_hash, protocol: {
    seeds: report.protocol.seeds, max_tick: numeric(report.protocol.max_tick), decision_ticks: numeric(report.protocol.decision_ticks),
  }, runs: report.runs.map(run => ({
    seed: run.seed, mode: run.mode, outcome: run.outcome, valid: run.valid,
    issued_orders: numeric(run.issued_orders), order_rejections: numeric(run.order_rejections),
    final: { army: numeric(run.final?.army) }, observed_new_owned_actors: { army: numeric(run.observed_new_owned_actors?.army) },
    latency: { p95_ms: numeric(run.latency?.p95_ms) }, problem_count: Array.isArray(run.problems) ? run.problems.length : 0,
  })) };
}
export async function buildPresentation(reportFile, outputDirectory, publicHtml = null) {
  const output = path.resolve(outputDirectory);
  if (publicHtml) {
    if (path.resolve(publicHtml) === path.join(output, 'index.html')) throw new Error('Public and offline HTML paths must differ.');
    try { await stat(path.resolve(publicHtml)); throw new Error('Use a new public HTML filename.'); }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
  }
  try { await stat(output); throw new Error('Use a new output directory.'); }
  catch (error) { if (error.code !== 'ENOENT') throw error; }
  const report = reportFile === '-' ? null : portableReport(JSON.parse(
    (await boundedRead(path.resolve(reportFile), 2 * 1024 * 1024)).toString('utf8').replace(/^\uFEFF/, '')));
  const relative = reportFile === '-' ? 'Campaign report pending' : path.relative(root, path.resolve(reportFile));
  const reportSource = relative.startsWith('..') ? path.basename(reportFile) : relative.split(path.sep).join('/');
  const safeJson = value => JSON.stringify(value).replaceAll('<', '\\u003c');
  let html = await readFile(path.join(root, 'docs/llm-live/presentation/index.html'), 'utf8');
  html = html.replace('/*CAMPAIGN_REPORT*/ null', safeJson(report))
    .replace(/\/\*CAMPAIGN_SOURCE\*\/ "[^"]*"/, safeJson(reportSource))
    .replaceAll('https://cdn.jsdelivr.net/npm/reveal.js@' + version, './reveal');
  const files = await Promise.all(Object.keys(assets).map(async name => [name, await runtimeAsset(name)]));
  await mkdir(output, { recursive: true });
  for (const [name, bytes] of files) {
    const target = path.join(output, 'reveal', name);
    await mkdir(path.dirname(target), { recursive: true });
    await writeFile(target, bytes, { flag: 'wx' });
  }
  await writeFile(path.join(output, 'index.html'), html, { flag: 'wx' });
  await writeFile(path.join(output, 'report-summary.json'), JSON.stringify(report, null, 2) + '\n', { flag: 'wx' });
  await writeFile(path.join(output, 'runtime-sources.json'), JSON.stringify({ version, source, sha256: assets }, null, 2) + '\n', { flag: 'wx' });
  await writeFile(path.join(output, 'README.txt'), 'Open index.html in a browser. No server or internet is required.\n' +
    'Use the arrow keys or space to advance. Press F for fullscreen and Esc for overview.\n' +
    'The campaign source is ' + reportSource + '. The report summary contains no raw model logs.\n', { flag: 'wx' });
  if (publicHtml) {
    await mkdir(path.dirname(path.resolve(publicHtml)), { recursive: true });
    const published = html.replaceAll('./reveal/dist/', 'https://cdn.jsdelivr.net/npm/reveal.js@' + version + '/dist/');
    await writeFile(path.resolve(publicHtml), published, { flag: 'wx' });
  }
  return { output, public_html: publicHtml ? path.resolve(publicHtml) : null, slides: 8, results: report?.runs.length || 0, offline: true };
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [reportFile, output, flag, publicHtml, ...extra] = process.argv.slice(2);
  if (!reportFile || !output || extra.length || (flag && (flag !== '--public-html' || !publicHtml)))
    throw new Error('Use: node build-presentation.mjs <report.json | -> <new-output-directory> [--public-html <new-file.html>]');
  console.log(JSON.stringify(await buildPresentation(reportFile, output, publicHtml)));
}
