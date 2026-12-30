// Run the original offline Olist planner. Execution belongs to the shared Python executor.
import fs from "node:fs";
import { plan } from "./engine.mjs";
import model from "./model.json" with { type: "json" };
import schema from "./schema.json" with { type: "json" };

try {
  const { question, previous } = JSON.parse(fs.readFileSync(0, "utf8"));
  const { sql, context, missing, description, intent } = plan(
    schema, model, question, "graph", previous
  );
  console.log(JSON.stringify({ sql, tables: [...context, ...missing], description, intent }));
} catch (error) {
  console.log(JSON.stringify({ error: error.message }));
}
