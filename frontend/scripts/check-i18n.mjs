// i18n consistency check (npm run check:i18n).
//
// Fails when
//   * a t('key') / tEnum('group', ...) used in src is missing from en.json or bn.json,
//   * en.json and bn.json do not have the same keys,
//   * the {placeholders} of a message differ between en and bn,
//   * a message is empty.
// Reports (without failing) hard-coded JSX text and user-facing string attributes
// that were not extracted, with the files that have the most.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "@babel/parser";
import traverseModule from "@babel/traverse";

const traverse = traverseModule.default || traverseModule;
const SRC = fileURLToPath(new URL("../src", import.meta.url));
const load = (lang) => JSON.parse(readFileSync(join(SRC, "locales", `${lang}.json`), "utf8"));
const en = load("en");
const bn = load("bn");

const PLURAL_FORMS = new Set(["zero", "one", "two", "few", "many", "other"]);
const isPlural = (v) => v && typeof v === "object" && "other" in v && Object.keys(v).every((k) => PLURAL_FORMS.has(k));

function flatten(obj, prefix = "", out = new Map()) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (typeof v === "string" || isPlural(v)) out.set(key, v);
    else if (v && typeof v === "object") flatten(v, key, out);
    else out.set(key, v);
  }
  return out;
}
const enKeys = flatten(en);
const bnKeys = flatten(bn);
const prefixes = (keys) => new Set([...keys.keys()].flatMap((k) => k.split(".").map((_, i, a) => a.slice(0, i + 1).join(".") + ".")));
const enPrefixes = prefixes(enKeys);
const bnPrefixes = prefixes(bnKeys);

const placeholders = (v) => {
  const texts = typeof v === "string" ? [v] : isPlural(v) ? Object.values(v) : [];
  return [...new Set(texts.flatMap((s) => [...String(s).matchAll(/\{(\w+)\}/g)].map((m) => m[1])))].sort().join(",");
};

const errors = [];
for (const key of enKeys.keys()) if (!bnKeys.has(key)) errors.push(`missing in bn.json: ${key}`);
for (const key of bnKeys.keys()) if (!enKeys.has(key)) errors.push(`missing in en.json (extra in bn): ${key}`);
for (const [key, v] of enKeys) {
  const b = bnKeys.get(key);
  const empty = (x) => x === undefined || (typeof x === "string" ? !x.trim() : !isPlural(x) || Object.values(x).some((s) => !String(s).trim()));
  if (empty(v)) errors.push(`empty message in en.json: ${key}`);
  if (b !== undefined && empty(b)) errors.push(`empty message in bn.json: ${key}`);
  if (b !== undefined && placeholders(v) !== placeholders(b)) {
    errors.push(`placeholders differ for ${key}: en {${placeholders(v)}} vs bn {${placeholders(b)}}`);
  }
}

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(jsx?|mjs)$/.test(name) ? [path] : [];
  });
}

// Attributes that are read to the user (labels, tooltips, placeholders).
const TEXT_ATTRS = new Set(["aria-label", "aria-description", "aria-valuetext", "title", "placeholder", "alt", "label", "desc", "eyebrow", "intro", "help", "hint", "confirmLabel", "urlLabel", "totalLabel", "exitLabel"]);
// Text that is the same in every language (brand and product names, symbols).
const UNTRANSLATED = /^(StudyMate( AI)?|Google( Calendar| Gemini)?|Apple|Outlook|Gemini|English|বাংলা|EN|বাং|PDF|CSV|ICS|PWA|API|URL|HTTPS?|[A-Z]{2,5}\d*|[\s\p{P}\p{S}\d]*)$/u;
const SKIP_ELEMENTS = new Set(["code", "pre", "kbd", "style", "script"]);
const hardcoded = new Map();
const used = new Set();

for (const file of files(SRC)) {
  if (file.includes(`${join("src", "locales")}`)) continue;
  const rel = relative(SRC, file);
  const ast = parse(readFileSync(file, "utf8"), { sourceType: "module", plugins: ["jsx"] });
  const note = (node, text) => {
    const list = hardcoded.get(rel) || [];
    list.push(`${node.loc.start.line}: ${text.replace(/\s+/g, " ").trim().slice(0, 70)}`);
    hardcoded.set(rel, list);
  };
  traverse(ast, {
    CallExpression(path) {
      const { callee, arguments: args } = path.node;
      if (callee.type !== "Identifier" || !["t", "tEnum"].includes(callee.name)) return;
      const binding = path.scope.getBinding(callee.name);
      if (binding && binding.kind === "module" && !/lib\/i18n(\.js)?$/.test(binding.path.parent.source?.value || "")) return;
      if (!binding && !rel.endsWith(join("lib", "i18n.js"))) return;
      const [first] = args;
      if (!first) return;
      const where = `${rel}:${path.node.loc.start.line}`;
      if (callee.name === "tEnum") {
        if (first.type === "StringLiteral") {
          const p = `enums.${first.value}.`;
          if (!enPrefixes.has(p)) errors.push(`${where} tEnum group not in en.json: ${first.value}`);
          if (!bnPrefixes.has(p)) errors.push(`${where} tEnum group not in bn.json: ${first.value}`);
        }
        return;
      }
      // t(cond ? 'a.x' : 'a.y') checks both keys.
      const literals = (n) => (n.type === "StringLiteral" ? [n.value]
        : n.type === "ConditionalExpression" ? [...literals(n.consequent), ...literals(n.alternate)] : []);
      if (literals(first).length) {
        for (const key of literals(first)) {
          used.add(key);
          if (!enKeys.has(key)) errors.push(`${where} key missing in en.json: ${key}`);
          if (!bnKeys.has(key)) errors.push(`${where} key missing in bn.json: ${key}`);
        }
      } else if (first.type === "TemplateLiteral") {
        const head = first.quasis[0].value.cooked;
        const p = head.slice(0, head.lastIndexOf(".") + 1);
        if (p && !enPrefixes.has(p)) errors.push(`${where} dynamic key prefix not in en.json: ${p}`);
        if (p && !bnPrefixes.has(p)) errors.push(`${where} dynamic key prefix not in bn.json: ${p}`);
      }
    },
    JSXText(path) {
      const text = path.node.value;
      if (!/\p{L}/u.test(text) || UNTRANSLATED.test(text.trim())) return;
      const el = path.parentPath.node;
      if (el.type === "JSXElement" && SKIP_ELEMENTS.has(el.openingElement.name.name)) return;
      note(path.node, text);
    },
    JSXAttribute(path) {
      const { name, value } = path.node;
      if (!TEXT_ATTRS.has(name.name) || !value || value.type !== "StringLiteral") return;
      if (!/\p{L}/u.test(value.value) || UNTRANSLATED.test(value.value.trim())) return;
      note(value, `${name.name}="${value.value}"`);
    },
  });
}

const total = [...hardcoded.values()].reduce((n, l) => n + l.length, 0);
const staffTotal = [...hardcoded].filter(([f]) => f.startsWith("staff")).reduce((n, [, l]) => n + l.length, 0);
console.log(`check:i18n: ${enKeys.size} keys (en), ${bnKeys.size} keys (bn), ${used.size} literal keys used in src.`);
console.log(`Hard-coded text nodes/attributes remaining: ${total} (student-facing: ${total - staffTotal}, staff console: ${staffTotal}).`);
const top = [...hardcoded].sort((a, b) => b[1].length - a[1].length).slice(0, 12);
for (const [file, list] of top) {
  console.log(`  ${String(list.length).padStart(4)}  ${file}`);
  if (process.argv.includes("--verbose")) list.forEach((l) => console.log(`          ${l}`));
}
if (errors.length) {
  console.error(`\ncheck:i18n FAILED (${errors.length}):\n` + errors.slice(0, 200).join("\n"));
  process.exit(1);
}
console.log("check:i18n: OK");
