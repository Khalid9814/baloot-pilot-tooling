// HTTP CONNECT proxy for sknana's internet failover (owner 2026-11-05 «نعم»).
// Library-first: uses the maintained `proxy` package (TooTallNate/proxy-agents) — createProxy over node:http.
// Bound to 127.0.0.1 ONLY: sknana reaches it through its authenticated ssh tunnel (ssh -L), never the open LAN.
const http = require('node:http');
const { createProxy } = require('proxy');

const PORT = Number(process.env.RELAY_PORT || 3128);
const server = createProxy(http.createServer());
server.on('connect', (req) => console.log(new Date().toISOString(), 'CONNECT', req.url));
server.listen(PORT, '127.0.0.1', () => console.log(new Date().toISOString(), `relay listening 127.0.0.1:${PORT}`));
