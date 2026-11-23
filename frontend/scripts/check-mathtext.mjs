// The SPA's LaTeX -> plain text rules (src/lib/mathText.js) must give what the server's
// (apps/ai_engine/mathtext.py) give: both are checked against apps/ai_engine/mathtext_cases.json.
import { readFileSync } from 'node:fs';
import { mathText } from '../src/lib/mathText.js';

const cases = JSON.parse(readFileSync(new URL('../../apps/ai_engine/mathtext_cases.json', import.meta.url), 'utf8'));
const failures = [];
for (const [latex, expected] of cases.converted) {
    const got = mathText(latex);
    if (got !== expected) failures.push(`${JSON.stringify(latex)} -> ${JSON.stringify(got)}, expected ${JSON.stringify(expected)}`);
}
for (const text of cases.unchanged) {
    const got = mathText(text);
    if (got !== text) failures.push(`${JSON.stringify(text)} changed to ${JSON.stringify(got)}`);
}
if (failures.length) {
    console.error(`check:mathtext FAILED (${failures.length}):\n` + failures.join('\n'));
    process.exit(1);
}
console.log(`check:mathtext: OK (${cases.converted.length + cases.unchanged.length} cases)`);
