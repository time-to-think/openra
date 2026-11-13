import http from 'node:http';
import { readFile, realpath } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { listRuns, readRun, MonitorError } from './monitor-data.mjs';

const moduleDirectory = path.dirname(fileURLToPath(import.meta.url));
const staticDirectory = path.join(moduleDirectory, 'monitor');
const assets = new Map([
  ['/', ['index.html', 'text/html; charset=utf-8']],
  ['/styles.css', ['styles.css', 'text/css; charset=utf-8']],
  ['/app.mjs', ['app.mjs', 'text/javascript; charset=utf-8']],
  ['/view.mjs', ['view.mjs', 'text/javascript; charset=utf-8']],
  ['/labels.mjs', ['labels.mjs', 'text/javascript; charset=utf-8']],
]);
export function options(args = process.argv.slice(2)) {
  const result = { port: 18765, runs: path.resolve(moduleDirectory, '../../Support/llm-live/runs') };
  for (let i = 0; i < args.length; i++) {
    const port = args[i].match(/^--port(?:=)?(\d+)$/);
    if (port) result.port = Number(port[1]);
    else if (args[i] === '--port' && args[i + 1]) result.port = Number(args[++i]);
    else if (args[i] === '--runs' && args[i + 1]) result.runs = path.resolve(args[++i]);
    else throw new Error('Expected --port <number> or --runs <directory>.');
  }
  if (!Number.isInteger(result.port) || result.port < 1 || result.port > 65535)
    throw new Error('Port must be an integer from 1 through 65535.');
  return result;
}
export function requestHandler(config) {
  const hosts = new Set(['127.0.0.1:' + config.port, 'localhost:' + config.port]);
  const origins = new Set([...hosts].map(host => 'http://' + host));
  return async (request, response) => {
    const send = (status, value, type = 'application/json; charset=utf-8') => {
      response.writeHead(status, {
        'Content-Type': type, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
        'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer',
        'Content-Security-Policy': "default-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; " +
          "script-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'",
      });
      response.end(type.startsWith('application/json') ? JSON.stringify(value) : value);
    };
    try {
      if (!hosts.has(request.headers.host) ||
        (request.headers.origin && !origins.has(request.headers.origin)) ||
        request.headers['sec-fetch-site'] === 'cross-site')
        throw new MonitorError(403, 'Only local monitor requests are allowed.');
      if (request.method !== 'GET') throw new MonitorError(405, 'Only GET is supported.');
      const url = new URL(request.url, 'http://127.0.0.1:' + config.port);
      if (url.pathname === '/api/health')
        return send(200, { ok: true, service: 'openra-llm-monitor' });
      if (url.pathname === '/api/runs') return send(200, await listRuns(config.runs));
      if (url.pathname === '/api/run') {
        if (url.searchParams.getAll('name').length !== 1)
          throw new MonitorError(400, 'Exactly one run name is required.');
        return send(200, await readRun(config.runs, url.searchParams.get('name')));
      }
      const asset = assets.get(url.pathname);
      if (!asset) throw new MonitorError(404, 'Not found.');
      const root = await realpath(staticDirectory);
      const file = await realpath(path.join(root, asset[0]));
      if (path.relative(root, path.dirname(file)) !== '')
        throw new MonitorError(403, 'Static file is outside the monitor directory.');
      return send(200, await readFile(file), asset[1]);
    } catch (error) {
      const status = error.status || (error.code === 'ENOENT' ? 404 : 500);
      send(status, { error: error instanceof MonitorError ? error.message :
        status === 404 ? 'Not found.' : 'Monitor could not read the requested data.' });
    }
  };
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const config = options();
  const server = http.createServer(requestHandler(config));
  server.listen(config.port, '127.0.0.1', () =>
    console.log(JSON.stringify({ service: 'openra-llm-monitor', url: 'http://127.0.0.1:' + config.port })));
  for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => server.close());
}
