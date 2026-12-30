import { execSync } from "node:child_process";
import { readdirSync, statSync, readFileSync } from "node:fs";
import { join, extname } from "node:path";

const root = "frontend/src";
const files = [];
function walk(dir) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) walk(p);
    else if (p.endsWith(".js")) files.push(p);
  }
}
walk(root);
let failed = 0;
for (const f of files) {
  try {
    execSync(`node --check "${f}"`, { stdio: "pipe" });
    console.log("OK  ", f);
  } catch (e) {
    failed++;
    console.log("FAIL", f);
    console.log(e.stderr?.toString() ?? e.message);
  }
}
// Also check index.html references exist
const html = readFileSync("frontend/index.html", "utf8");
for (const ref of ["/styles.css", "/src/app.js"]) {
  if (!html.includes(ref)) { console.log("MISSING ref", ref); failed++; }
}
console.log(failed === 0 ? "ALL JS OK" : `${failed} problem(s)`);
process.exit(failed === 0 ? 0 : 1);