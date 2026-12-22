"use strict";
// Tab Muse: tài khoản + tự đăng nhập, làm từ link, tạo hàng loạt, kho file.
// Mọi lệnh đi qua /api/muse/... của tool nên ở đây không cần API key.

const mu = (method, path, body) => api(method, "/api/muse/" + path, body).then(r => r.data);
const MU_TABS = [["acc", "Tài khoản"], ["link", "Làm từ link"], ["batch", "Tạo hàng loạt"], ["files", "Kho file"]];
const muGet = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } };
const muPut = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } };
let muTab = muGet("museTab", "acc"), muTimer = null, muRun = null, muTicking = false;
if (!MU_TABS.some(t => t[0] === muTab)) muTab = "acc";

const muDate = ts => ts ? new Date(ts * 1000).toLocaleString("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" }) : "";
const muNum = n => (Number(n) || 0).toLocaleString("vi-VN");
const muPill = (cls, text) => `<span class="mu-pill ${cls}">${esc(text)}</span>`;
const muBar = p => `<div class="bar"><div style="width:${Math.max(0, Math.min(100, Number(p) || 0))}%"></div></div>`;
// Muse trả link theo cổng riêng của nó; xem và tải qua tool cho cùng nguồn (nút Tải mới lưu được file).
const muMedia = url => { const m = /\/v1\/media\/([^/?#]+)/.exec(String(url || "")); return m ? "/api/muse/media/" + m[1] : ""; };
const muDl = (url, name, text) => `<a class="mu-dl" href="${esc(url)}" download="${esc(name || "")}">${esc(text)}</a>`;
function muHtml(box, html) { if (box && box.muLast !== html) { box.innerHTML = html; box.muLast = html; } }
const muSecs = (id, on) => `<select id="${id}">${[5, 6, 8, 10, 15, 20].map(s => `<option value="${s}" ${s === on ? "selected" : ""}>${s} giây${s > 10 ? " (ghép 2 đoạn)" : ""}</option>`).join("")}</select>`;

// ---------- Khung ----------
function openMuse() {
  const box = $("view-muse");
  if (!$("mu-tabs")) {
    box.innerHTML = `<div class="vh"><h2>Muse</h2><div class="seg" id="mu-tabs">${MU_TABS.map(t =>
      `<button data-t="${t[0]}" onclick="muShow('${t[0]}')">${t[1]}</button>`).join("")}</div><span class="grow"></span><span id="mu-status" class="muted"></span></div>
      <div id="mu-note" class="card" hidden></div>${MU_TABS.map(t => `<div id="mu-${t[0]}" hidden></div>`).join("")}`;
    $("mu-acc").innerHTML = maFrame(); $("mu-link").innerHTML = mlFrame(); $("mu-batch").innerHTML = mbFrame(); $("mu-files").innerHTML = mfFrame();
    mlLoadForm(); mbLoadForm();
  }
  muShow(muTab);
}
function muShow(tab) {
  muTab = tab; muPut("museTab", tab);
  MU_TABS.forEach(t => { $("mu-" + t[0]).hidden = t[0] !== tab; });
  document.querySelectorAll("#mu-tabs button").forEach(b => b.classList.toggle("active", b.dataset.t === tab));
  if (tab === "batch") mbDraw();
  muTick();
}
// Hỏi trạng thái mỗi 4 giây khi đang mở tab; Muse chưa chạy thì tự bật.
async function muTick() {
  clearTimeout(muTimer);
  if (currentView !== "muse") return;
  if (muTicking) { muTimer = setTimeout(muTick, 300); return; }
  muTicking = true;
  try {
    let d = await api("GET", "/api/muse2api"), err = "";
    if (d.muse2api.found && !d.muse2api.running && !d.muse2api.starting) {
      d = await api("POST", "/api/muse2api/start", {});
      err = d.start_error || "";
    }
    muRun = d.muse2api;
    muStatus(err);
    if (muRun.running && muRun.key_ok) await ({ acc: maLoad, link: mlLoad, batch: () => {}, files: mfLoad })[muTab]();
    else if (muTab === "acc") await maLogin();
  } catch (e) { if ($("mu-status")) $("mu-status").textContent = e.message; }
  muTicking = false;
  clearTimeout(muTimer);
  muTimer = setTimeout(muTick, !muRun || !muRun.running ? 2500 : maLog && maLog.running ? 1500 : 4000);
}
function muStatus(err) {
  const m = muRun, note = $("mu-note");
  let say = "";
  if (!m.found) say = "Không thấy thư mục muse2api trong thư mục tool.";
  else if (err) say = "Chưa bật được Muse: " + err;
  else if (m.running && !m.key_ok) say = "Cổng của Muse đang do chương trình khác giữ. Đóng tool cũ đang chạy, rồi tắt và mở lại tool này.";
  else if (m.running && m.other_copy) say = "Đang nối nhầm sang Muse của một tool khác. Đóng tool đó, rồi tắt và mở lại tool này.";
  note.hidden = !say; note.textContent = say;
  $("mu-status").textContent = say ? "" : m.running ? (m.accounts ? `Đang chạy, ${m.accounts} tài khoản đang bật` : "Đang chạy, chưa có tài khoản nào") : "Đang bật Muse...";
}

// ---------- Tài khoản ----------
let maList = [], maBusy = {}, maLog = null;
const maFrame = () => `<div class="kpis" id="ma-kpi"></div>
  <div class="card"><h3>Tự đăng nhập từ file</h3>
    <p class="muted">Mỗi dòng 1 tài khoản: <code>email|link_hòm_thư</code>. Tool tự mở Chrome, lấy mã trong hòm thư, đăng nhập rồi lưu lại. Tài khoản đã có thì bỏ qua, gặp captcha thì báo lại để bạn tự đăng nhập.</p>
    <textarea id="ma-text" class="mono" rows="3" spellcheck="false" placeholder="ten@email.com|https://..." oninput="maCount()"></textarea>
    <div class="row" style="margin-top:8px"><button onclick="$('ma-file').click()">Chọn file .txt</button><input type="file" id="ma-file" accept=".txt,.csv,text/plain" hidden onchange="maPick(this)">
      <label><input type="checkbox" id="ma-hide" checked> Chạy ẩn</label>
      <label title="Mất thêm vài phút mỗi tài khoản"><input type="checkbox" id="ma-chat" checked> Hỏi thử 1 câu sau khi đăng nhập</label>
      <select id="ma-proxy" aria-label="Proxy khi đăng nhập"><option value="1">Dùng lại proxy của tài khoản đang có</option><option value="">Không dùng proxy</option></select>
      <span class="grow"></span><span id="ma-count" class="muted"></span>
      <button class="primary" id="ma-go" onclick="maStart(this)">Đăng nhập</button><button id="ma-retry" onclick="maRetry(this)">Đăng nhập lại tài khoản lỗi</button></div>
    <div id="ma-login"></div></div>
  <div class="card"><div class="row"><h3 style="margin:0">Tài khoản</h3><span class="grow"></span><button class="small" onclick="maTestAll()">Kiểm tra tất cả</button><button class="small" onclick="maAdd()">Thêm bằng cookie</button></div>
    <div class="tb-wrap" id="ma-list" style="margin-top:8px"><div class="empty2">Đang tải...</div></div></div>`;
async function maPick(input) {
  const f = input.files[0];
  if (f) $("ma-text").value = await f.text();
  input.value = ""; maCount();
}
function maCount() {
  const n = $("ma-text").value.split("\n").filter(l => /^\s*[^|\s]+@[^|\s]+\s*\|\s*https?:\/\//.test(l)).length;
  $("ma-count").textContent = $("ma-text").value.trim() ? `${n} dòng đúng dạng` : "";
}
async function maStart(btn) {
  const r = await act(() => mu("POST", "login/start", { content: $("ma-text").value, hidden: $("ma-hide").checked, chat_test: $("ma-chat").checked, proxy: !!$("ma-proxy").value }),
    d => `Bắt đầu đăng nhập ${d.rows} tài khoản.` + (d.bad ? ` Bỏ ${d.bad} dòng sai dạng.` : ""), btn);
  if (r) { $("ma-text").value = ""; maCount(); }
  await maLogin();
}
async function maRetry(btn) { await act(() => mu("POST", "login/retry", { hidden: $("ma-hide").checked }), d => `Đang đăng nhập lại ${d.rows} tài khoản.`, btn); await maLogin(); }
async function maStop(btn) { if (confirm("Dừng đăng nhập? Tài khoản đã vào được vẫn giữ.")) { await act(() => mu("POST", "login/stop", {}), "Đang dừng.", btn); await maLogin(); } }
async function maLogin() {
  const l = await mu("GET", "login"), box = $("ma-login");
  if (!box) return;
  maLog = l;
  $("ma-go").disabled = l.running;
  const lost = maList.filter(a => a.ok === false && a.can_relogin).length;
  $("ma-retry").disabled = l.running || !lost;
  $("ma-retry").textContent = "Đăng nhập lại tài khoản lỗi" + (lost ? ` (${lost})` : "");
  const old = box.querySelector("pre"), stick = !old || old.scrollTop + old.clientHeight >= old.scrollHeight - 8, top = old ? old.scrollTop : 0;
  muHtml(box, !l.running && !l.log && !l.error && !l.message ? "" : `<div class="row" style="margin-top:10px"><b>${esc(l.message || "Chưa xong")}</b>${l.total ? `<span class="muted">${Math.min(l.done, l.total)}/${l.total}</span>` : ""}
    <span class="grow"></span>${l.running ? `<button class="small danger" onclick="maStop(this)">Dừng</button>` : ""}</div>${l.running && l.total ? muBar(l.done / l.total * 100) : ""}
    ${l.error ? `<div class="err">${esc(l.error)}</div>` : ""}${l.log ? `<pre class="mu-log">${esc(l.log)}</pre>` : ""}`);
  const pre = box.querySelector("pre");
  if (pre) pre.scrollTop = stick ? pre.scrollHeight : top;
}
function maState(a) {
  if (maBusy[a.id]) return ["work", maBusy[a.id]];
  if (!a.enabled) return ["", "Đang tắt"];
  if (a.rest_until) return ["wait", "Nghỉ tới " + muDate(a.rest_until)];
  return a.ok === false ? ["bad", "Lỗi"] : a.ok ? ["ok", "Dùng được"] : ["", "Chưa kiểm tra"];
}
function maLeft(a) {
  if (!a.expires_at) return "không rõ";
  const s = a.expires_at - Date.now() / 1000;
  if (s <= 0) return "đã hết hạn";
  return (a.expires_estimated ? "khoảng " : "") + (s > 86400 ? `${Math.floor(s / 86400)} ngày ${Math.floor(s % 86400 / 3600)} giờ` : `${Math.max(1, Math.round(s / 3600))} giờ`);
}
async function maLoad() {
  const d = await mu("GET", "accounts");
  maList = d.accounts || [];
  maDraw();
  await maLogin();
}
function maDraw() {
  if (!$("ma-list")) return;
  const n = f => maList.filter(f).length;
  muHtml($("ma-kpi"), [[maList.length, "Tài khoản"], [n(a => a.enabled && a.ok && !a.rest_until), "Dùng được"], [n(a => a.enabled && a.ok == null && !a.rest_until), "Chưa kiểm tra"], [n(a => a.enabled && a.rest_until), "Đang nghỉ"], [n(a => a.enabled && a.ok === false), "Lỗi"]]
    .filter(k => k[0] || k[1] !== "Chưa kiểm tra").map(k => `<div class="kpi"><b>${k[0]}</b><span>${k[1]}</span></div>`).join(""));
  muHtml($("ma-list"), !maList.length ? '<div class="empty2">Chưa có tài khoản Muse nào. Chọn file ở trên để tool tự đăng nhập, hoặc thêm bằng cookie.</div>' :
    `<table class="tb"><thead><tr><th>Tài khoản</th><th>Trạng thái</th><th>Phiên còn</th><th>Hạn mức tuần</th><th>Proxy</th><th></th></tr></thead><tbody>${maList.map(a => {
      const st = maState(a), q = a.quota || {}, busy = maBusy[a.id] ? "disabled" : "";
      return `<tr class="${a.enabled ? "" : "mu-off"}"><td style="min-width:180px; max-width:300px"><b>${esc(a.label)}</b><div class="muted clip" title="${esc(a.rest_note || a.note || "")}">${esc(a.rest_note || a.note || "")}</div></td>
        <td>${muPill(...st)}${a.last_used ? `<div class="muted">dùng ${muDate(a.last_used)}</div>` : ""}</td><td>${maLeft(a)}</td>
        <td>${q.weekly_used_pct == null ? '<span class="muted">chưa đọc</span>' : `đã dùng ${esc(q.weekly_used_pct)}%${muBar(q.weekly_used_pct)}`}</td><td>${a.proxy ? esc(String(a.proxy.server).replace(/^https?:\/\//, "")) : '<span class="muted">không</span>'}</td>
        <td><div class="row"><button class="small" ${busy} onclick="maTest('${esc(a.id)}')">Kiểm tra</button>${a.rest_until ? `<button class="small" onclick="maWake('${esc(a.id)}')">Cho dùng lại</button>` : ""}
          <button class="small" onclick="maOpen('${esc(a.id)}')">Mở Chrome</button><button class="small" onclick="maEdit('${esc(a.id)}')">Sửa</button>
          <button class="small" onclick="maOn('${esc(a.id)}', ${!a.enabled})">${a.enabled ? "Tắt" : "Bật"}</button><button class="small danger" ${busy} onclick="maDel('${esc(a.id)}')">Xoá</button></div></td></tr>`;
    }).join("")}</tbody></table>`);
}
const maGet = id => maList.find(a => a.id === id) || {};
async function maTest(id, quiet) {
  maBusy[id] = "Đang kiểm tra"; maDraw();
  const r = await act(() => mu("POST", `accounts/${id}/test`, {}));
  delete maBusy[id];
  if (r && !quiet) toast(`${maGet(id).label}: ${r.message}`, r.ok === false);
  await act(maLoad);
}
async function maTestAll() {      // Muse kiểm tra từng tài khoản một, gửi lần lượt để thấy tiến độ
  const ids = maList.filter(a => a.enabled && !maBusy[a.id]).map(a => a.id);
  if (!ids.length) return;
  ids.forEach(id => { maBusy[id] = "Chờ kiểm tra"; });
  for (const id of ids) await maTest(id, true);
  toast(`Đã kiểm tra ${ids.length} tài khoản, ${maList.filter(a => a.enabled && a.ok).length} dùng được.`);
}
async function maOpen(id) { await act(() => mu("POST", `accounts/${id}/open`, {}), "Đang mở Chrome bằng tài khoản này."); }
async function maOn(id, on) { await act(() => mu("PUT", "accounts/" + id, { enabled: on }), on ? "Đã bật." : "Đã tắt."); await act(maLoad); }
async function maWake(id) { await act(() => api("POST", "/api/videos/accounts/wake", { id }), "Đã cho dùng lại."); await act(maLoad); }
async function maDel(id) {
  if (!confirm(`Xoá tài khoản ${maGet(id).label} khỏi tool? Tài khoản trên muse.ai không bị ảnh hưởng.`)) return;
  await act(() => mu("DELETE", "accounts/" + id), "Đã xoá."); await act(maLoad);
}
// Cookie dán vào: a=1; b=2, JSON {tên: giá trị}, hoặc JSON xuất từ tiện ích [{name, value}]
function maCookies(text) {
  const t = text.trim();
  if (t[0] !== "[" && t[0] !== "{") return { cookie_header: t };
  let d;
  try { d = JSON.parse(t); } catch (e) { throw new Error("JSON cookie bị lỗi, hãy chép lại đủ"); }
  if (!Array.isArray(d)) return { cookies: Object.fromEntries(Object.entries(d).map(([k, v]) => [k, String(v)])) };
  const ok = d.filter(c => c && c.name && c.value != null);
  if (!ok.length) throw new Error("Không đọc được cookie nào");
  return { cookies: Object.fromEntries(ok.map(c => [c.name, String(c.value)])),
    expires: Object.fromEntries(ok.filter(c => (c.expirationDate || c.expires) > 0).map(c => [c.name, Math.floor(c.expirationDate || c.expires)])) };
}
function maAdd() {
  modal("Thêm tài khoản bằng cookie", `<div class="field" style="margin-top:10px"><label>Tên (không bắt buộc)</label><input type="text" id="mx-name" autocomplete="off"></div>
    <div class="field"><label>Cookie của muse.ai</label><textarea id="mx-cookie" class="mono" rows="7" spellcheck="false" placeholder="a=1; b=2"></textarea>
      <div class="muted">Nhận chuỗi cookie hoặc JSON xuất từ tiện ích. Nhiều tài khoản thì mỗi dòng 1 tài khoản: tên | cookie.</div></div>
    <div class="field"><label>Proxy (không bắt buộc)</label><input type="text" id="mx-proxy" class="mono" autocomplete="off" placeholder="ip:cổng:user:pass"></div>
    <button class="primary" onclick="maAddGo(this)">Thêm</button>`);
  $("mx-cookie").focus();
}
async function maAddGo(btn) {
  const text = $("mx-cookie").value.trim(), lines = text.split("\n").filter(l => l.trim());
  const r = await act(async () => {
    if (!text) throw new Error("Chưa dán cookie");
    const body = !/^[[{]/.test(text) && (lines.length > 1 || /^[^=|]*\|/.test(text)) ? { batch: text } : { ...maCookies(text), label: $("mx-name").value.trim() };
    if ($("mx-proxy").value.trim()) body.proxy = $("mx-proxy").value;
    return mu("POST", "accounts", body);
  }, null, btn);
  if (!r) return;
  closePreview(); toast(`Đã thêm ${r.count} tài khoản.` + (r.warning ? " " + r.warning : ""), !!r.warning);
  await act(maLoad);
}
function maEdit(id) {
  const a = maGet(id), p = a.proxy;
  modal(a.label, `<div class="field" style="margin-top:10px"><label>Tên</label><div class="row"><input type="text" id="mx-name" value="${esc(a.label)}" style="flex:1; width:auto"><button onclick="maSave('${esc(id)}', { label: $('mx-name').value.trim() }, 'Đã đổi tên.', this)">Lưu tên</button></div></div>
    <div class="field"><label>Proxy riêng của tài khoản</label><div class="muted">Đang dùng: ${p ? esc(p.server + (p.username ? ", user " + p.username : "")) : "không có"}</div>
      <div class="row" style="margin-top:4px"><input type="text" id="mx-proxy" class="mono" autocomplete="off" placeholder="ip:cổng:user:pass hoặc socks5://user:pass@ip:cổng" style="flex:1; width:auto">
        <button onclick="$('mx-proxy').value.trim() ? maSave('${esc(id)}', { proxy: $('mx-proxy').value }, 'Đã lưu proxy.', this) : toast('Chưa điền proxy', true)">Lưu proxy</button>
        ${p ? `<button onclick="maProxyTest('${esc(id)}', this)">Thử proxy</button><button class="danger" onclick="maSave('${esc(id)}', { proxy: '' }, 'Đã bỏ proxy.', this)">Bỏ proxy</button>` : ""}</div></div>
    <div class="field"><label>Thay cookie mới</label><textarea id="mx-cookie" class="mono" rows="4" spellcheck="false"></textarea><button style="margin-top:6px" onclick="maNewCookie('${esc(id)}', this)">Lưu cookie</button></div>
    <div class="row"><button onclick="maQuota('${esc(id)}', this)">Đọc hạn mức</button><button onclick="maChat('${esc(id)}', this)">Hỏi thử 1 câu</button><span id="mx-say" class="muted"></span></div>`);
}
async function maSave(id, body, say, btn) { if (await act(() => mu("PUT", "accounts/" + id, body), say, btn)) { await act(maLoad); if ($("pv-modal")) maEdit(id); } }
async function maNewCookie(id, btn) {
  if (await act(async () => { const t = $("mx-cookie").value; if (!t.trim()) throw new Error("Chưa dán cookie"); return mu("POST", `accounts/${id}/cookies`, maCookies(t)); }, "Đã lưu cookie, bấm Kiểm tra để xác nhận.", btn)) { closePreview(); await act(maLoad); }
}
async function maAsk(btn, wait, fn, say) {      // việc phải đợi trình duyệt của Muse: hiện kết quả ngay trong cửa sổ
  $("mx-say").textContent = wait;
  const r = await act(fn, null, btn);
  if ($("mx-say")) $("mx-say").textContent = r ? say(r) : "";
  await act(maLoad);
}
const maProxyTest = (id, btn) => maAsk(btn, "Đang thử proxy...", () => mu("POST", `accounts/${id}/proxy/test`), r => (r.exit_ip ? `IP ra ${r.exit_ip}. ` : "") + (r.message || ""));
const maQuota = (id, btn) => maAsk(btn, "Đang đọc hạn mức...", () => mu("POST", `accounts/${id}/quota`, {}), q => [q.plan, q.weekly_used_pct != null && `tuần này đã dùng ${q.weekly_used_pct}%`, q.weekly_reset && `làm mới ${q.weekly_reset}`, q.extra_left].filter(Boolean).join(", "));
const maChat = (id, btn) => maAsk(btn, "Đang hỏi thử, có thể mất vài phút...", () => mu("POST", `accounts/${id}/chat_test`, {}), r => r.ok ? "Muse trả lời: " + r.reply.slice(0, 200) : "Chưa trả lời được: " + (r.message || "trống"));

// ---------- Làm từ link ----------
const ML_PARTS = [["story", "Truyện"], ["video", "Video"], ["image", "Ảnh từ thumbnail"], ["remake", "Làm lại video"]];
const ML_NAME = Object.fromEntries(ML_PARTS);
const ML_IMG = "Hãy mở rộng (outpaint) khung hình ảnh này sang tỷ lệ dọc 4:5 bằng cách tạo thêm nội dung bối cảnh phía trên và phía dưới khớp tự nhiên với ảnh gốc (ánh sáng, phong cách, không gian). Giữ nguyên toàn bộ cảnh gốc ở giữa, tuyệt đối không crop, không làm mờ viền, không thay đổi nhân vật. Nếu ảnh gốc có chữ, logo hay watermark thì xóa chúng đi.";
const ML_FIELDS = ["sChars", "sMin", "sMax", "sPrompt", "vChars", "vSec", "vAsp", "vPrompt", "vThumb", "iAsp", "iPrompt", "rSec", "rAsp", "rPrompt", "rFrames", "proxy"];
let mlParts = new Set(["story"]), mlJobs = [], mlFfmpeg = true, mlOpen = new Set();
const mlField = (label, html) => `<div class="field"><label>${label}</label>${html}</div>`;
const mlFrame = () => `<div class="card">
    <div class="pp" id="ml-parts" style="margin-bottom:10px">${ML_PARTS.map(p => `<label><input type="checkbox" value="${p[0]}" onchange="mlPart(this)"> ${p[1]}</label>`).join("")}</div>
    <div class="field"><label id="ml-ul"></label><textarea id="ml-urls" rows="4" spellcheck="false"></textarea></div>
    <div class="mu-pane" id="ml-story"><b>Truyện</b><div class="mu-row">${mlField("Ít nhất bao nhiêu từ", '<input type="number" id="ml-sMin" min="1000" step="500" value="5000">')}${mlField("Nhiều nhất bao nhiêu từ", '<input type="number" id="ml-sMax" min="1000" step="500" value="10000">')}
      ${mlField("Lấy tối đa bao nhiêu ký tự phụ đề", '<input type="number" id="ml-sChars" min="500" step="500" value="15000">')}</div>
      ${mlField("Yêu cầu thêm (không bắt buộc)", '<textarea id="ml-sPrompt" rows="2" placeholder="Ví dụ: kể ở ngôi thứ nhất, giọng hồi hộp"></textarea>')}<div class="muted">Truyện 5 đến 10 nghìn từ thường mất 15 đến 40 phút mỗi link.</div></div>
    <div class="mu-pane" id="ml-video"><b>Video</b><div class="mu-row">${mlField("Thời lượng", muSecs("ml-vSec", 15))}${mlField("Khung hình", '<select id="ml-vAsp"><option value="9:16">Dọc 9:16</option><option value="16:9">Ngang 16:9</option></select>')}
      ${mlField("Lấy tối đa bao nhiêu ký tự phụ đề", '<input type="number" id="ml-vChars" min="200" step="100" value="3000">')}</div>
      ${mlField("Muốn video thế nào", '<textarea id="ml-vPrompt" rows="2" placeholder="Ví dụ: khoảnh khắc kịch tính nhất, phong cách điện ảnh, ánh hoàng hôn"></textarea>')}<label><input type="checkbox" id="ml-vThumb" checked> Dùng ảnh thumbnail làm mẫu</label></div>
    <div class="mu-pane" id="ml-image"><b>Ảnh từ thumbnail</b><div class="mu-row">${mlField("Khung hình", '<select id="ml-iAsp"><option value="4:5">Dọc 4:5</option><option value="9:16">Dọc 9:16</option><option value="1:1">Vuông 1:1</option><option value="3:4">Dọc 3:4</option></select>')}</div>
      ${mlField("Yêu cầu vẽ", '<textarea id="ml-iPrompt" rows="3"></textarea>')}<button class="small" onclick="$('ml-iPrompt').value = ML_IMG; mlSaveForm()">Dùng lại yêu cầu mặc định</button></div>
    <div class="mu-pane" id="ml-remake"><b>Làm lại video</b><div class="muted">Muse xem video gốc rồi làm video mới tương tự: cùng bối cảnh, phong cách, cách quay, hình vẽ mới. Video gốc phải công khai, dài quá 60 giây thì chỉ lấy 60 giây đầu.</div>
      <div class="mu-row" style="margin-top:6px">${mlField("Thời lượng bản mới", muSecs("ml-rSec", 15))}${mlField("Khung hình", '<select id="ml-rAsp"><option value="auto">Như video gốc</option><option value="9:16">Dọc 9:16</option><option value="16:9">Ngang 16:9</option></select>')}</div>
      ${mlField("Muốn khác bản gốc chỗ nào (không bắt buộc)", '<textarea id="ml-rPrompt" rows="2"></textarea>')}<label><input type="checkbox" id="ml-rFrames" checked> Gửi kèm 3 khung hình chính để bám sát hơn</label></div>
    <div id="ml-warn" class="err" hidden>Máy chưa có ffmpeg nên chỉ làm được video từ 10 giây trở xuống.</div>
    <div class="row" style="margin-top:10px"><details><summary class="muted" style="cursor:pointer">Proxy khi tải từ YouTube</summary><input type="text" id="ml-proxy" class="mono" autocomplete="off" placeholder="ip:cổng:user:pass" style="margin-top:6px; min-width:300px"></details>
      <span class="grow"></span><button class="primary" id="ml-go" onclick="mlStart(this)"></button></div></div>
  <div class="card"><h3>Kết quả</h3><div class="tb-wrap" id="ml-list"><div class="empty2">Đang tải...</div></div></div>`;
function mlLoadForm() {
  const d = muGet("museLink", {});
  $("ml-iPrompt").value = ML_IMG;
  ML_FIELDS.forEach(k => { const el = $("ml-" + k); if (d[k] == null || d[k] === "") return; if (el.type === "checkbox") el.checked = d[k]; else el.value = d[k]; });
  if (Array.isArray(d.parts)) mlParts = new Set(d.parts.filter(p => ML_NAME[p]));
  $("mu-link").addEventListener("change", mlSaveForm);
  mlDrawParts();
}
function mlSaveForm() {
  const d = { parts: [...mlParts] };
  ML_FIELDS.forEach(k => { const el = $("ml-" + k); d[k] = el.type === "checkbox" ? el.checked : el.value; });
  muPut("museLink", d);
}
function mlPart(box) {      // "Làm lại video" là việc riêng, không ghép với 3 việc kia
  if (!box.checked) mlParts.delete(box.value);
  else if (box.value === "remake") mlParts = new Set(["remake"]);
  else { mlParts.delete("remake"); mlParts.add(box.value); }
  mlDrawParts();
}
function mlDrawParts() {
  document.querySelectorAll("#ml-parts input").forEach(b => { b.checked = mlParts.has(b.value); });
  ML_PARTS.forEach(p => { $("ml-" + p[0]).hidden = !mlParts.has(p[0]); });
  const re = mlParts.has("remake");
  $("ml-ul").textContent = re ? "Link Reel Facebook, TikTok hoặc YouTube, mỗi dòng 1 link" : "Link YouTube, mỗi dòng 1 link";
  $("ml-urls").placeholder = re ? "https://www.facebook.com/reel/..." : "https://www.youtube.com/watch?v=...";
  $("ml-go").textContent = re ? "Làm lại video" : mlParts.size ? "Làm " + ML_PARTS.filter(p => mlParts.has(p[0])).map(p => p[1].toLowerCase()).join(" + ") : "Chọn ít nhất 1 việc";
  $("ml-go").disabled = !mlParts.size;
  $("ml-warn").hidden = mlFfmpeg || !(re || mlParts.has("video"));
}
async function mlStart(btn) {
  const v = k => $("ml-" + k).value, r = await act(async () => {
    const urls = $("ml-urls").value.trim(), opts = { proxy: v("proxy").trim() };
    if (!urls) throw new Error("Chưa dán link nào");
    if (mlParts.has("story")) {
      if (+v("sMax") < +v("sMin")) throw new Error("Số từ tối đa phải lớn hơn hoặc bằng số từ tối thiểu");
      opts.story = { max_chars: +v("sChars"), min_words: +v("sMin"), max_words: +v("sMax"), prompt: v("sPrompt") };
    }
    if (mlParts.has("video")) opts.video = { max_chars: +v("vChars"), seconds: +v("vSec"), aspect: v("vAsp"), prompt: v("vPrompt"), use_thumb: $("ml-vThumb").checked };
    if (mlParts.has("image")) opts.image = { aspect: v("iAsp"), prompt: v("iPrompt").trim() || ML_IMG };
    if (mlParts.has("remake")) opts.remake = { seconds: +v("rSec"), aspect: v("rAsp"), prompt: v("rPrompt"), use_frames: $("ml-rFrames").checked };
    if (!mlFfmpeg && (opts.remake || (opts.video && opts.video.seconds > 10))) throw new Error("Máy chưa có ffmpeg nên chưa làm được video này");
    return mu("POST", "jobs", { parts: [...mlParts], urls, opts });
  }, d => `Đã thêm ${d.jobs.length} việc.` + (d.errors.length ? " Bỏ: " + d.errors.join("; ") : ""), btn);
  if (r) { $("ml-urls").value = ""; await act(mlLoad); }
}
async function mlLoad() {
  const d = await mu("GET", "jobs");
  mlJobs = d.jobs || [];
  if (mlFfmpeg !== (d.ffmpeg !== false)) { mlFfmpeg = d.ffmpeg !== false; mlDrawParts(); }
  mlDraw();
}
const ML_STATE = { queued: ["wait", "Đang chờ"], running: ["work", "Đang làm"], completed: ["ok", "Xong"], failed: ["bad", "Lỗi"] };
// Vẽ lại đúng dòng có thay đổi, để video đang xem và nhật ký đang cuộn không bị giật
function muRows(tb, list, keyOf, html) {
  const old = new Map([...tb.children].map(tr => [tr.dataset.id, tr]));
  let prev = null;
  list.forEach((x, i) => {
    const id = String(keyOf(x)), text = html(x, i);
    let tr = old.get(id);
    if (!tr) { tr = document.createElement("tr"); tr.dataset.id = id; }
    old.delete(id);
    if (tr.muLast !== text) {
      const vid = tr.querySelector("video"), log = tr.querySelector("pre"), top = log && log.scrollTop;
      tr.innerHTML = text; tr.muLast = text;
      const nv = tr.querySelector("video"), nl = tr.querySelector("pre");
      if (vid && nv && vid.getAttribute("src") === nv.getAttribute("src")) nv.replaceWith(vid);
      if (nl && log) nl.scrollTop = top;
    }
    const want = prev ? prev.nextSibling : tb.firstChild;
    if (want !== tr) tb.insertBefore(tr, want);
    prev = tr;
  });
  old.forEach(tr => tr.remove());
}
function muTable(box, list, head, empty, keyOf, html) {
  if (!list.length) { box.innerHTML = `<div class="empty2">${empty}</div>`; return; }
  if (!box.querySelector("tbody")) box.innerHTML = `<table class="tb"><thead><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody></tbody></table>`;
  muRows(box.querySelector("tbody"), list, keyOf, html);
}
function mlDraw() {
  if ($("ml-list")) muTable($("ml-list"), mlJobs, ["Video gốc", "Trạng thái", "Kết quả", ""], "Chưa có việc nào.", j => j.id, mlRow);
}
const muVideo = (url, name) => `<video class="mu-res" muted playsinline preload="metadata" src="${esc(url)}#t=0.5" data-src="${esc(url)}" data-name="${esc(name)}" onclick="muPlay(this)"></video>`;
const muImg = (url, name) => `<img class="mu-res" loading="lazy" src="${esc(url)}" alt="" data-src="${esc(url)}" data-name="${esc(name)}" onclick="muPlay(this)">`;
function muPlay(el) {
  const u = el.dataset.src, name = el.dataset.name;
  modal(name || "Xem", `<div style="text-align:center; margin-top:10px">${el.tagName === "VIDEO" || el.dataset.video ? `<video controls autoplay style="max-width:100%; max-height:70vh" src="${esc(u)}"></video>` : `<img alt="" style="max-width:100%; max-height:74vh" src="${esc(u)}">`}<div style="margin-top:8px">${muDl(u, name, "Tải về")}</div></div>`);
}
function mlRow(j) {
  const st = ML_STATE[j.status] || ["", j.status], busy = j.status === "running" || j.status === "queued", r = j.result || {}, id = esc(j.id);
  const parts = j.parts || [j.kind], done = j.done_parts || (j.status === "completed" ? parts : []), errs = j.part_errors || {};
  const out = parts.map(p => {
    let b = "";
    if (p === "story" && r.file) b = `<b>${esc(r.title)}</b><div class="muted">${muNum(r.words)} từ</div><button class="small" onclick="mlStory('${id}')">Đọc</button>`;
    else if (p === "story" && r.words) b = `<span class="muted">đã viết ${muNum(r.words)} từ</span>`;
    if ((p === "video" || p === "remake") && r.video) b = muVideo(muMedia(r.video), r.filename || "video.mp4") + muDl(muMedia(r.video), r.filename || "video.mp4", "Tải video");
    else if ((p === "video" || p === "remake") && r.clips && r.clips.length) b = `<span class="muted">xong ${r.clips.length} đoạn</span>`;
    if (p === "image" && r.image) b = muImg(muMedia(r.image), r.image_filename || "anh.png") + muDl(muMedia(r.image), r.image_filename || "anh.png", "Tải ảnh");
    if (!b && errs[p]) b = `<span class="err">${esc(String(errs[p]).slice(0, 200))}</span>`;
    return b || (done.includes(p) ? "" : `<span class="muted">chưa có ${ML_NAME[p].toLowerCase()}</span>`);
  }).map(b => `<div class="mu-out">${b}</div>`).join("");
  return `<td style="min-width:200px; max-width:420px"><a href="${/^https?:/.test(j.url) ? esc(j.url) : "#"}" target="_blank" rel="noopener">${esc(j.title || j.url)}</a><div class="muted">${parts.map(p => ML_NAME[p] || p).join(", ")}</div>
      ${j.caption ? `<details><summary class="muted" style="cursor:pointer">Caption gốc</summary><div class="mu-cap">${esc(j.caption)}</div><button class="small" onclick="mlCopy('${id}', this)">Chép caption</button></details>` : ""}</td>
    <td style="min-width:170px">${muPill(...st)}${busy ? muBar(j.progress) : ""}<div class="${j.status === "failed" ? "err" : "muted"}">${esc(j.status === "failed" ? j.error : j.step || "")}</div>
      <button class="small" onclick="mlLogs('${id}')">${mlOpen.has(j.id) ? "Ẩn" : "Xem"} nhật ký</button>${mlOpen.has(j.id) ? `<pre class="mu-log">${esc((j.logs || []).join("\n"))}</pre>` : ""}</td>
    <td>${out}</td><td><div class="row">${busy ? "" : `<button class="small" onclick="mlDo('${id}', 'POST', '/retry')">Chạy lại</button><button class="small danger" onclick="mlDel('${id}')">Xoá</button>`}</div></td>`;
}
const mlGet = id => mlJobs.find(j => j.id === id) || {};
function mlLogs(id) { mlOpen.has(id) ? mlOpen.delete(id) : mlOpen.add(id); mlDraw(); }
async function mlDo(id, method, tail) { await act(() => mu(method, "jobs/" + id + tail, method === "POST" ? {} : undefined)); await act(mlLoad); }
async function mlDel(id) { if (confirm("Xoá việc này và các file nó đã tạo (truyện, video, ảnh)? Không lấy lại được.")) await mlDo(id, "DELETE", ""); }
async function mlCopy(id, btn) { if (await act(async () => { await navigator.clipboard.writeText(mlGet(id).caption); return true; })) btn.textContent = "Đã chép"; }
async function mlStory(id) {
  const file = (mlGet(id).result || {}).file, d = await act(() => mu("GET", "stories/" + encodeURIComponent(file)));
  if (!d) return;
  modal(d.name, `<div class="row" style="margin:10px 0"><button onclick="act(async () => { await navigator.clipboard.writeText($('mx-story').textContent); return true; }, 'Đã chép.')">Chép</button><button onclick="mlSaveStory()">Tải .txt</button></div><div id="mx-story" class="mu-story"></div>`);
  $("mx-story").textContent = d.text; $("mx-story").dataset.name = d.name;
}
function mlSaveStory() {
  const a = document.createElement("a"), box = $("mx-story");
  a.href = URL.createObjectURL(new Blob([box.textContent], { type: "text/plain;charset=utf-8" })); a.download = box.dataset.name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// ---------- Tạo hàng loạt ----------
// Danh sách nằm ở trình duyệt; mỗi dòng gửi thành 1 việc video cho Muse. Đổi sang
// màn hình khác vẫn chạy tiếp, đóng hẳn trang thì dòng chưa gửi đợi mở lại.
let mbRows = [], mbSeq = 1, mbGo = false, mbChar = null, mbTimer = null, mbPolling = false;
const MB_STATE = { idle: ["", "Chưa chạy"], queued: ["wait", "Đang chờ"], sending: ["work", "Đang gửi"], running: ["work", "Đang làm"], completed: ["ok", "Xong"], failed: ["bad", "Lỗi"] };
const mbBusy = r => ["queued", "sending", "running"].includes(r.status);
const MB_SECS = [5, 6, 8, 10];
const mbFrame = () => `<div class="card">
    <div class="field"><label>Nội dung video, mỗi dòng 1 video</label><textarea id="mb-lines" rows="5" placeholder="Một chú mèo cam ngồi bên cửa sổ ngày mưa, quay chậm"></textarea></div>
    <div class="field"><label>Yêu cầu chung, thêm vào đầu mọi video (không bắt buộc)</label><textarea id="mb-fixed" rows="2"></textarea></div>
    <div class="row"><select id="mb-asp" aria-label="Khung hình"><option value="9:16">Dọc 9:16</option><option value="16:9">Ngang 16:9</option></select>
      <select id="mb-sec" aria-label="Thời lượng">${MB_SECS.map(s => `<option value="${s}" ${s === 10 ? "selected" : ""}>${s} giây</option>`).join("")}</select>
      <label>Làm cùng lúc <input type="number" id="mb-max" min="1" max="16" value="3" style="width:60px"></label>
      <button onclick="$('mb-char').click()">Ảnh nhân vật chung</button><input type="file" id="mb-char" accept="image/*" hidden onchange="mbPickChar(this)"><span id="mb-charbox"></span>
      <span class="grow"></span><button onclick="mbAdd()">Thêm vào danh sách</button><button class="primary" onclick="mbRunNew()">Thêm và chạy</button></div></div>
  <div class="card" id="mb-drop"><div class="row"><h3 style="margin:0">Danh sách</h3><span id="mb-stat" class="muted"></span><span class="grow"></span>
      <button class="small" onclick="$('mb-imgs').click()">Thêm từ ảnh</button><input type="file" id="mb-imgs" accept="image/*" multiple hidden onchange="mbPickImgs(this)">
      <button class="small primary" onclick="mbRunAll()">Chạy dòng đã chọn</button><button class="small" onclick="mbStop()">Dừng hàng chờ</button><button class="small" onclick="mbRetry()">Chạy lại dòng lỗi</button>
      <button class="small" onclick="mbDownload()">Tải video đã chọn</button><button class="small" onclick="mbClear(false)">Bỏ dòng đã xong</button><button class="small danger" onclick="mbClear(true)">Xoá hết</button></div>
    <div class="tb-wrap" id="mb-list" style="margin-top:8px"></div></div>`;
function mbLoadForm() {
  const f = muGet("museBatchForm", {});
  if (f.fixed) $("mb-fixed").value = f.fixed;
  ["asp", "sec", "max"].forEach(k => { if (f[k]) $("mb-" + k).value = f[k]; });
  ["fixed", "asp", "sec", "max"].forEach(k => $("mb-" + k).addEventListener("change", () => muPut("museBatchForm", { fixed: $("mb-fixed").value, asp: $("mb-asp").value, sec: $("mb-sec").value, max: $("mb-max").value })));
  const drop = $("mb-drop");
  ["dragover", "dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => {
    if (![...(e.dataTransfer ? e.dataTransfer.types : [])].includes("Files")) return;
    e.preventDefault(); drop.classList.toggle("over", ev === "dragover");
    if (ev === "drop") act(() => mbAddImgs(e.dataTransfer.files));
  }));
}
function mbLoadRows() {
  const d = muGet("museBatch", {});
  mbRows = (d.rows || []).map(r => r.status === "sending" ? { ...r, status: "idle" } : r);
  mbSeq = Math.max(0, ...mbRows.map(r => r.id)) + 1;
  mbGo = mbRows.some(r => r.status === "queued" && !r.lostImg);
  mbRows.forEach(r => { if (r.status === "queued" && r.lostImg) r.status = "idle"; });
  if (mbRows.some(mbBusy)) mbPoll();
}
// Ảnh không lưu (quá nặng cho bộ nhớ trình duyệt): tải lại trang thì phải chọn lại
function mbSave() { muPut("museBatch", { rows: mbRows.map(r => ({ ...r, img: null, lostImg: r.lostImg || !!r.img })) }); }
function mbNew(prompt, img) { return { id: mbSeq++, prompt, img: img || null, asp: $("mb-asp").value, sec: +$("mb-sec").value, on: true, status: "idle", progress: 0, task: "", url: "", name: "", error: "" }; }
function mbAdd() {
  const lines = $("mb-lines").value.split("\n").map(s => s.trim()).filter(Boolean);
  if (!lines.length) { toast("Chưa điền nội dung nào", true); return []; }
  const rows = lines.map(p => mbNew(p));
  mbRows.push(...rows); $("mb-lines").value = ""; mbSave(); mbDraw();
  return rows;
}
function mbRunNew() { mbStart(mbAdd()); }
function mbStart(rows) {
  if (!rows.length) return;
  if (rows.some(r => r.lostImg && !r.img)) toast("Có dòng mất ảnh sau khi tải lại trang, hãy chọn lại ảnh cho dòng đó.", true);
  rows.filter(r => !(r.lostImg && !r.img)).forEach(r => { r.status = "queued"; r.error = ""; r.progress = 0; });
  mbGo = true; mbSave(); mbPump(); mbPoll();
}
function mbRunAll() {
  const rows = mbRows.filter(r => r.on && ["idle", "failed"].includes(r.status));
  rows.length ? mbStart(rows) : toast("Không có dòng nào đang chọn mà chưa chạy", true);
}
function mbRetry() { const rows = mbRows.filter(r => r.status === "failed"); rows.length ? mbStart(rows) : toast("Không có dòng lỗi"); }
function mbStop() {
  const rows = mbRows.filter(r => r.status === "queued");
  rows.forEach(r => { r.status = "idle"; }); mbGo = false; mbSave(); mbDraw();
  toast(`Đã bỏ ${rows.length} dòng khỏi hàng chờ. Dòng đã gửi cho Muse vẫn làm tiếp.`);
}
function mbClear(all) {
  if (all && !confirm("Xoá hết danh sách? Video đã làm vẫn còn trong Kho file.")) return;
  mbRows = all ? [] : mbRows.filter(r => r.status !== "completed"); mbSave(); mbDraw();
}
async function mbDownload() {
  const rows = mbRows.filter(r => r.on && r.url);
  if (!rows.length) return toast("Chưa có video xong nào đang chọn", true);
  for (const r of rows) {
    const a = document.createElement("a");
    a.href = r.url; a.download = `video_${String(mbRows.indexOf(r) + 1).padStart(3, "0")}.mp4`; a.click();
    await new Promise(ok => setTimeout(ok, 600));
  }
}
// Ảnh lớn thu về tối đa 2048px trước khi gửi
async function mbImage(file) {
  const bmp = await createImageBitmap(file).catch(() => { throw new Error(`Không đọc được ảnh ${file.name}`); });
  const k = Math.min(1, 2048 / Math.max(bmp.width, bmp.height));
  if (k === 1 && file.size < 1.5e6 && /^image\/(jpeg|png|webp)$/.test(file.type))
    return new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(file); });
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  const g = c.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); g.drawImage(bmp, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", .92);
}
async function mbAddImgs(files) {
  const rows = [];
  for (const f of [...files].filter(f => f.type.startsWith("image/"))) rows.push(mbNew("", await mbImage(f)));
  mbRows.push(...rows); mbSave(); mbDraw();
  return true;
}
function mbPickImgs(input) { const f = [...input.files]; input.value = ""; act(() => mbAddImgs(f)); }
async function mbPickChar(input) { const f = input.files[0]; input.value = ""; if (f) { mbChar = await act(() => mbImage(f)); mbCharDraw(); } }
function mbCharDraw() { $("mb-charbox").innerHTML = mbChar ? `<img class="mu-thumb" src="${mbChar}" alt="Ảnh nhân vật chung"> <button class="small" onclick="mbChar = null; mbCharDraw()">Bỏ</button>` : ""; }
async function mbRowImg(id, input) { const r = mbRow(id), f = input.files[0]; if (r && f) { const img = await act(() => mbImage(f)); if (img) { r.img = img; r.lostImg = false; mbSave(); mbDraw(); } } }
const mbRow = id => mbRows.find(r => r.id === id);
function mbSet(id, key, val) {      // ô đang gõ đã đúng rồi: nhớ là dòng này không cần vẽ lại, kẻo mất con trỏ
  const r = mbRow(id), tr = document.querySelector(`#mb-list tr[data-id="${id}"]`);
  if (!r) return;
  r[key] = val; mbSave();
  if (tr) tr.muLast = mbRowHtml(r);
}
function mbDel(id) { mbRows = mbRows.filter(r => r.id !== id); mbSave(); mbDraw(); }
function mbAll(on) { mbRows.forEach(r => { r.on = on; }); mbSave(); mbDraw(); }
function mbDraw() {
  const box = $("mb-list");
  if (!box) return;
  const n = s => mbRows.filter(r => s.includes(r.status)).length;
  $("mb-stat").textContent = mbRows.length ? `${mbRows.length} dòng, ${n(["sending", "running"])} đang làm, ${n(["queued"])} chờ, ${n(["completed"])} xong, ${n(["failed"])} lỗi` : "";
  muTable(box, mbRows, ['<input type="checkbox" aria-label="Chọn tất cả" checked onchange="mbAll(this.checked)">', "Ảnh", "Nội dung", "Khung", "Trạng thái", "Video", ""], "Chưa có dòng nào. Điền nội dung ở trên, hoặc kéo thả ảnh vào đây.", r => r.id, mbRowHtml);
}
function mbRowHtml(r) {
  const lock = mbBusy(r) ? "disabled" : "";
  return `<td><input type="checkbox" aria-label="Chọn dòng" ${r.on ? "checked" : ""} onchange="mbSet(${r.id}, 'on', this.checked)"></td>
      <td><label class="mu-pick" title="Chọn ảnh mẫu">${r.img ? `<img class="mu-thumb" src="${r.img}" alt="">` : r.lostImg ? "chọn lại" : "+ ảnh"}<input type="file" accept="image/*" hidden ${lock} onchange="mbRowImg(${r.id}, this)"></label></td>
      <td style="min-width:260px"><textarea rows="3" ${lock} oninput="mbSet(${r.id}, 'prompt', this.value)">${esc(r.prompt)}</textarea></td>
      <td><select ${lock} aria-label="Khung hình" onchange="mbSet(${r.id}, 'asp', this.value)">${["9:16", "16:9"].map(a => `<option ${a === r.asp ? "selected" : ""}>${a}</option>`).join("")}</select>
        <select ${lock} aria-label="Thời lượng" style="margin-top:4px" onchange="mbSet(${r.id}, 'sec', +this.value)">${MB_SECS.map(s => `<option value="${s}" ${s === r.sec ? "selected" : ""}>${s} giây</option>`).join("")}</select></td>
      <td style="min-width:140px">${muPill(...MB_STATE[r.status])}${mbBusy(r) ? muBar(r.progress) : ""}${r.error ? `<div class="err">${esc(r.error.slice(0, 220))}</div>` : ""}</td>
      <td>${r.url ? muVideo(r.url, r.name || "video.mp4") + muDl(r.url, r.name || "video.mp4", "Tải") : ""}</td>
      <td><div class="row"><button class="small" ${lock} onclick="mbStart([mbRow(${r.id})])">Chạy</button><button class="small danger" onclick="mbDel(${r.id})">Xoá</button></div></td>`;
}
function mbPump() {
  const max = Math.max(1, Math.min(16, +(($("mb-max") || {}).value || muGet("museBatchForm", {}).max) || 3));
  while (mbGo && mbRows.filter(r => ["sending", "running"].includes(r.status)).length < max) {
    const r = mbRows.find(x => x.status === "queued");
    if (!r) break;
    mbSend(r);
  }
  mbDraw();
}
async function mbSend(r) {
  r.status = "sending"; r.progress = 5; r.url = "";
  const prompt = [(($("mb-fixed") || {}).value ?? muGet("museBatchForm", {}).fixed ?? "").trim(), r.prompt.trim()].filter(Boolean).join("\n"), images = [r.img, mbChar].filter(Boolean);
  try {
    if (!prompt) throw new Error("Chưa có nội dung");
    const t = await mu("POST", "videos", { prompt, model: "muse-video", aspect_ratio: r.asp, duration: r.sec, ...(images.length ? { images } : {}) });
    r.task = t.task_id || t.id; r.status = "running"; r.progress = t.progress || 10;
  } catch (e) {
    if (/Muse chưa chạy/.test(e.message)) {      // vừa mở tool: bật Muse rồi để vòng hỏi sau gửi lại
      r.status = "queued"; mbSave(); mbDraw();
      return api("POST", "/api/muse2api/start", {}).catch(() => {});
    }
    r.status = "failed"; r.error = e.message;
  }
  mbSave(); mbPump();
}
async function mbCheck() {
  for (const r of mbRows.filter(r => r.status === "running" && r.task)) {
    try {
      const t = await mu("GET", "videos/" + encodeURIComponent(r.task));
      r.progress = t.progress || r.progress;
      if (t.status === "completed") { const res = t.result || {}; r.status = "completed"; r.url = muMedia(t.url || res.url); r.name = res.filename || ""; }
      else if (t.status === "failed") { r.status = "failed"; r.error = t.error || "Muse không làm được video này"; }
    } catch (e) { if (/không tồn tại/.test(e.message)) { r.status = "failed"; r.error = "Muse không còn việc này, hãy chạy lại"; } }
  }
  mbSave(); mbPump();
}
async function mbPoll() {        // chạy cả khi đang ở màn hình khác
  clearTimeout(mbTimer);
  if (mbPolling) return;
  mbPolling = true;
  try { await mbCheck(); } finally { mbPolling = false; }
  if (mbRows.some(mbBusy)) mbTimer = setTimeout(mbPoll, 5000); else mbGo = false;
}

// ---------- Kho file ----------
let mfItems = [], mfPick = new Set(), mfKind = "", mfHist = [];
const MF_KIND = { video: "Video", image: "Ảnh", chat: "Viết chữ", text: "Viết chữ" };
const mfFrame = () => `<div class="card"><div class="row"><h3 style="margin:0">Video và ảnh đã làm</h3><span id="mf-stat" class="muted"></span><span class="grow"></span>
      <select aria-label="Loại file" onchange="mfKind = this.value; mfDraw()"><option value="">Tất cả</option><option value="video">Video</option><option value="image">Ảnh</option></select>
      <button class="small" onclick="mfAll()">Chọn hết</button><button class="small danger" id="mf-del" onclick="mfDelete(this)">Xoá file đã chọn</button></div>
    <div class="mu-grid" id="mf-grid" style="margin-top:10px"></div></div>
  <div class="card"><div class="row"><h3 style="margin:0">Lịch sử gửi Muse</h3><span class="grow"></span><label>Đợi tới lượt tối đa <input type="number" id="mf-wait" min="0" max="1440" style="width:70px" onchange="mfWait(this)"> phút (0 là không giới hạn)</label>
      <button class="small" onclick="mfClear(this)">Xoá lịch sử</button></div><div class="tb-wrap" id="mf-hist" style="margin-top:8px"></div></div>`;
async function mfLoad() {
  const [f, h, q] = await Promise.all([mu("GET", "files"), mu("GET", "history"), mu("GET", "queue")]);
  mfItems = f.media || []; mfHist = h.tasks || [];
  if (!$("mf-grid")) return;
  if (document.activeElement !== $("mf-wait")) $("mf-wait").value = Math.round(q.queue_timeout / 60);
  mfDraw();
}
const mfShown = () => mfItems.filter(x => !mfKind || x.kind === mfKind);
function mfDraw() {
  const list = mfShown(), have = new Set(mfItems.map(x => x.name));
  mfPick = new Set([...mfPick].filter(n => have.has(n)));
  $("mf-stat").textContent = mfItems.length ? `${mfItems.length} file, ${muNum(Math.round(mfItems.reduce((s, x) => s + x.bytes, 0) / 1048576))} MB` : "";
  $("mf-del").disabled = !mfPick.size; $("mf-del").textContent = "Xoá file đã chọn" + (mfPick.size ? ` (${mfPick.size})` : "");
  muHtml($("mf-grid"), list.length ? list.slice(0, 300).map(x => {
    const u = muMedia(x.url);
    return `<div class="mu-file"><img loading="lazy" alt="" src="${esc(x.kind === "video" ? u + "/thumbnail" : u)}" data-src="${esc(u)}" data-name="${esc(x.name)}" ${x.kind === "video" ? 'data-video="1"' : ""} onclick="muPlay(this)" onerror="this.classList.add('none')">
      <div class="row"><label title="${esc(x.name)}"><input type="checkbox" data-n="${esc(x.name)}" ${mfPick.has(x.name) ? "checked" : ""} onchange="mfTick(this)"> ${MF_KIND[x.kind]}, ${muDate(x.mtime)}</label><span class="grow"></span>${muDl(u, x.name, "Tải")}</div></div>`;
  }).join("") + (list.length > 300 ? `<div class="muted">Đang hiện 300 file mới nhất.</div>` : "") : '<div class="empty2">Chưa có file nào.</div>');
  muHtml($("mf-hist"), !mfHist.length ? '<div class="empty2">Chưa có gì.</div>' : `<table class="tb"><thead><tr><th>Lúc</th><th>Việc</th><th>Nội dung</th><th>Kết quả</th></tr></thead><tbody>${mfHist.map(t => {
    const st = { completed: ["ok", "Xong"], succeeded: ["ok", "Xong"], failed: ["bad", "Lỗi"], queued: ["wait", "Đang chờ"] }[t.status] || ["work", "Đang làm"];
    return `<tr><td style="white-space:nowrap">${muDate(t.created_at)}</td><td>${esc(MF_KIND[t.kind] || t.kind)}</td><td><div class="clip">${esc(String(t.prompt || "").slice(0, 300))}</div></td><td>${muPill(...st)}${t.error ? `<div class="err">${esc(String(t.error).slice(0, 220))}</div>` : ""}</td></tr>`;
  }).join("")}</tbody></table>`);
}
function mfTick(b) { b.checked ? mfPick.add(b.dataset.n) : mfPick.delete(b.dataset.n); mfDraw(); }
function mfAll() { const all = mfShown().slice(0, 300), full = all.length && all.every(x => mfPick.has(x.name)); all.forEach(x => full ? mfPick.delete(x.name) : mfPick.add(x.name)); mfDraw(); }
async function mfDelete(btn) {
  if (!confirm(`Xoá ${mfPick.size} file khỏi máy? Không lấy lại được.`)) return;
  await act(() => mu("POST", "files/delete", { names: [...mfPick] }), r => `Đã xoá ${r.removed} file.` + (r.errors.length ? " Lỗi: " + r.errors[0] : ""), btn);
  mfPick.clear(); await act(mfLoad);
}
async function mfWait(input) { const m = Math.max(0, Math.min(1440, Math.round(+input.value || 0))); input.value = m; await act(() => mu("PUT", "queue", { queue_timeout: m * 60 }), "Đã lưu."); }
async function mfClear(btn) { if (confirm("Xoá lịch sử? File đã làm vẫn giữ.")) { await act(() => mu("POST", "history/clear", { keep: 0 }), "Đã xoá.", btn); await act(mfLoad); } }
