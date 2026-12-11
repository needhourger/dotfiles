#!/usr/bin/env node
// claude-chrome-browse：通过 Chrome DevTools Protocol 控制一个专用的 Chrome。
// 只依赖 Node 22+ 自带的 fetch 和 WebSocket，不需要安装任何包。
// 用法见同目录上一级的 SKILL.md，或运行 `browse.mjs help`。
import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";

const HELP = `用法：node browse.mjs <命令> [参数] [选项]

浏览器
  launch [url] [--headless]     启动专用 Chrome；已在运行则复用
  status                        浏览器版本、用户目录、标签页
  stop                          关闭专用 Chrome（登录状态保留在用户目录里）

标签页
  tabs                          列出标签页，* 是当前标签页
  use <标签页>                  切换当前标签页（id、网址或标题的一部分）
  open <url>                    新开标签页并打开网址，设为当前标签页
  nav <url>                     在当前标签页打开网址
  reload                        刷新当前标签页
  close [标签页]                关闭标签页

查看
  shot [输出.png] [--full] [--selector <css>]   截图，打印文件路径
  text [css]                    页面或元素的可见文字
  eval <js 表达式 | @文件>      在页面里执行 JS，打印返回值（支持 await）
  inspect <css> [--all]         元素位置、尺寸和关键计算样式

操作
  click <css | text:文字>       点击元素中心（真实鼠标事件）
  type <css> <文字> [--clear]   聚焦输入框并输入文字
  key <键名>                    按键：Enter Escape Tab Backspace ArrowUp ArrowDown ...
  wait <css | text:文字 | 毫秒>  等元素出现，或等待指定毫秒

选项
  --port <n>          调试端口，默认 9333（或环境变量 CLAUDE_CHROME_PORT）
  --tab <标签页>      本次命令使用的标签页
  --viewport <WxH>    视口，默认 1920x1080；none 表示用窗口的真实大小
  --dpr <n>           设备像素比，默认 1
  --timeout <ms>      页面加载与等待的超时，默认 30000
  --settle <ms>       页面加载后再等多久，默认 1500
`;

// ---------- 参数 ----------
const BOOL_FLAGS = new Set(["full", "headless", "all", "clear", "help"]);
const args = [];
const flags = {};
for (let i = 2; i < process.argv.length; i++) {
  const a = process.argv[i];
  if (a.startsWith("--")) {
    const key = a.slice(2);
    if (BOOL_FLAGS.has(key)) flags[key] = true;
    else flags[key] = process.argv[++i];
  } else args.push(a);
}
const cmd = flags.help ? "help" : (args.shift() ?? "help");

const DATA_DIR = join(homedir(), ".cache", "claude-chrome-browse");
const PROFILE = resolve(process.env.CLAUDE_CHROME_PROFILE || join(DATA_DIR, "profile"));
const STATE_FILE = join(DATA_DIR, "state.json");
const SHOT_DIR = join(tmpdir(), "claude-chrome-browse");
const PORT = Number(flags.port || process.env.CLAUDE_CHROME_PORT || 9333);
const TIMEOUT = Number(flags.timeout || 30000);
const SETTLE = Number(flags.settle ?? 1500);
const VIEWPORT = flags.viewport ?? "1920x1080";
const DPR = Number(flags.dpr || 1);

const fail = (msg) => {
  console.error(`错误：${msg}`);
  process.exit(1);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
if (typeof WebSocket !== "function") fail(`需要 Node 22 及以上（当前 ${process.version}）。`);

// ---------- 状态 ----------
const readState = () => {
  try {
    return JSON.parse(readFileSync(STATE_FILE, "utf8"));
  } catch {
    return {};
  }
};
const writeState = (patch) => {
  mkdirSync(DATA_DIR, { recursive: true });
  writeFileSync(STATE_FILE, JSON.stringify({ ...readState(), ...patch }, null, 2));
};

// ---------- 浏览器进程 ----------
const http = async (path, method = "GET") => {
  const res = await fetch(`http://127.0.0.1:${PORT}${path}`, { method, signal: AbortSignal.timeout(3000) });
  if (!res.ok) throw new Error(`${method} ${path} -> HTTP ${res.status}`);
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
};
const alive = async () => {
  try {
    return await http("/json/version");
  } catch {
    return null;
  }
};

/** 用本 skill 用户目录跑着的 Chrome 主进程（不含渲染、GPU 等子进程）。 */
const ownChrome = () => {
  let out = "";
  try {
    out = execFileSync("ps", ["-axo", "pid=,command="], { encoding: "utf8" });
  } catch {
    return [];
  }
  return out
    .split("\n")
    .map((l) => l.trim().match(/^(\d+)\s+(.*)$/))
    .filter(Boolean)
    .map(([, pid, command]) => ({ pid: Number(pid), command }))
    .filter((p) => p.command.includes(`--user-data-dir=${PROFILE}`) && !p.command.includes("--type="));
};

const findChrome = () => {
  if (process.env.CHROME_BIN) return process.env.CHROME_BIN;
  for (const name of ["google-chrome-stable", "google-chrome", "chromium", "chromium-browser"]) {
    try {
      return execFileSync("which", [name], { encoding: "utf8" }).trim();
    } catch {}
  }
  const mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
  if (existsSync(mac)) return mac;
  fail("找不到 Chrome。用环境变量 CHROME_BIN 指定可执行文件路径。");
};

/** 端口上的浏览器是不是用本 skill 的用户目录、以这个端口启动的。 */
const isOwn = () => ownChrome().some((p) => p.command.includes(`--remote-debugging-port=${PORT}`));

const requireAlive = async () => {
  const v = await alive();
  if (!v) fail(`端口 ${PORT} 上没有浏览器。先运行 launch，或用 --port 指定端口。`);
  if (!isOwn()) fail(`端口 ${PORT} 上的浏览器不是用本 skill 的用户目录启动的，不去操作它。用 --port 换一个端口后再 launch。`);
  return v;
};

// ---------- 标签页 ----------
const listPages = async () => (await http("/json/list")).filter((t) => t.type === "page");
const isInternal = (t) => /^(chrome|devtools|chrome-extension):/.test(t.url);
const matchTab = (pages, sel) =>
  pages.find((t) => t.id === sel) || pages.find((t) => t.url.includes(sel)) || pages.find((t) => t.title.includes(sel));

const pickTab = async (sel = flags.tab) => {
  const pages = await listPages();
  if (sel) {
    const t = matchTab(pages, sel);
    if (!t) fail(`没有匹配「${sel}」的标签页。用 tabs 查看。`);
    return t;
  }
  const { tab } = readState();
  const t = pages.find((p) => p.id === tab) || pages.find((p) => !isInternal(p)) || pages[0];
  return t || newTab();
};
const newTab = async () => {
  const t = await http("/json/new?about:blank", "PUT");
  writeState({ tab: t.id });
  return t;
};

// ---------- CDP 会话 ----------
const connect = async (wsUrl) => {
  const ws = new WebSocket(wsUrl);
  await new Promise((res, rej) => {
    ws.addEventListener("open", res, { once: true });
    ws.addEventListener("error", () => rej(new Error("无法连接调试端口")), { once: true });
  });
  let id = 0;
  const pending = new Map();
  const listeners = new Map();
  ws.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) {
      const { res, rej } = pending.get(m.id);
      pending.delete(m.id);
      m.error ? rej(new Error(`${m.error.message}${m.error.data ? `：${m.error.data}` : ""}`)) : res(m.result);
    } else if (m.method) for (const fn of listeners.get(m.method) ?? []) fn(m.params);
  });
  const send = (method, params = {}) =>
    new Promise((res, rej) => {
      const i = ++id;
      pending.set(i, { res, rej });
      ws.send(JSON.stringify({ id: i, method, params }));
    });
  const once = (method, timeout) =>
    new Promise((res) => {
      const t = setTimeout(() => res(null), timeout);
      const fn = (p) => {
        clearTimeout(t);
        listeners.set(method, (listeners.get(method) ?? []).filter((f) => f !== fn));
        res(p);
      };
      listeners.set(method, [...(listeners.get(method) ?? []), fn]);
    });
  return { send, once, close: () => ws.close() };
};

/** 连上一个标签页：应用视口，返回会话和 evaluate。 */
const attach = async (tab) => {
  const s = await connect(tab.webSocketDebuggerUrl);
  if (VIEWPORT !== "none") {
    const [width, height] = VIEWPORT.split("x").map(Number);
    if (!width || !height) fail(`视口格式应为 宽x高，例如 1440x900，收到「${VIEWPORT}」。`);
    await s.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: DPR, mobile: false });
  }
  const evaluate = async (expression) => {
    const r = await s.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true, userGesture: true, replMode: true });
    if (r.exceptionDetails) {
      const d = r.exceptionDetails;
      throw new Error(d.exception?.description || d.text || "页面脚本出错");
    }
    return r.result.value;
  };
  return { ...s, evaluate };
};

const waitLoaded = async (page) => {
  const deadline = Date.now() + TIMEOUT;
  while (Date.now() < deadline) {
    try {
      if ((await page.evaluate("document.readyState")) === "complete") break;
    } catch {}
    await sleep(200);
  }
  await sleep(SETTLE);
};

const navigate = async (page, url) => {
  await page.send("Page.enable");
  const loaded = page.once("Page.loadEventFired", TIMEOUT);
  const r = await page.send("Page.navigate", { url });
  if (r.errorText) fail(`打开失败：${r.errorText}`);
  await loaded;
  await waitLoaded(page);
};

const pageInfo = async (page) => page.evaluate("({ url: location.href, title: document.title })");

// ---------- 元素 ----------
/** 页面里按 css 或 text:文字 找元素的函数源码；返回最贴近文字的那个元素。 */
const FINDER = `(sel) => {
  if (!sel.startsWith("text:")) return document.querySelector(sel);
  const want = sel.slice(5).trim();
  const hits = [...document.querySelectorAll("body *")].filter((e) => {
    const t = (e.innerText ?? e.textContent ?? "").trim();
    return t === want || e.getAttribute("aria-label") === want || e.getAttribute("placeholder") === want;
  }).filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
  return hits.find((e) => !hits.some((o) => o !== e && e.contains(o))) ?? null;
}`;
const locate = async (page, sel) =>
  page.evaluate(`(() => {
    const el = (${FINDER})(${JSON.stringify(sel)});
    if (!el) return null;
    el.scrollIntoView({ block: "center", inline: "center" });
    const r = el.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2, left: r.x + scrollX, top: r.y + scrollY, width: r.width, height: r.height,
      tag: el.tagName.toLowerCase(), text: (el.innerText ?? "").trim().slice(0, 40) };
  })()`);

const KEYS = {
  Enter: [13, "\r"],
  Escape: [27],
  Tab: [9],
  Backspace: [8],
  Delete: [46],
  ArrowUp: [38],
  ArrowDown: [40],
  ArrowLeft: [37],
  ArrowRight: [39],
  Home: [36],
  End: [35],
  PageUp: [33],
  PageDown: [34],
  Space: [32, " "],
};

// ---------- 命令 ----------
const commands = {
  help: async () => console.log(HELP),

  launch: async () => {
    const url = args[0];
    const v = await alive();
    const mine = ownChrome();
    if (v) {
      if (!isOwn())
        fail(`端口 ${PORT} 已被另一个浏览器占用，它用的不是本 skill 的用户目录。用 --port 换一个端口。`);
      console.log(`复用已在运行的专用 Chrome（端口 ${PORT}）。`);
    } else {
      if (mine.length)
        fail(`本 skill 的用户目录已有 Chrome 在运行（pid ${mine.map((p) => p.pid).join(", ")}），但没有开端口 ${PORT}。请先关掉那个窗口再 launch。`);
      mkdirSync(PROFILE, { recursive: true });
      const [w, h] = VIEWPORT === "none" ? [1920, 1080] : VIEWPORT.split("x").map(Number);
      const chromeArgs = [
        `--remote-debugging-port=${PORT}`,
        `--user-data-dir=${PROFILE}`,
        "--no-first-run",
        "--no-default-browser-check",
        `--window-size=${w},${h}`,
      ];
      if (flags.headless) chromeArgs.push("--headless=new");
      chromeArgs.push("about:blank");
      const child = spawn(findChrome(), chromeArgs, { detached: true, stdio: "ignore" });
      child.unref();
      const deadline = Date.now() + 20000;
      while (!(await alive())) {
        if (Date.now() > deadline) fail("Chrome 启动超时。没有图形界面时可以加 --headless。");
        await sleep(300);
      }
      console.log(`已启动专用 Chrome${flags.headless ? "（无界面）" : ""}：端口 ${PORT}，用户目录 ${PROFILE}`);
      // 新启动的浏览器自带一个空白标签页，直接用它打开网址
      const blank = (await listPages())[0];
      if (blank) writeState({ tab: blank.id });
      if (url) return commands.nav();
    }
    if (url) await commands.open();
  },

  status: async () => {
    const v = await alive();
    if (!v) {
      console.log(`端口 ${PORT} 上没有浏览器。用户目录：${PROFILE}`);
      return;
    }
    if (!isOwn()) {
      console.log(`端口 ${PORT} 上是另一个浏览器（${v.Browser}），不是本 skill 启动的，不去操作它。`);
      return;
    }
    console.log(`${v.Browser}，端口 ${PORT}，用户目录 ${PROFILE}`);
    await commands.tabs();
  },

  tabs: async () => {
    await requireAlive();
    const pages = await listPages();
    const { tab } = readState();
    const current = pages.find((p) => p.id === tab) || pages.find((p) => !isInternal(p)) || pages[0];
    for (const p of pages) console.log(`${p === current ? "*" : " "} ${p.id}  ${p.title || "(无标题)"}  ${p.url}`);
    if (!pages.length) console.log("（没有标签页）");
  },

  use: async () => {
    await requireAlive();
    if (!args[0]) fail("用法：use <标签页>");
    const t = await pickTab(args[0]);
    writeState({ tab: t.id });
    console.log(`当前标签页：${t.title}  ${t.url}`);
  },

  open: async () => {
    await requireAlive();
    if (!args[0]) fail("用法：open <url>");
    const page = await attach(await newTab());
    await navigate(page, args[0]);
    console.log(JSON.stringify(await pageInfo(page)));
    page.close();
  },

  nav: async () => {
    await requireAlive();
    if (!args[0]) fail("用法：nav <url>");
    const tab = await pickTab();
    writeState({ tab: tab.id });
    const page = await attach(tab);
    await navigate(page, args[0]);
    console.log(JSON.stringify(await pageInfo(page)));
    page.close();
  },

  reload: async () => {
    await requireAlive();
    const page = await attach(await pickTab());
    await page.send("Page.enable");
    const loaded = page.once("Page.loadEventFired", TIMEOUT);
    await page.send("Page.reload");
    await loaded;
    await waitLoaded(page);
    console.log(JSON.stringify(await pageInfo(page)));
    page.close();
  },

  close: async () => {
    await requireAlive();
    const t = await pickTab(args[0]);
    await http(`/json/close/${t.id}`);
    console.log(`已关闭：${t.title}  ${t.url}`);
  },

  stop: async () => {
    const v = await alive();
    if (!v) return console.log("专用 Chrome 没有在运行。");
    if (!isOwn()) fail(`端口 ${PORT} 上的浏览器不是本 skill 启动的，不去关闭它。`);
    const b = await connect(v.webSocketDebuggerUrl);
    await b.send("Browser.close").catch(() => {});
    b.close();
    console.log("已关闭专用 Chrome。登录状态保留在用户目录里。");
  },

  shot: async () => {
    await requireAlive();
    const page = await attach(await pickTab());
    await sleep(300);
    const params = { format: "png" };
    if (flags.selector) {
      const box = await locate(page, flags.selector);
      if (!box) fail(`找不到元素：${flags.selector}`);
      await sleep(200);
      Object.assign(params, { captureBeyondViewport: true, clip: { x: box.left, y: box.top, width: box.width, height: box.height, scale: 1 } });
    } else if (flags.full) {
      const m = await page.send("Page.getLayoutMetrics");
      const { width, height } = m.cssContentSize ?? m.contentSize;
      Object.assign(params, { captureBeyondViewport: true, clip: { x: 0, y: 0, width, height, scale: 1 } });
    }
    const r = await page.send("Page.captureScreenshot", params);
    const out = resolve(args[0] || join(SHOT_DIR, `shot-${new Date().toISOString().replace(/[:.]/g, "-")}.png`));
    mkdirSync(dirname(out), { recursive: true });
    writeFileSync(out, Buffer.from(r.data, "base64"));
    console.log(out);
    page.close();
  },

  text: async () => {
    await requireAlive();
    const page = await attach(await pickTab());
    const sel = args[0];
    const v = await page.evaluate(`(() => { const el = ${sel ? `(${FINDER})(${JSON.stringify(sel)})` : "document.body"}; return el ? el.innerText : null; })()`);
    if (v === null) fail(`找不到元素：${sel}`);
    console.log(v);
    page.close();
  },

  eval: async () => {
    await requireAlive();
    if (!args[0]) fail("用法：eval <js 表达式 | @文件>");
    const src = args[0].startsWith("@") ? readFileSync(args[0].slice(1), "utf8") : args[0];
    const page = await attach(await pickTab());
    try {
      const v = await page.evaluate(src);
      console.log(typeof v === "string" ? v : JSON.stringify(v, null, 2));
    } catch (e) {
      fail(e.message);
    }
    page.close();
  },

  inspect: async () => {
    await requireAlive();
    if (!args[0]) fail("用法：inspect <css> [--all]");
    const page = await attach(await pickTab());
    const v = await page.evaluate(`(() => {
      const els = [...document.querySelectorAll(${JSON.stringify(args[0])})].slice(0, ${flags.all ? 50 : 1});
      return els.map((el) => {
        const s = getComputedStyle(el), r = el.getBoundingClientRect();
        const border = s.borderTopWidth !== "0px" ? s.borderTopWidth + " " + s.borderTopStyle + " " + s.borderTopColor : "none";
        return { tag: el.tagName.toLowerCase(), text: (el.innerText ?? "").trim().slice(0, 40),
          box: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) },
          color: s.color, background: s.backgroundColor !== "rgba(0, 0, 0, 0)" ? s.backgroundColor : s.backgroundImage,
          font: s.fontWeight + " " + s.fontSize + "/" + s.lineHeight + " " + s.fontFamily.split(",")[0],
          border, radius: s.borderRadius, padding: s.padding, margin: s.margin, opacity: s.opacity, display: s.display };
      });
    })()`);
    if (!v.length) fail(`找不到元素：${args[0]}`);
    console.log(JSON.stringify(flags.all ? v : v[0], null, 2));
    page.close();
  },

  click: async () => {
    await requireAlive();
    if (!args[0]) fail("用法：click <css | text:文字>");
    const page = await attach(await pickTab());
    const box = await locate(page, args[0]);
    if (!box) fail(`找不到元素：${args[0]}`);
    await sleep(150);
    const at = { x: box.x, y: box.y, button: "left", clickCount: 1 };
    await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: at.x, y: at.y });
    await page.send("Input.dispatchMouseEvent", { type: "mousePressed", ...at });
    await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", ...at });
    console.log(`已点击 <${box.tag}> ${box.text}`);
    await sleep(SETTLE);
    page.close();
  },

  type: async () => {
    await requireAlive();
    if (args.length < 2) fail("用法：type <css> <文字> [--clear]");
    const page = await attach(await pickTab());
    const ok = await page.evaluate(`(() => {
      const el = (${FINDER})(${JSON.stringify(args[0])});
      if (!el) return false;
      el.scrollIntoView({ block: "center" });
      el.focus();
      if (${Boolean(flags.clear)}) { if (typeof el.select === "function") el.select(); else document.execCommand("selectAll"); }
      return true;
    })()`);
    if (!ok) fail(`找不到元素：${args[0]}`);
    await page.send("Input.insertText", { text: args[1] });
    console.log("已输入。");
    page.close();
  },

  key: async () => {
    await requireAlive();
    const name = args[0];
    if (!KEYS[name]) fail(`不认识的键：${name}。可用：${Object.keys(KEYS).join(" ")}`);
    const [code, text] = KEYS[name];
    const page = await attach(await pickTab());
    const base = { key: name === "Space" ? " " : name, code: name, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code };
    await page.send("Input.dispatchKeyEvent", { type: "keyDown", ...base, ...(text ? { text } : {}) });
    await page.send("Input.dispatchKeyEvent", { type: "keyUp", ...base });
    console.log(`已按 ${name}`);
    await sleep(Math.min(SETTLE, 500));
    page.close();
  },

  wait: async () => {
    await requireAlive();
    const target = args[0];
    if (!target) fail("用法：wait <css | text:文字 | 毫秒>");
    if (/^\d+$/.test(target)) {
      await sleep(Number(target));
      return console.log(`已等待 ${target} 毫秒`);
    }
    const page = await attach(await pickTab());
    const deadline = Date.now() + TIMEOUT;
    while (Date.now() < deadline) {
      const found = await page
        .evaluate(`(() => { const el = (${FINDER})(${JSON.stringify(target)}); if (!el) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; })()`)
        .catch(() => false);
      if (found) {
        console.log(`已出现：${target}`);
        return page.close();
      }
      await sleep(250);
    }
    page.close();
    fail(`等待超时（${TIMEOUT} 毫秒）：${target}`);
  },
};

const run = commands[cmd];
if (!run) fail(`未知命令「${cmd}」。运行 help 查看用法。`);
try {
  await run();
} catch (e) {
  fail(e.message);
}
process.exit(0);
