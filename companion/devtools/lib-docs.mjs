#!/usr/bin/env node

import { existsSync, readFileSync, readdirSync, realpathSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const REPO_ROOT = path.resolve(process.env.LIBDOCS_ROOT || process.cwd());
const ts = createRequire(path.join(REPO_ROOT, 'package.json'))('typescript');
const ALLOWLIST_PATH = path.join(import.meta.dirname, 'library-docs-sources.json');
const DEFAULT_MAX_LINES = 80;
const MAX_MAX_LINES = 500;

function readJson(file) {
  return JSON.parse(readFileSync(file, 'utf8'));
}

function packageLockEntry(lock, packageName) {
  return lock.packages?.[`node_modules/${packageName}`] ?? null;
}

function resolvePackageRoot(packageName, workspaceRoot) {
  const requireFromWorkspace = createRequire(path.join(workspaceRoot, 'package.json'));
  const searchPaths = requireFromWorkspace.resolve.paths(packageName) ?? [];
  for (const searchPath of searchPaths) {
    const candidate = path.join(searchPath, ...packageName.split('/'));
    const manifestPath = path.join(candidate, 'package.json');
    if (!existsSync(manifestPath)) continue;
    const manifest = readJson(manifestPath);
    if (manifest.name === packageName) return { root: realpathSync(candidate), manifest };
  }

  const entries = [];
  try {
    entries.push(requireFromWorkspace.resolve(packageName));
  } catch {
    // Type-only packages often have no Node.js runtime entry.
  }
  const typeScriptEntry = ts.resolveModuleName(
    packageName,
    path.join(workspaceRoot, '__lib_docs_resolver__.ts'),
    {
      module: ts.ModuleKind.NodeNext,
      moduleResolution: ts.ModuleResolutionKind.NodeNext,
      resolvePackageJsonExports: true,
      resolvePackageJsonImports: true,
    },
    ts.sys,
  ).resolvedModule?.resolvedFileName;
  if (typeScriptEntry) entries.push(typeScriptEntry);
  for (const entry of entries) {
    let current = path.dirname(realpathSync(entry));
    while (current.startsWith(path.resolve(workspaceRoot, 'node_modules')) || current !== path.parse(current).root) {
      const manifestPath = path.join(current, 'package.json');
      if (existsSync(manifestPath)) {
        const manifest = readJson(manifestPath);
        if (manifest.name === packageName) return { root: current, manifest };
      }
      const parent = path.dirname(current);
      if (parent === current) break;
      current = parent;
    }
  }
  if (!entries.length) throw new Error(`Package ${packageName} is not installed in ${path.relative(REPO_ROOT, workspaceRoot) || '.'}.`);
  throw new Error(`Could not find package metadata for ${packageName}.`);
}

function findDeclarationTargets(value, result) {
  if (typeof value === 'string') {
    if (/\.d\.(?:ts|mts|cts)$/.test(value)) result.add(value);
    return;
  }
  if (Array.isArray(value)) {
    for (const entry of value) findDeclarationTargets(entry, result);
    return;
  }
  if (value && typeof value === 'object') {
    for (const entry of Object.values(value)) findDeclarationTargets(entry, result);
  }
}

function filesUnder(directory, predicate, output = []) {
  if (!existsSync(directory)) return output;
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const fullPath = path.join(directory, entry.name);
    if (entry.isDirectory()) filesUnder(fullPath, predicate, output);
    else if (entry.isFile() && predicate(fullPath)) output.push(fullPath);
  }
  return output;
}

function packageDocSources(packageRoot, manifest) {
  const found = new Set();
  for (const file of readdirSync(packageRoot, { withFileTypes: true })) {
    if (!file.isFile()) continue;
    if (/^(readme|changelog|history)(\.|$)/i.test(file.name) || /^llms(?:-full)?\.txt$/i.test(file.name)) {
      found.add(path.join(packageRoot, file.name));
    }
  }
  for (const file of filesUnder(path.join(packageRoot, 'docs'), (item) => item.toLowerCase().endsWith('.md'))) found.add(file);

  const declarationTargets = new Set();
  if (manifest.types) declarationTargets.add(manifest.types);
  if (manifest.typings) declarationTargets.add(manifest.typings);
  findDeclarationTargets(manifest.exports, declarationTargets);
  for (const target of declarationTargets) {
    const fullPath = path.resolve(packageRoot, target);
    if (fullPath.startsWith(`${packageRoot}${path.sep}`) && existsSync(fullPath) && /\.d\.(?:ts|mts|cts)$/.test(fullPath)) found.add(fullPath);
  }
  return [...found].sort();
}

export function inspectPackage(packageName, { workspaceRoot = REPO_ROOT, lockPath = path.join(workspaceRoot, 'package-lock.json') } = {}) {
  if (packageName === 'node') {
    let lockedVersion = null;
    if (existsSync(lockPath)) lockedVersion = packageLockEntry(readJson(lockPath), packageName)?.version ?? null;
    return {
      packageName,
      root: null,
      manifest: null,
      installedVersion: process.versions.node,
      lockedVersion,
      mismatch: lockedVersion !== null && lockedVersion !== process.versions.node,
      sources: [],
      runtime: true,
    };
  }
  const { root, manifest } = resolvePackageRoot(packageName, workspaceRoot);
  const lock = existsSync(lockPath) ? readJson(lockPath) : {};
  const lockedVersion = packageLockEntry(lock, packageName)?.version ?? null;
  return {
    packageName,
    root,
    manifest,
    installedVersion: manifest.version ?? 'unknown',
    lockedVersion,
    mismatch: lockedVersion !== null && lockedVersion !== manifest.version,
    sources: packageDocSources(root, manifest),
    runtime: false,
  };
}

function words(concept) {
  return concept.trim().split(/\s+/).filter(Boolean);
}

function searchableText(line) {
  return line.replace(/\]\([^)]*\)/g, ']').replace(/<https?:\/\/[^>]*>/gi, '');
}

function matchCount(line, conceptWords) {
  const text = searchableText(line);
  let score = 0;
  for (const word of conceptWords) {
    const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    score += [...text.matchAll(new RegExp(`(?<![\\w$])${escaped}(?![\\w$])`, 'gi'))].length;
  }
  return score;
}

function declarationBlock(content, sourceFile, index) {
  const lineStart = sourceFile.getPositionOfLineAndCharacter(index, 0);
  const line = sourceFile.text.slice(lineStart).split(/\r?\n/, 1)[0];
  const declarationStart = lineStart + (line.length - line.trimStart().length);
  let declarationNode;
  function findDeclaration(node) {
    if (node.getStart(sourceFile) === declarationStart) declarationNode = node;
    ts.forEachChild(node, findDeclaration);
  }
  findDeclaration(sourceFile);

  const comments = declarationNode ? ts.getLeadingCommentRanges(content, declarationNode.pos) ?? [] : [];
  let start = index;
  let nextStart = declarationStart;
  for (let commentIndex = comments.length - 1; commentIndex >= 0; commentIndex -= 1) {
    const comment = comments[commentIndex];
    if (content.slice(comment.end, nextStart).trim() !== '') break;
    start = sourceFile.getLineAndCharacterOfPosition(comment.pos).line;
    nextStart = comment.pos;
  }
  return { start, end: index };
}

function declarationForJsDoc(sourceFile, index) {
  const matchPosition = sourceFile.getPositionOfLineAndCharacter(index, 0);
  let excerpt;
  function findJsDoc(node) {
    if (node.jsDoc?.some((comment) => comment.pos <= matchPosition && matchPosition < comment.end)) {
      const comments = ts.getLeadingCommentRanges(sourceFile.text, node.pos) ?? [];
      const start = comments.length > 0 ? sourceFile.getLineAndCharacterOfPosition(comments[0].pos).line : index;
      const end = sourceFile.getLineAndCharacterOfPosition(node.end).line;
      excerpt = { start, end };
    }
    ts.forEachChild(node, findJsDoc);
  }
  findJsDoc(sourceFile);
  return excerpt;
}

function isDeclaration(line) {
  return /^\s*(?:export\s+)?(?:declare\s+)?(?:abstract\s+)?(?:interface|type|class|function|const|let|var|enum|namespace)\b/.test(line);
}

export function matchingExcerpts(filePath, concept, maxLines = MAX_MAX_LINES) {
  const content = readFileSync(filePath, 'utf8');
  const lines = content.split(/\r?\n/);
  const queryWords = words(concept);
  const declarations = /\.d\.(?:ts|mts|cts)$/.test(filePath);
  const sourceFile = declarations ? ts.createSourceFile(filePath, content, ts.ScriptTarget.Latest, true) : null;
  const candidates = [];
  let activeFence = null;
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    const fence = line.match(/^\s{0,3}(`{3,}|~{3,})/);
    if (fence) {
      const marker = fence[1];
      if (activeFence && marker[0] === activeFence.character && marker.length >= activeFence.length) activeFence = null;
      else if (!activeFence) activeFence = { character: marker[0], length: marker.length };
      continue;
    }
    const count = matchCount(line, queryWords);
    if (!count) continue;
    const heading = !activeFence && /^\s{0,3}#{1,6}\s+/.test(line);
    const declarationLine = declarations && isDeclaration(line);
    const jsDocDeclaration = sourceFile ? declarationForJsDoc(sourceFile, index) : null;
    const declaration = declarationLine || Boolean(jsDocDeclaration);
    const contextStart = Math.max(0, index - 2);
    const contextEnd = Math.min(lines.length - 1, index + 2);
    const surroundingMatches = lines.slice(contextStart, contextEnd + 1)
      .reduce((total, contextLine, offset) => total + (contextStart + offset === index ? 0 : matchCount(contextLine, queryWords)), 0);
    let start = Math.max(0, index - (heading || declaration ? 0 : 1));
    let end = Math.min(lines.length - 1, index + (heading || declaration ? 0 : 1));
    if (jsDocDeclaration) ({ start, end } = jsDocDeclaration);
    else if (declarationLine && sourceFile) ({ start, end } = declarationBlock(content, sourceFile, index));
    const snippet = lines.slice(start, end + 1);
    const score = (heading ? 1_000_000 : declaration ? 500_000 : 0) + count * 10 + Math.min(surroundingMatches, 20);
    candidates.push({ start, end, matchIndex: index, lines: snippet, score });
  }
  candidates.sort((a, b) => b.score - a.score || a.start - b.start);
  const selected = [];
  const occupied = new Set();
  let used = 0;
  for (const candidate of candidates) {
    if (candidate.lines.every((_, offset) => occupied.has(candidate.start + offset))) continue;
    const remaining = maxLines - used;
    if (remaining <= 0) break;
    const matchOffset = candidate.matchIndex - candidate.start;
    const offset = remaining <= matchOffset ? matchOffset : 0;
    const take = candidate.lines.slice(offset, offset + remaining);
    if (take.length === 0) continue;
    selected.push({ start: candidate.start + offset + 1, matchLine: candidate.matchIndex + 1, lines: take, score: candidate.score });
    for (let lineOffset = 0; lineOffset < take.length; lineOffset += 1) occupied.add(candidate.start + offset + lineOffset);
    used += take.length;
  }
  selected.sort((a, b) => a.start - b.start);
  return selected;
}

export function selectRankedExcerpts(files, concept, maxLines = DEFAULT_MAX_LINES) {
  const excerpts = files.flatMap((file) => matchingExcerpts(file, concept).map((match) => ({ file, line: match.start, ...match })));
  excerpts.sort((a, b) => b.score - a.score || a.file.localeCompare(b.file) || a.line - b.line);
  let remaining = maxLines;
  const selected = [];
  for (const excerpt of excerpts) {
    if (remaining <= 0) break;
    const matchOffset = excerpt.matchLine - excerpt.line;
    const offset = remaining <= matchOffset ? matchOffset : 0;
    const lines = excerpt.lines.slice(offset, offset + remaining);
    if (!lines.length) continue;
    selected.push({ ...excerpt, line: excerpt.line + offset, lines });
    remaining -= lines.length;
  }
  return selected.sort((a, b) => a.file.localeCompare(b.file) || a.line - b.line);
}

function validAllowlist(allowlist) {
  const hosts = new Set(allowlist.allowedHosts ?? []);
  for (const host of hosts) {
    if (host !== host.toLowerCase() || host.includes('/') || host.includes(':')) throw new Error('The committed documentation allowlist contains an invalid host.');
  }
  for (const [name, entry] of Object.entries(allowlist.packages ?? {})) {
    for (const rawUrl of entry.urls ?? []) {
      const url = new URL(rawUrl);
      if (url.protocol !== 'https:' || url.username || url.password || !hosts.has(url.hostname)) {
        throw new Error(`The committed documentation allowlist has an unsafe URL for ${name}.`);
      }
    }
  }
  return hosts;
}

function approvedUrl(rawUrl, hosts) {
  let url;
  try {
    url = new URL(rawUrl);
  } catch {
    throw new Error('Invalid URL.');
  }
  if (url.protocol !== 'https:' || url.username || url.password || (url.port && url.port !== '443') || !hosts.has(url.hostname)) {
    throw new Error('Refusing URL: only credential-free HTTPS URLs on allowlisted hosts are permitted.');
  }
  return url;
}

export async function fetchApprovedUrl(rawUrl, { allowlist, fetchImpl = fetch } = {}) {
  const hosts = validAllowlist(allowlist);
  let url = approvedUrl(rawUrl, hosts);

  let response;
  for (let redirects = 0; redirects <= 5; redirects += 1) {
    response = await fetchImpl(url, { method: 'GET', redirect: 'manual', headers: { accept: 'text/html,text/plain,application/json;q=0.9,*/*;q=0.1' } });
    if (![301, 302, 303, 307, 308].includes(response.status)) break;
    if (redirects === 5) throw new Error('Refusing redirect: too many redirects.');
    const location = response.headers.get('location');
    if (!location) throw new Error('Refusing redirect without a location.');
    url = approvedUrl(new URL(location, url).toString(), hosts);
  }
  if (!response.ok) throw new Error(`Documentation fetch failed with HTTP ${response.status}.`);
  const body = await response.text();
  return { body };
}

function parseArgs(args) {
  const options = { workspace: null, sources: false, fetchUrl: null, maxLines: DEFAULT_MAX_LINES, positionals: [] };
  for (let index = 0; index < args.length; index += 1) {
    const arg = args[index];
    if (arg === '--workspace') {
      options.workspace = args[++index];
      if (!options.workspace) throw new Error('--workspace requires a workspace name.');
    }
    else if (arg === '--sources') options.sources = true;
    else if (arg === '--fetch') options.fetchUrl = args[++index];
    else if (arg === '--max-lines') options.maxLines = Number(args[++index]);
    else if (arg.startsWith('--')) throw new Error(`Unknown option: ${arg}`);
    else options.positionals.push(arg);
  }
  if (options.workspace && options.workspace !== 'admin-web') throw new Error('Only --workspace admin-web is supported.');
  if (!Number.isInteger(options.maxLines) || options.maxLines < 1 || options.maxLines > MAX_MAX_LINES) {
    throw new Error(`--max-lines must be an integer from 1 to ${MAX_MAX_LINES}.`);
  }
  if (!options.fetchUrl && options.positionals.length < 1) throw new Error('Usage: npm run lib-docs -- <package> [concept] [--workspace admin-web] [--sources] [--max-lines N]');
  if (options.positionals.length > 2) throw new Error('Provide a package and at most one concept string.');
  return options;
}

export async function main(args = process.argv.slice(2), { fetchImpl = fetch, inspectPackageImpl = inspectPackage } = {}) {
  try {
    const options = parseArgs(args);
    const allowlist = readJson(ALLOWLIST_PATH);
    if (options.fetchUrl) {
      const result = await fetchApprovedUrl(options.fetchUrl, { allowlist, fetchImpl });
      const body = result.body.split(/\r?\n/).slice(0, options.maxLines).join('\n');
      console.log(JSON.stringify(body));
      return;
    }

    const packageName = options.positionals[0];
    const concept = options.positionals[1];
    const workspaceRoot = options.workspace ? path.join(REPO_ROOT, options.workspace) : REPO_ROOT;
    const lockPath = path.join(workspaceRoot, 'package-lock.json');
    const info = inspectPackageImpl(packageName, { workspaceRoot, lockPath });
    console.log(`${packageName}: installed ${info.installedVersion}; locked ${info.lockedVersion ?? 'not present in package-lock.json'}${info.mismatch ? ' (MISMATCH)' : ''}`);
    if (options.sources) {
      const urls = allowlist.packages?.[packageName]?.urls ?? [];
      console.log(urls.length ? `Official documentation sources:\n${urls.map((url) => `- ${url}`).join('\n')}` : 'No curated official documentation URLs are listed for this package.');
    }
    if (concept) {
      const selected = selectRankedExcerpts(info.sources, concept, options.maxLines);
      if (!selected.length) console.log(`No whole-word matches for “${concept}” in ${info.sources.length} documentation sources.`);
      for (const excerpt of selected) {
        console.log(`\n${path.relative(info.root ?? REPO_ROOT, excerpt.file)}:${excerpt.line}`);
        console.log(excerpt.lines.map((line, index) => `${String(excerpt.line + index).padStart(5)} | ${line}`).join('\n'));
      }
    } else if (!options.sources) {
      console.log(info.sources.length ? `Documentation sources (${info.sources.length}):\n${info.sources.map((file) => `- ${path.relative(info.root ?? REPO_ROOT, file)}`).join('\n')}` : 'No supported documentation sources found in this package.');
    }
  } catch (error) {
    console.error(error instanceof Error ? error.message : 'Library docs command failed.');
    process.exitCode = 1;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) await main();
