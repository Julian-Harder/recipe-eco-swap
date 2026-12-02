// Headless Chrome with a fake camera playing a video: open host.html (which plays Streamlit's part around the
// barcode scanner component), wait until the component sends a value or the time is up, print a JSON summary.
// Usage: node driver.mjs <video.y4m> <url of host.html> <wait ms> [click-again]
// Exit code 77 = this Node has no WebSocket (needs Node 22+): the test is skipped.
import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

if (typeof WebSocket === "undefined") process.exit(77);
const [video, url, waitMs, clickAgain] = [process.argv[2], process.argv[3], Number(process.argv[4] || 15000), process.argv[5]];
const chromeBin = process.env.CHROME_BIN || "google-chrome";
const port = 9300 + Math.floor(Math.random() * 600);
const chrome = spawn(chromeBin, ["--headless=new", "--no-sandbox", "--disable-gpu", `--remote-debugging-port=${port}`,
  "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-video-capture=${video}`,
  `--user-data-dir=${mkdtempSync(join(tmpdir(), "chrome-"))}`, "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets;
for (let i = 0; i < 100 && !targets; i++) {
  try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(200); }
}
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r));
let id = 0; const pending = new Map();
ws.addEventListener("message", (e) => { const m = JSON.parse(e.data); if (pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } });
const cdp = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const evaluate = async (expression) => (await cdp("Runtime.evaluate", { expression, returnByValue: true })).result.result.value;
const frame = "document.getElementById('c').contentWindow";

await cdp("Page.navigate", { url });
const t0 = Date.now(); let msgs = []; let clicked = false;
while (Date.now() - t0 < waitMs) {
  await sleep(300);
  msgs = JSON.parse((await evaluate("JSON.stringify(window.__msgs || [])")) || "[]");
  const values = msgs.filter((m) => m.type === "streamlit:setComponentValue").length;
  if (values === 1 && clickAgain && !clicked) { clicked = true; await evaluate(`${frame}.document.getElementById('again').click()`); }
  if (values >= (clickAgain ? 2 : 1)) break;
}
const out = {
  seconds: (Date.now() - t0) / 1000,
  types: [...new Set(msgs.map((m) => m.type))],
  values: msgs.filter((m) => m.type === "streamlit:setComponentValue").map((m) => ({ ...m.value, dataType: m.dataType })),
  status: await evaluate(`${frame}.document.getElementById('status').textContent`),
  checks: JSON.parse(await evaluate(`JSON.stringify([${frame}.__validGtin('3017620422003'), ${frame}.__validGtin('3017620422004'),
    ${frame}.__validGtin('96385074'), ${frame}.__upcEtoA('04252614')])`)),
};
console.log(JSON.stringify(out));
ws.close(); chrome.kill();
process.exit(0);
