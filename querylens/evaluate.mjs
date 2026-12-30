import fs from "node:fs";

import { DatabaseSync } from "node:sqlite";
import { plan, parse, modes } from "./engine.mjs";
import schema from "./schema.json" with { type: "json" };
import model from "./model.json" with { type: "json" };
import cases from "./cases.mjs";

import assert from "node:assert/strict";

const db = new DatabaseSync("data/olist.db", { readOnly: true });
const run = (sql) =>
  db
    .prepare(sql)
    .all()
    .map((r) => Object.values(r));
const scores = Object.entries({
  ...modes,
  repair: "Hybrid + graph + repair",
}).map(([key, label]) => ({ key, label, correct: 0, complete: 0, tables: 0 }));
const report = { total: cases.length, scores, failures: [], details: [] };
for (const { question, sql, required } of cases) {
  const expected = run(sql);
  assert(expected.length);
  const cache = new Map();
  for (const row of scores) {
    try {
      const p = plan(
        schema,
        model,
        question,
        row.key === "repair" ? "graph" : row.key,
      );
      const context = [
        ...new Set([...p.context, ...(row.key === "repair" ? p.missing : [])]),
      ];
      row.tables += context.length;
      const hit = required.every((t) => context.includes(t));
      if (hit) row.complete++;
      const ready = !p.missing.length || row.key === "repair";
      if (ready && !cache.has(p.sql)) cache.set(p.sql, run(p.sql));
      const correct =
        ready && JSON.stringify(cache.get(p.sql)) === JSON.stringify(expected);
      if (correct) row.correct++;
      if (row.key === "repair" && !correct)
        report.failures.push({
          question,
          sql: p.sql,
          expected: expected.slice(0, 1),
          got: cache.get(p.sql)?.slice(0, 1),
        });
      report.details.push({
        question,
        mode: row.key,
        hit,
        correct,
        missing: p.missing,
      });
    } catch (e) {
      report.failures.push({ question, error: e.message });
    }
  }
}
db.close();
for (const q of [
  "DROP TABLE orders",
  "revenue in 2025",
  "net profit",
  "cancelled orders",
  "top categories",
  "Revenue in California",
])
  assert.throws(() => parse(model, q));
const first = parse(model, "Monthly sales in 2017");
assert.deepEqual(parse(model, "What about 2018?", first), {
  ...first,
  year: "2018",
});
console.table(scores);
console.log(report.total, report.failures.slice(0, 6));
if (process.argv.includes("--save"))
  fs.writeFileSync("data/querylens-evaluation.json", JSON.stringify(report));
if (report.failures.length) process.exitCode = 1;
