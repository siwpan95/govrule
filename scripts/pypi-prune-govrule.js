// ⚠️ 未采用（2026-11-29 21:39 决策：保持原样，不删历史版本）。
//
// 原因：PyPI 删除有**强制二次确认弹窗**——5 个勾选项 + 手输版本号才能提交。
// 脚本跑完 138 条全报 "deleted"（把 HTTP 200 当成功），但 PyPI 实际一个都没删
// （现场复核：166 版不变 / 0 已删）。要让它真删，得逆向确认弹窗字段或逐个手点；
// 138 个全手动不如保持原样。本脚本**仅作尝试留档**，不要执行。
//
// 归档留证：G:/archive/govrule-pypi-2026-11-29/（42 MB / 332 文件 / keep-delete.json）
// 结论与截图：docs/历史/发版噪音清理-2026-11-29.md
//
// govrule PyPI 历史清理 v2：删 138 个，保留 28 个。
//
// 【必须先做】浏览器登录 PyPI，地址栏停在 https://pypi.org/manage/project/govrule/releases/
// 然后 F12 → Console → 整段粘贴。不在 pypi.org 页面执行会直接报 ENV 错（v1 的相对路径
// 在别的页面会指向错域名，实测 net::ERR_CONNECTION_TIMED_OUT）。
//
// v2 相对 v1 的改动：
//   * 开头自检 location.hostname，错了就停并说清怎么做；
//   * 单请求 20s 超时（AbortController），超时记录后继续，不整批挂掉；
//   * LIMIT 可分批（先 5 个验证，再 138 全量）；
//   * 每个版本实时 console.log 进度，不用等最后 console.table；
//   * 保留 DRY 双阶段：先 DRY=true 看表单字段抓对没有，再 false 真删。
//
// PyPI 没有删除 API（也没有 yank API：warehouse#12708 仍 open，PR #16912 未合并）。
// 删除是登录态表单 POST，要 session + CSRF。这里不猜字段名：从 release 页读真实表单。
// 删除永久不可逆，文件名永不复用。清单与本地归档 keep-delete.json 同源。

(async () => {
  const PKG = "govrule";
  const DRY = true;                    // ← 第一遍 true；确认输出正常再改 false
  const LIMIT = 5;                     // ← 先 5 个试；确认后改 0 = 全部 138
  const TIMEOUT_MS = 20000;
  const KEEP = new Set(["0.1.0", "0.10.1", "0.20.0", "0.30.0", "0.40.0", "0.50.0", "0.60.0", "0.70.0", "0.80.0", "0.100.0", "1.0.0", "1.0.2", "1.10.0", "1.20.0", "1.30.1", "1.31.0", "1.31.1", "1.31.3", "1.31.4", "1.31.5", "1.31.6", "1.31.7", "1.31.8", "1.31.9", "1.31.10", "1.31.11", "1.31.12", "1.31.13"]);
  const DELETE = ["0.1.1", "0.2.0", "0.3.0", "0.4.0", "0.4.1", "0.5.0", "0.5.1", "0.6.0", "0.6.1", "0.7.0", "0.7.1", "0.7.2", "0.8.0", "0.8.1", "0.9.0", "0.9.1", "0.9.2", "0.9.3", "0.10.0", "0.11.0", "0.12.0", "0.12.1", "0.13.0", "0.14.0", "0.15.0", "0.15.1", "0.16.0", "0.16.1", "0.17.0", "0.18.0", "0.19.0", "0.19.1", "0.19.2", "0.21.0", "0.21.1", "0.22.0", "0.22.1", "0.23.0", "0.24.0", "0.25.0", "0.26.0", "0.27.0", "0.28.0", "0.29.0", "0.31.0", "0.32.0", "0.33.0", "0.34.0", "0.35.0", "0.36.0", "0.37.0", "0.38.0", "0.38.1", "0.39.0", "0.41.0", "0.42.0", "0.43.0", "0.44.0", "0.45.0", "0.46.0", "0.47.0", "0.48.0", "0.49.0", "0.51.0", "0.52.0", "0.53.0", "0.54.0", "0.55.0", "0.56.0", "0.57.0", "0.58.0", "0.59.0", "0.61.0", "0.62.0", "0.63.0", "0.64.0", "0.65.0", "0.66.0", "0.67.0", "0.68.0", "0.69.0", "0.69.1", "0.71.0", "0.72.0", "0.73.0", "0.74.0", "0.75.0", "0.75.1", "0.76.0", "0.77.0", "0.78.0", "0.79.0", "0.81.0", "0.82.0", "0.83.0", "0.92.0", "0.93.0", "0.93.1", "0.94.0", "0.95.0", "0.96.0", "0.97.0", "0.98.0", "0.99.0", "0.101.0", "0.102.0", "1.0.1", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.6.0", "1.7.0", "1.8.0", "1.9.0", "1.11.0", "1.12.0", "1.13.0", "1.13.1", "1.14.0", "1.15.0", "1.16.0", "1.17.0", "1.18.0", "1.19.0", "1.21.0", "1.22.0", "1.22.1", "1.23.0", "1.24.0", "1.25.0", "1.26.0", "1.27.0", "1.28.0", "1.29.0", "1.29.1", "1.30.0"];

  // ---- 环境自检：v1 的超时根因就在这里 ----
  if (location.hostname !== "pypi.org") {
    console.error(`[ENV] 当前页面是 ${location.hostname}，不是 pypi.org。`);
    console.error("相对 URL /manage/... 会指向错误域名 → net::ERR_CONNECTION_TIMED_OUT。");
    console.error("请先登录 PyPI，打开 https://pypi.org/manage/project/govrule/releases/ 再粘贴。");
    return;
  }

  const withTimeout = async (url, options = {}) => {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
    try {
      return await fetch(url, { ...options, credentials: "include", signal: ctrl.signal });
    } finally {
      clearTimeout(timer);
    }
  };

  const formsOf = (html) => {
    const doc = new DOMParser().parseFromString(html, "text/html");
    return [...doc.querySelectorAll("form")].map((f) => ({
      action: f.getAttribute("action") || "",
      fields: [...f.querySelectorAll("input")].map((i) => [i.name, i.value]),
    }));
  };

  const targets = LIMIT ? DELETE.slice(0, LIMIT) : DELETE;
  const out = [];
  console.log(`[开始] ${DRY ? "DRY（不提交）" : "真删"} · ${targets.length}/${DELETE.length} 个 · 域名 ${location.host}`);

  // 先探一次，确认登录态与网络
  const probeUrl = `/manage/project/${PKG}/release/${targets[0]}/`;
  try {
    const probe = await withTimeout(probeUrl);
    if (probe.status === 303 || probe.url.includes("/accounts/login/")) {
      console.error("[ENV] 未登录或会话失效：页面跳到登录页。先在浏览器登录 PyPI。");
      return;
    }
    console.log(`[连通] 首个版本页 HTTP ${probe.status} — 正常`);
  } catch (e) {
    console.error(`[ENV] 首个版本页请求失败：${e.name} ${e.message}`);
    console.error(" ERR_CONNECTION_TIMED_OUT 通常是网络/代理问题；换个网络或挂着代理再试。");
    return;
  }

  for (const v of targets) {
    if (KEEP.has(v)) { out.push([v, "SKIP(keep)"]); continue; }
    const url = `/manage/project/${PKG}/release/${v}/`;
    try {
      const res = await withTimeout(url);
      if (res.status === 404) { console.log(`  ${v} already gone`); out.push([v, "already gone"]); continue; }
      const html = await res.text();
      const form = formsOf(html).find((f) => f.action.includes(`/release/${v}/`));
      if (!form) { console.log(`  ${v} NO_FORM`); out.push([v, "NO_FORM"]); continue; }
      const token = (form.fields.find(([n]) => n === "csrf_token") || [])[1];
      const confirm = form.fields.find(([n]) => n.startsWith("confirm"));
      if (!token) { console.log(`  ${v} NO_CSRF`); out.push([v, "NO_CSRF"]); continue; }
      if (DRY) {
        console.log(`  ${v} dry ok · action=${form.action}`);
        out.push([v, "dry ok"]);
        continue;
      }
      const body = new URLSearchParams();
      for (const [n, val] of form.fields) body.append(n, val);
      if (confirm && !body.has(confirm[0])) body.set(confirm[0], v);
      const r = await withTimeout(form.action, {
        method: "POST", body,
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
      });
      const verdict = r.status === 200 || r.redirected ? "deleted" : `HTTP ${r.status}`;
      console.log(`  ${v} ${verdict}`);
      out.push([v, verdict]);
      await new Promise((r2) => setTimeout(r2, 400));
    } catch (e) {
      console.warn(`  ${v} ${e.name}: ${e.message}（跳过，继续下一个）`);
      out.push([v, `${e.name}: ${e.message}`]);
    }
  }

  console.table(out);
  const bad = out.filter(([, s]) => !/^(dry ok|deleted|SKIP|already gone)/.test(s));
  console.log(`[完成] ${out.length} 条；异常 ${bad.length} 条`, bad);
})();
