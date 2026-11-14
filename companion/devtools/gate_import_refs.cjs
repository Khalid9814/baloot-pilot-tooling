// Extract JavaScript/TypeScript module references without executing source files.
const path = require('node:path');
const { createRequire } = require('node:module');
const readline = require('node:readline');

const compilerCache = new Map();
const input = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
input.on('line', (line) => {
  let request;
  try {
    request = JSON.parse(line);
    const { repo, filename, content } = request;
    if (typeof repo !== 'string' || typeof filename !== 'string' || typeof content !== 'string') {
      throw new Error('request fields must be strings');
    }
    let ts = compilerCache.get(repo);
    if (!ts) {
      ts = process.env.GATE_TYPESCRIPT_MODULE
        ? require(process.env.GATE_TYPESCRIPT_MODULE)
        : createRequire(path.join(repo, 'package.json'))('typescript');
      compilerCache.set(repo, ts);
    }
    const ext = path.extname(filename).toLowerCase();
    const scriptKind = ext === '.tsx' ? ts.ScriptKind.TSX
      : ext === '.jsx' ? ts.ScriptKind.JSX
        : ['.js', '.mjs', '.cjs'].includes(ext) ? ts.ScriptKind.JS : ts.ScriptKind.TS;
    const source = ts.createSourceFile(filename, content, ts.ScriptTarget.Latest, true, scriptKind);
    if (source.parseDiagnostics.length) throw new Error('TypeScript parser reported syntax diagnostics');
    const imports = new Set();
    const fileReferences = new Set();
    for (const imported of ts.preProcessFile(content, true, true).importedFiles) {
      imports.add(imported.fileName);
    }
    function visit(node) {
      if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)
          && node.expression.name.text === 'join'
          && ts.isIdentifier(node.expression.expression)
          && node.expression.expression.text === 'path') {
        function collectPathParts(argument) {
          if (ts.isStringLiteralLike(argument)) fileReferences.add(argument.text);
          ts.forEachChild(argument, collectPathParts);
        }
        for (const argument of node.arguments) collectPathParts(argument);
      }
      if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier) {
        if (!ts.isStringLiteralLike(node.moduleSpecifier)) throw new Error('module specifier is not a string literal');
        imports.add(node.moduleSpecifier.text);
      }
      if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
        const argument = node.arguments[0];
        if (!argument || !ts.isStringLiteral(argument)) throw new Error('dynamic import is not a string literal');
        imports.add(argument.text);
      }
      if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === 'require') {
        const argument = node.arguments[0];
        if (!argument || !ts.isStringLiteral(argument)) throw new Error('require is not a string literal');
        imports.add(argument.text);
      }
      ts.forEachChild(node, visit);
    }
    visit(source);
    process.stdout.write(`${JSON.stringify({ ok: true, imports: [...imports], fileReferences: [...fileReferences] })}\n`);
  } catch (error) {
    process.stdout.write(`${JSON.stringify({ ok: false, error: error.message })}\n`);
  }
});
