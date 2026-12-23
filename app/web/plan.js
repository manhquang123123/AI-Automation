"use strict";
// Tab Kế hoạch: Gemini đọc sổ tay rồi đề xuất bài cho từng ngày, bạn duyệt thì
// tool mới làm. Cũng là chỗ viết sổ tay nhóm và sổ tay Page.
let khTab = "", khData = null, khTimer = null, planWait = 0;
const KH_MODES = { ask: "Lên kế hoạch, chờ tôi duyệt", auto: "Tự làm luôn, không cần duyệt", off: "Tắt" };
const KH_HINT = "vd: Khán giả nữ trên 45, thích chuyện gia đình. Ngày 3 bài: 2 story có WordPress, 1 video ngắn khỏi WordPress. Hay cào Reel của https://www.facebook.com/tenpage về làm lại. Tránh chính trị. Video tối đa 5.000đ/ngày.";
const khNote = p => (p.content_focus || "").trim();
const khGroup = p => pageGroups.find(g => g.id === p.group_id) || {};
const khVnDay = d => d.split("-").reverse().join("/");

async function khOpen() {
  try { await refreshPages(); } catch (e) { toast(e.message, true); }
  if (!khTab) khTab = pagesCache.some(khNote) || pageGroups.some(g => (g.notebook || "").trim()) ? "list" : "notes";
  khDraw();
}
function khSet(t) { khTab = t; khDraw(); }
function khDraw() {
  const tab = (k, label) => `<button class="${khTab === k ? "active" : ""}" onclick="khSet('${k}')">${label}</button>`;
  $("view-plan").innerHTML = `<div class="vh"><h2>Kế hoạch</h2><div class="seg">${tab("list", "Kế hoạch")}${tab("notes", "Sổ tay")}</div>
      <p>${khTab === "list" ? "Gemini đọc sổ tay, số liệu và kho bài đã cào rồi đề xuất bài cho từng Page. Bạn duyệt thì tool mới làm."
        : "Viết như nhắn tin: khán giả, chủ đề, ngày mấy bài, kiểu bài, nguồn, có WordPress không, tối đa bao nhiêu tiền video. Bấm ra ngoài ô là tự lưu."}</p></div>
    ${khTab === "list" ? khFormHtml() + `<div id="kh-list"></div>` : khNotesHtml()}`;
  khLoad();
}

// ---------- Kế hoạch ----------
function khFormHtml() {
  return `<div class="card"><div class="row kh-form">
      <select id="kh-day" aria-label="Ngày cần lên kế hoạch"><option value="tomorrow">Ngày mai</option><option value="today">Hôm nay</option></select>
      <select id="kh-who" aria-label="Page cần lên kế hoạch"><option value="">Mọi Page có sổ tay</option>
        ${pageGroups.length ? `<optgroup label="Nhóm">${pageGroups.map(g => `<option value="g${g.id}">${esc(g.name)}</option>`).join("")}</optgroup>` : ""}
        <optgroup label="Page">${pagesCache.map(p => `<option value="p${p.id}">${esc(p.name)}</option>`).join("")}</optgroup></select>
      <input type="text" id="kh-wish" placeholder="Dặn thêm cho lần này (không bắt buộc), vd: mai là Noel" maxlength="1000">
      <button class="primary" id="kh-go" onclick="khStart(this)">Lên kế hoạch</button></div>
    <div class="row" style="margin-top:8px"><label>Mỗi ngày tự lên kế hoạch cho ngày mai lúc <input type="time" id="kh-time" onchange="khTime(this)"></label>
      <span class="muted">Giờ của máy này, tool phải đang mở. Xoá giờ để tắt.</span></div>
    <div id="kh-live" aria-live="polite"></div></div>`;
}
async function khLoad() {
  clearTimeout(khTimer);
  let d;
  try { d = await api("GET", "/api/plan"); } catch (e) { if (!khData) toast(e.message, true); return; }
  khData = d;
  planWait = d.items.filter(i => i.state === "wait").length; renderRail();
  if (currentView !== "plan" || khTab !== "list" || !$("kh-list")) return;
  if (document.activeElement !== $("kh-time")) $("kh-time").value = d.plan_time;
  $("kh-go").disabled = d.live.running;
  $("kh-live").innerHTML = d.live.running ? `<div class="kh-run">${esc(d.live.message || "Đang chuẩn bị")}…</div>` : "";
  const html = khListHtml(d), box = $("kh-list");
  if (box._html !== html) { box._html = html; box.innerHTML = html; }
  if (d.live.running) khTimer = setTimeout(khLoad, 3000);
}
const khOpenItems = pid => khData.items.filter(i => i.state !== "made" && (!pid || i.page_id === pid));
const khCost = items => items.reduce((a, i) => a + (i.cost || 0), 0);
function khListHtml(d) {
  const open = khOpenItems(), cost = khCost(open), pages = d.pages.filter(p => d.items.some(i => i.page_id === p.page_id) || (p.error && p.has_notes));
  if (!pages.length) return `<div class="card empty2">${d.pages.some(p => p.has_notes) ? "Chưa có kế hoạch nào từ hôm nay trở đi. Bấm Lên kế hoạch, mỗi Page mất khoảng nửa phút."
    : `Chưa Page nào có sổ tay.<br><button class="primary" style="margin-top:10px" onclick="khSet('notes')">Viết sổ tay</button>`}</div>`;
  return (open.length ? `<div class="row kh-all"><b>${open.length} bài chờ bạn duyệt</b><span class="muted">${cost ? "tiền video khoảng " + vnd(cost) : "không tốn tiền video"}</span><span style="flex:1"></span>
      <button class="danger" onclick="khDrop(0, this)">Bỏ hết</button><button class="primary" onclick="khApprove(0, this)">Duyệt hết</button></div>` : "")
    + pages.map(p => {
      const items = d.items.filter(i => i.page_id === p.page_id), wait = items.filter(i => i.state !== "made").length;
      return `<div class="card kh-page"><div class="row"><h3 style="margin:0">${esc(p.name)}</h3><span class="muted">${esc(p.tz)}${p.mode === "auto" ? " · tự làm luôn" : ""}</span><span style="flex:1"></span>
          ${wait > 1 && pages.length > 1 ? `<button class="small" onclick="khApprove(${p.page_id}, this)">Duyệt ${wait} bài của Page này</button>` : ""}
          <button class="small" onclick="khNoteOf(${p.page_id})">Sổ tay</button></div>
        ${p.error ? `<div class="err">${esc(p.error)}</div>` : ""}${p.note ? `<p class="muted kh-note">${esc(p.note)}</p>` : ""}
        ${items.map(i => khRow(i, p)).join("")}</div>`;
    }).join("");
}
function khRow(i, p) {
  const day = i.day === p.today ? "Hôm nay" : i.day === p.tomorrow ? "Ngày mai" : khVnDay(i.day), open = i.state !== "made", err = i.error || i.now.error;
  const facts = [i.make_wp ? "WordPress + Facebook" : "Chỉ Facebook", i.cost === null ? "chưa rõ giá video" : i.cost ? vnd(i.cost) : ""].filter(Boolean).join(" · ");
  return `<div class="kh-it"><div class="kh-when"><b>${esc(i.slot_time)}</b><span>${day}</span></div>
    <div class="kh-main"><div><span class="mu-pill">${esc(i.format_name)}</span> <b>${esc(i.title)}</b></div>
      ${i.request && i.request !== i.title ? `<div class="clip">${esc(i.request)}</div>` : ""}
      ${i.reason ? `<div class="kh-why">Vì sao: ${esc(i.reason)}</div>` : ""}
      <div class="muted">${facts}${i.source_url ? ` · nguồn <a href="${esc(i.source_url)}" target="_blank" rel="noopener noreferrer">${esc(i.source_name || "mở")}</a>` : ""}</div>
      ${err ? `<div class="err">${esc(err)}</div>` : ""}</div>
    <div class="kh-act">${open ? `<button class="primary" onclick="khApproveOne(${i.id}, this)">${i.state === "error" ? "Thử lại" : "Duyệt"}</button><button onclick="khEdit(${i.id})">Sửa</button><button class="danger" onclick="khDropOne(${i.id}, this)">Bỏ</button>`
      : `<span class="mu-pill ${i.now.kind}">${esc(i.now.label)}</span>${i.now.queue_id ? `<button onclick="openPreview(${i.now.queue_id})">Xem bài</button>` : i.video_id ? `<button onclick="showView('video')">Xem video</button>` : ""}`}</div></div>`;
}
async function khStart(btn) {
  const who = $("kh-who").value, id = Number(who.slice(1));
  const ids = !who ? null : who[0] === "p" ? [id] : pagesCache.filter(p => p.group_id === id).map(p => p.id);
  if (ids && !ids.length) return toast("Nhóm này chưa có Page nào.", true);
  if (await act(() => api("POST", "/api/plan", { page_ids: ids, day: $("kh-day").value, wish: $("kh-wish").value }), null, btn)) khLoad();
}
async function khTime(el) { await act(() => api("PUT", "/api/settings", { plan_time: el.value }), el.value ? `Mỗi ngày ${el.value} tool tự lên kế hoạch.` : "Đã tắt tự lên kế hoạch."); }
async function khDo(ids, btn) {
  const r = await act(() => api("POST", "/api/plan/approve", { ids }), d => `Đã duyệt ${d.done} bài, tool đang làm.` + (d.errors.length ? ` ${d.errors.length} bài lỗi: ${d.errors[0].error}` : ""), btn);
  khLoad(); refreshWait();
  return r;
}
const khApproveOne = (id, btn) => khDo([id], btn);
function khApprove(pid, btn) {
  const items = khOpenItems(pid), cost = khCost(items);
  if (cost && !confirm(`Duyệt ${items.length} bài? Tiền video khoảng ${vnd(cost)}, trừ vào ví aigiare.`)) return;
  khDo(items.map(i => i.id), btn);
}
async function khDropOne(id, btn) { await act(() => api("POST", "/api/plan/drop", { ids: [id] }), "Đã bỏ.", btn); khLoad(); }
async function khDrop(pid, btn) {
  const ids = khOpenItems(pid).map(i => i.id);
  if (!confirm(`Bỏ cả ${ids.length} bài chưa duyệt?`)) return;
  await act(() => api("POST", "/api/plan/drop", { ids }), "Đã bỏ.", btn); khLoad();
}
function khEdit(id) {
  const i = khData.items.find(x => x.id === id);
  if (!i) return;
  const fmts = Object.entries(khData.formats).filter(([, f]) => f.sources.includes(i.source_kind));
  modal(`Sửa bài · ${i.page_name}`, `<div class="row" style="margin:12px 0"><label>Kiểu bài <select id="ke-format">${fmts.map(([k, f]) => `<option value="${k}" ${k === i.format ? "selected" : ""}>${esc(f.name)}</option>`).join("")}</select></label>
      <label>Giờ đăng ${khVnDay(i.day)} <input type="time" id="ke-time" value="${esc(i.slot_time)}"></label>
      <label><input type="checkbox" id="ke-wp" ${i.make_wp ? "checked" : ""}> Làm bài WordPress</label></div>
    <div class="field"><label for="ke-title">Tên bài</label><input type="text" id="ke-title" value="${esc(i.title)}"></div>
    <div class="field"><label for="ke-req">Yêu cầu cho AI</label><textarea id="ke-req" rows="6">${esc(i.request)}</textarea></div>
    ${i.source_url ? `<div class="field"><label>Nguồn</label><div class="muted"><a href="${esc(i.source_url)}" target="_blank" rel="noopener noreferrer">${esc(i.source_name || i.source_url)}</a> ${esc(i.source_text)}</div></div>` : ""}
    <div class="row"><button class="primary" onclick="khSave(${id}, true, this)">Lưu và duyệt</button><button onclick="khSave(${id}, false, this)">Lưu</button></div>`);
}
async function khSave(id, go, btn) {
  const body = { format: $("ke-format").value, slot_time: $("ke-time").value, make_wp: $("ke-wp").checked, title: $("ke-title").value, request: $("ke-req").value };
  if (!await act(() => api("PUT", "/api/plan/" + id, body), go ? null : "Đã lưu.", btn)) return;
  closePreview();
  if (go) khDo([id]); else khLoad();
}

// ---------- Sổ tay ----------
const khModeSel = (cur, own, on) => `<select onchange="${on}">${own ? `<option value="">Kế hoạch: theo nhóm</option>` : ""}${Object.entries(KH_MODES).map(([k, v]) => `<option value="${k}" ${k === cur ? "selected" : ""}>${v}</option>`).join("")}</select>`;
function khNotesHtml() {
  const page = p => `<details class="kh-pg" id="kh-pg-${p.id}"><summary><b>${esc(p.name)}</b><span class="muted">${esc(khSum(p))}</span></summary>
      <div class="field"><label for="kh-n-${p.id}">Sổ tay của Page này${p.group_id ? " (khác sổ tay nhóm thì theo ô này)" : ""}</label>
        <textarea id="kh-n-${p.id}" rows="5" maxlength="4000" placeholder="${esc(KH_HINT)}" onchange="khPage(${p.id}, 'content_focus', this)">${esc(p.content_focus || "")}</textarea></div>
      <div class="row">${khModeSel(p.plan_mode, true, `khPage(${p.id}, 'plan_mode', this)`)}
        <label>Múi giờ <select onchange="khPage(${p.id}, 'tz', this)">${pageTzOptions(p.tz)}</select></label></div>
      <div class="field" style="margin-top:8px"><label for="kh-l-${p.id}">AI tự ghi từ số liệu (bạn sửa hoặc xoá được)</label>
        <textarea id="kh-l-${p.id}" rows="${p.learned ? 4 : 2}" maxlength="4000" placeholder="Có từ 5 bài kèm số liệu trở lên thì AI bắt đầu ghi" onchange="khPage(${p.id}, 'learned', this)">${esc(p.learned || "")}</textarea></div></details>`;
  const lone = pagesCache.filter(p => !pageGroups.some(g => g.id === p.group_id));
  return pageGroups.map(g => { const mine = pagesCache.filter(p => p.group_id === g.id);
    return `<div class="card kh-grp" style="border-left:5px solid ${groupColor(g)}"><div class="row"><h3 style="margin:0">Nhóm ${esc(g.name)}</h3><span class="muted">${mine.length} Page</span><span style="flex:1"></span>
        ${khModeSel(g.plan_mode, false, `khGrp(${g.id}, 'plan_mode', this)`)}</div>
      <div class="field" style="margin-top:9px"><label for="kh-g-${g.id}">Sổ tay chung của nhóm</label>
        <textarea id="kh-g-${g.id}" rows="4" maxlength="4000" placeholder="${esc(KH_HINT)}" onchange="khGrp(${g.id}, 'notebook', this)">${esc(g.notebook || "")}</textarea></div>
      ${mine.map(page).join("")}</div>`; }).join("")
    + (lone.length ? `<div class="card kh-grp"><h3 style="margin:0 0 8px">${pageGroups.length ? "Page chưa vào nhóm" : "Các Page"}</h3>${lone.map(page).join("")}</div>` : "")
    + (pagesCache.length ? "" : `<div class="card empty2">Chưa có Page nào. Thêm Page ở tab Tổng quan trước.</div>`)
    + `<p class="muted">Muốn chia lại nhóm thì vào Tổng quan, bấm nút Nhóm ở cột Page. Sổ tay được gửi cho Gemini đọc, nên đừng viết mật khẩu hay token vào đây.</p>`;
}
function khSum(p) {
  const n = khNote(p).replace(/\s+/g, " ");
  return (n ? n.slice(0, 110) + (n.length > 110 ? "…" : "") : (khGroup(p).notebook || "").trim() ? "Dùng sổ tay nhóm" : "Chưa có sổ tay")
    + (p.plan_mode ? " · " + KH_MODES[p.plan_mode].split(",")[0] : "") + (p.tz ? " · " + tzLabel(p.tz) : "");
}
async function khPut(obj, key, el, url, body) {
  if (el.value === "auto" && key === "plan_mode" && !confirm("Mỗi ngày tool sẽ tự làm bài và video theo sổ tay mà không hỏi lại. Video tốn tiền thật. Bật chứ?")) { el.value = obj[key] || ""; return; }
  if (key === "tz" && !confirm("Bài đã hẹn giữ nguyên thời điểm đăng. Lịch mẫu của Page (vd 08:00) từ giờ hiểu theo múi giờ mới. Đổi chứ?")) { el.value = obj[key] || ""; return; }
  if (await act(() => api("PUT", url, body), "Đã lưu.")) obj[key] = el.value;
  else if (el.tagName === "SELECT") el.value = obj[key] || "";
}
async function khGrp(id, key, el) { await khPut(pageGroups.find(g => g.id === id), key, el, `/api/page-groups/${id}/notebook`, { [key]: el.value }); }
async function khPage(id, key, el) {
  const p = pageById(id);
  await khPut(p, key, el, "/api/pages/" + id, { [key]: el.value });
  const s = document.querySelector(`#kh-pg-${id} summary span`);
  if (s) s.textContent = khSum(p);
}
function khNoteOf(id) {
  khSet("notes");
  const d = $("kh-pg-" + id);
  if (d) { d.open = true; d.scrollIntoView({ block: "center" }); }
}
