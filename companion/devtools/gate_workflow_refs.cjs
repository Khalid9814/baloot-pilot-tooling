// Read workflow contracts with the repository's compiler, without executing tests.
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');

const repo = process.argv[2];
const ts = createRequire(path.join(repo, 'package.json'))('typescript');
// Dependencies come from workflow_composites.py's repository resolver bridge.
const { workflows, entries, dependencies = {} } = JSON.parse(fs.readFileSync(0, 'utf8'));
const directory = '.github/workflows';
const cache = new Map();

function inspect(filename) {
  if (cache.has(filename)) return cache.get(filename);
  const source = ts.createSourceFile(filename, fs.readFileSync(filename, 'utf8'), ts.ScriptTarget.Latest, true);
  if (source.parseDiagnostics.length) throw new Error(`cannot parse workflow contract ${path.relative(repo, filename)}`);
  const result = { all: false, nodeTest: false, workflows: new Set(), imports: [] };
  cache.set(filename, result);
  function record(value) {
    value = path.posix.normalize(value);
    if (value === directory || value === `${directory}/`) result.all = true;
    if (workflows.includes(value)) result.workflows.add(value);
    for (const name of workflows) {
      if ((dependencies[name] || []).some((dependency) => value === dependency
          || value === path.posix.dirname(dependency) || value === '.github/actions')) {
        result.workflows.add(name);
      }
    }
  }
  function visit(node) {
    if (ts.isStringLiteralLike(node)) record(node.text);
    if (ts.isTemplateExpression(node)) record(node.head.text);
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)
        && ['join', 'resolve'].includes(node.expression.name.text)) {
      // Support path.join(root, '.github', 'workflows', 'file.yml') as well.
      const start = node.arguments.findIndex((arg) => ts.isStringLiteralLike(arg)
        && (arg.text === '.github' || arg.text === directory));
      if (start >= 0) {
        const pieces = [];
        for (const arg of node.arguments.slice(start)) {
          if (!ts.isStringLiteralLike(arg)) break;
          pieces.push(arg.text);
        }
        record(path.posix.join(...pieces));
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
  for (const { fileName } of ts.preProcessFile(source.text, true, true).importedFiles) {
    if (fileName === 'node:test') result.nodeTest = true;
    if (!fileName.startsWith('.')) continue;
    const resolved = ts.resolveModuleName(fileName, filename, { allowJs: true }, ts.sys).resolvedModule;
    // Unbuilt dist imports have no source contract to contribute. They are not
    // coverage evidence; every changed workflow still needs a discovered test.
    if (!resolved) continue;
    const dependency = fs.realpathSync(resolved.resolvedFileName);
    const relative = path.relative(repo, dependency);
    if (relative.split(path.sep).includes('..') || path.isAbsolute(relative) || relative.split(path.sep).includes('node_modules')) continue;
    if (['.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.mts', '.cts'].includes(path.extname(relative))) {
      result.imports.push(dependency);
    }
  }
  return result;
}

const coverage = Object.fromEntries(workflows.map((name) => [name, []]));
for (const entry of entries) {
  const pending = [path.join(repo, entry)], seen = new Set(), matched = new Set();
  let nodeTest = false;
  while (pending.length) {
    const filename = pending.pop();
    if (seen.has(filename)) continue;
    seen.add(filename);
    const contract = inspect(filename);
    nodeTest ||= contract.nodeTest;
    for (const name of workflows) if (contract.all || contract.workflows.has(name)) matched.add(name);
    pending.push(...contract.imports);
  }
  if (nodeTest) for (const name of matched) coverage[name].push(entry);
}
process.stdout.write(JSON.stringify(coverage));
