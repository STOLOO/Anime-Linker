const fs = require("fs");
const p = require("path").resolve(__dirname, "../../lib/api-zod/src/index.ts");
const content = fs.readFileSync(p, "utf8");
const patched = content
  .split("\n")
  .filter((line) => !line.includes("./generated/types"))
  .join("\n");
fs.writeFileSync(p, patched);
console.log("Patched api-zod/src/index.ts");
