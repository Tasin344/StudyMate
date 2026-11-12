// Summarise the axe results written by a11y.spec.js:
//   node e2e/axe-summary.js [test-results]
// Prints violation counts per impact and per rule, per project and theme.
import fs from 'node:fs';
import path from 'node:path';

const root = process.argv[2] || 'test-results';
const files = [];
(function walk(dir) {
    if (!fs.existsSync(dir)) return;
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(p);
        else if (p.includes(`${path.sep}axe${path.sep}`) && p.endsWith('.json')) files.push(p);
    }
})(root);

const totals = {};
const byRule = {};
let scans = 0;
for (const file of files) {
    const [project, theme, route] = path.basename(file, '.json').split('__');
    const key = `${project}/${theme}`;
    totals[key] = totals[key] || { scans: 0, critical: 0, serious: 0, moderate: 0, minor: 0, nodes: 0 };
    totals[key].scans += 1;
    scans += 1;
    for (const v of JSON.parse(fs.readFileSync(file, 'utf8'))) {
        totals[key][v.impact] = (totals[key][v.impact] || 0) + 1;
        totals[key].nodes += v.nodes;
        const r = byRule[v.id] || (byRule[v.id] = { impact: v.impact, routes: new Set(), nodes: 0 });
        r.routes.add(`${route}(${project[0]}${theme[0]})`);
        r.nodes += v.nodes;
    }
}
console.log(`scans: ${scans}`);
console.table(totals);
console.table(Object.fromEntries(Object.entries(byRule).map(([id, r]) => [id, { impact: r.impact, nodes: r.nodes, routes: [...r.routes].join(' ') }])));
