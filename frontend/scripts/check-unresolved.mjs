// Fails when a source module references an identifier that is neither
// declared, imported nor a known browser/JS global (catches typos and
// missing imports that Vite would only surface at runtime).
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "@babel/parser";
import traverseModule from "@babel/traverse";

const traverse = traverseModule.default || traverseModule;
const SRC = fileURLToPath(new URL("../src", import.meta.url));

const GLOBALS = new Set([
  ...Object.getOwnPropertyNames(globalThis),
  "window", "document", "navigator", "location", "history", "localStorage", "sessionStorage",
  "fetch", "Headers", "Request", "Response", "FormData", "URL", "URLSearchParams", "Blob", "File",
  "FileReader", "HashChangeEvent", "PopStateEvent", "AbortController", "EventSource", "Event", "CustomEvent", "KeyboardEvent", "MouseEvent",
  "HTMLElement", "Element", "Node", "IntersectionObserver", "ResizeObserver", "MutationObserver",
  "requestAnimationFrame", "cancelAnimationFrame", "getComputedStyle", "matchMedia", "alert", "confirm",
  "Notification", "PushManager", "ServiceWorkerRegistration", "caches", "indexedDB", "crypto",
  "performance", "screen", "scrollTo", "open", "close", "print", "TextDecoder", "TextEncoder",
  "atob", "btoa", "structuredClone", "queueMicrotask", "Intl", "console", "import", "React",
  "DOMParser", "Image", "Audio", "SpeechSynthesisUtterance", "speechSynthesis", "visualViewport",
  "innerWidth", "innerHeight", "devicePixelRatio", "self", "globalThis", "undefined", "arguments",
]);

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(jsx?|mjs)$/.test(name) ? [path] : [];
  });
}

const problems = [];
for (const file of files(SRC)) {
  const ast = parse(readFileSync(file, "utf8"), { sourceType: "module", plugins: ["jsx"] });
  traverse(ast, {
    ReferencedIdentifier(path) {
      const { name } = path.node;
      if (path.isJSXIdentifier() && /^[a-z]/.test(name)) return; // intrinsic elements: <div>
      if (path.parentPath.isJSXMemberExpression() && path.parentKey === "property") return;
      if (path.scope.hasBinding(name, true) || GLOBALS.has(name)) return;
      problems.push(`${relative(SRC, file)}:${path.node.loc.start.line} ${name}`);
    },
  });
}

if (problems.length) {
  console.error("Unresolved identifiers:\n" + [...new Set(problems)].join("\n"));
  process.exit(1);
}
console.log("check-unresolved: OK");
