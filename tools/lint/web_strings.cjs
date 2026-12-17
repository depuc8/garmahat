// Extract runtime strings and JSX text with the TypeScript parser already used by infra.
const fs = require("node:fs");
const ts = require("../../infra/node_modules/typescript");

const strings = [];
for (const file of process.argv.slice(2)) {
  const source = ts.createSourceFile(file, fs.readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true);
  function add(node, value) {
    const { line } = source.getLineAndCharacterOfPosition(node.getStart(source));
    strings.push([file, line + 1, value]);
  }
  function visit(node) {
    if (ts.isTemplateExpression(node)) {
      add(node, node.head.text + node.templateSpans.map(span => " {value} " + span.literal.text).join(""));
    } else if (ts.isStringLiteralLike(node) || ts.isJsxText(node)) {
      add(node, node.text);
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
}
process.stdout.write(JSON.stringify(strings));
