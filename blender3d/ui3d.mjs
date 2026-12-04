// Renders the day's screen textures (phone app before/after the tap, wall panel) into <dir>/tex. node ui3d.mjs <dir>
import { createRequire } from "node:module"; import fs from "node:fs"; import path from "node:path";
const require = createRequire(import.meta.url); let pw; try { pw = require("playwright"); } catch { pw = createRequire(process.cwd() + "/")("playwright"); }
const dir = process.argv[2], here = path.dirname(new URL(import.meta.url).pathname), plan = JSON.parse(fs.readFileSync(path.join(dir, "plan.json")));
fs.mkdirSync(path.join(dir, "tex"), { recursive: true }); fs.copyFileSync(path.join(here, "assets/mask.png"), path.join(dir, "tex/mask.png"));
const b = await pw.chromium.launch(); const p = await b.newPage({ viewport: { width: 1200, height: 2400 } });
for (const [id, w, h] of [["app0", 1080, 2340], ["app1", 1080, 2340], ["thermo", 600, 900]]) {
  await p.goto(`file://${here}/assets/ui.html?id=${id}&name=${encodeURIComponent(plan.scene_name || "Arrive home")}`); await p.evaluate(() => document.fonts.ready); await p.waitForTimeout(100);
  await p.screenshot({ path: path.join(dir, "tex", `${id}.png`), clip: { x: 0, y: 0, width: w, height: h }, omitBackground: true }); }
await b.close(); console.log("ui ok");
