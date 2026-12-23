"use strict";
// Phần giao diện ghép thêm: thanh icon, lịch Planner, Chờ duyệt, Tìm nội dung,
// Video, AI Agent, Báo cáo. Dùng chung $, api, esc, toast... khai báo trong index.html.

const svg = d => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const ICO = {
  home: svg('<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>'),
  agent: svg('<path d="M12 3l1.8 4.7L18.5 9.500l-4.7 1.800L12 16l-1.8-4.700L5.5 9.500l4.7-1.800z"/><path d="M18.5 15.500l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/>'),
  plan: svg('<path d="M8 4.500h8v3H8z"/><path d="M8 6H5.500v14.500h13V6H16"/><path d="M9 12l1.300 1.300L12.500 11M14.500 12.500H16M9 16.500h7"/>'),
  check: svg('<circle cx="12" cy="12" r="9"/><path d="M8 12.300l2.7 2.700L16 9.5"/>'),
  cal: svg('<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>'),
  find: svg('<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.500L21 21"/>'),
  video: svg('<rect x="3" y="6" width="13" height="12" rx="2.5"/><path d="M16 10.500l5-3v9l-5-3z"/>'),
  chart: svg('<path d="M4 20V11M10 20V5M16 20v-6M21 20H3"/>'),
  gear: svg('<circle cx="12" cy="12" r="3.2"/><path d="M19.4 13.500a7.5 7.5 0 0 0 0-3l2-1.5-2-3.4-2.3 1a7.5 7.5 0 0 0-2.6-1.500L14 2.500h-4l-.5 2.600a7.5 7.5 0 0 0-2.6 1.500l-2.3-1-2 3.4 2 1.500a7.5 7.5 0 0 0 0 3l-2 1.5 2 3.4 2.3-1a7.5 7.5 0 0 0 2.6 1.500l.5 2.600h4l.5-2.600a7.5 7.5 0 0 0 2.6-1.500l2.3 1 2-3.400z"/>'),
  log: svg('<path d="M6 3h9l4 4v14H6z"/><path d="M9.5 12h6M9.5 16h6"/>'),
  muse: svg('<path d="M12 3a9 9 0 1 0 0 18c1.5 0 2-1 1.6-2-.6-1.4.2-3 2-3H18a3 3 0 0 0 3-3c0-5.5-4-10-9-10z"/><circle cx="8" cy="10" r="1"/><circle cx="12.5" cy="7.5" r="1"/><circle cx="16.5" cy="10.5" r="1"/>'),
  text: svg('<path d="M5 6h14M5 11h14M5 16h9"/>'),
  photo: svg('<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><circle cx="9" cy="10" r="1.7"/><path d="M4 17l5-4 4 3 3-2.5 4.5 3.5"/>'),
  reel: svg('<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M10.5 9.500v5l4-2.500z" fill="currentColor"/>'),
  fb: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M13.5 21v-7.500h2.600l.5-3.200h-3.100V8.200c0-1 .4-1.7 1.8-1.700h1.500V3.700c-.7-.1-1.5-.2-2.3-.2-2.5 0-4.2 1.5-4.2 4.200v2.600H7.500v3.200h2.800V21z"/></svg>',
};

// ---------- Thanh icon ----------
const RAIL = [["dash", "home", "Tổng quan"], ["agent", "agent", "AI Agent"], ["plan", "plan", "Kế hoạch"], ["approve", "check", "Chờ duyệt"],
  ["sheet", "cal", "Lịch đăng"], ["find", "find", "Tìm bài"], ["video", "video", "Video"], ["report", "chart", "Báo cáo"],
  null, ["muse", "muse", "Muse"], ["logs", "log", "Nhật ký"], ["settings", "gear", "Cài đặt"]];
const EXTRA_VIEWS = ["agent", "plan", "approve", "find", "video", "report"];
let waitCount = 0;
function renderRail() {
  $("rail").innerHTML = RAIL.map(r => !r ? '<span class="rail-gap"></span>' :
    `<button class="${currentView === r[0] ? "active" : ""}" onclick="showView('${r[0]}')">${ICO[r[1]]}${r[2]}${
      ({ approve: waitCount, plan: planWait })[r[0]] ? `<span class="rail-n">${r[0] === "plan" ? planWait : waitCount}</span>` : ""}</button>`).join("");
}
function showExtra(view) {
  if (view === "agent") agOpen();
  if (view === "plan") khOpen();
  if (view === "approve") apLoad();
  if (view === "find") fdOpen();
  if (view === "video") vdOpen();
  if (view === "report") rpLoad();
}
async function refreshWait() {
  try {
    const n = (await api("GET", "/api/queue?status=pending")).items.filter(i => i.approval === "wait").length;
    const k = (await api("GET", "/api/plan/count")).wait;
    if (n !== waitCount || k !== planWait) { waitCount = n; planWait = k; renderRail(); }
  } catch (e) { /* tool đang mở lại */ }
}
// Vẽ lại đúng màn hình đang mở sau khi sửa 1 bài
function refreshCurrent() {
  refreshWait();
  if (currentView === "approve") return apLoad();
  if (currentView === "plan") return khLoad();
  if (currentView === "dash") return loadDashboard();
  if (currentView === "video") return vdLoad();
  return loadSheet();
}
const typing = view => { const a = document.activeElement; return a && $(view).contains(a) && ["INPUT", "TEXTAREA", "SELECT"].includes(a.tagName); };
async function act(fn, okMsg, btn) {      // chạy 1 việc, báo kết quả, khoá nút khi đang chạy
  if (btn) btn.disabled = true;
  try { const r = await fn(); if (okMsg) toast(typeof okMsg === "function" ? okMsg(r) : okMsg); return r || true; }
  catch (e) { toast(e.message, true); return null; }
  finally { if (btn) btn.disabled = false; }
}

// ---------- Trạng thái + ảnh của 1 bài ----------
function itState(it) {
  if (it.fbRow) return it.scheduled ? ["", "Hẹn trên Facebook"] : ["", ""];
  if (it.status === "error") return ["bad", "Lỗi"];
  if (it.status === "pending" && it.approval === "wait") return ["wait", "Chờ duyệt"];
  if (it.status === "pending" && it.approval === "ok") return ["work", "Sắp đăng"];
  if (it.status === "pending") return ["work", it.brief || !it.manual || it.ai_rewrite ? "Chờ AI viết" : "Đang chờ"];
  if (it.status === "processing") return ["work", "Đang làm"];
  return it.status === "scheduled" ? ["", "Đã hẹn"] : ["", ""];
}
const itTs = it => it.fbRow ? it.ts : (it.scheduled_ts || it.slot_ts || it.created_at);
const itText = it => (it.fbRow ? it.message : it.manual ? it.manual_caption : it.fb_caption) || it.video_title || "";
const itKind = it => it.video_file || (it.fbRow && /\/(reel|videos)\//.test(it.link || "")) ? "reel" : it.make_photo || it.picture ? "photo" : "text";
const itMovable = it => !it.fbRow && ["pending", "error"].includes(it.status) && it.slot_date && it.slot_time !== "now";
function itPic(it, feed) {
  const pic = it.picture || (feed && feed.picture);
  if (pic) return `<img loading="lazy" referrerpolicy="no-referrer" src="${esc(pic)}" alt="" onerror="this.closest('.pl-pic').remove()">`;
  if (it.fbRow) return "";
  if (it.video_file) return it.fb_post_id ? "" : `<video muted playsinline preload="metadata" src="/api/queue/${it.id}/video#t=0.5" onerror="this.closest('.pl-pic').remove()"></video>`;
  const own = it.has_ready_image || it.has_push_image ? "image" : it.has_composite ? "composite" : "";
  if (own) return `<img loading="lazy" src="/api/queue/${it.id}/${own}" alt="" onerror="this.closest('.pl-pic').remove()">`;
  if (!it.manual && it.video_id) return `<img loading="lazy" src="https://i.ytimg.com/vi/${esc(it.video_id)}/mqdefault.jpg" alt="" onerror="this.closest('.pl-pic').remove()">`;
  return "";
}

// ---------- Lịch kiểu Planner ----------
let pgTab = "plan", plMode = "week", plCursor = "", pgCreate = false, plFilter = "";
try { if (localStorage.getItem("pl-mode") === "month") plMode = "month"; } catch (e) { /* kệ */ }
const D7 = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];
const isoAdd = (iso, n) => new Date(Date.parse(iso + "T00:00:00Z") + n * 864e5).toISOString().slice(0, 10);
const isoDow = iso => new Date(iso + "T00:00:00Z").getUTCDay();
function plRange() {
  if (!plCursor) plCursor = sheetToday();
  if (plMode === "week") { const a = isoAdd(plCursor, -isoDow(plCursor)); return [a, isoAdd(a, 6)]; }
  const first = plCursor.slice(0, 8) + "01", a = isoAdd(first, -isoDow(first));
  const next = isoAdd(first, 32).slice(0, 8) + "01", last = isoAdd(next, -1);
  return [a, isoAdd(last, 6 - isoDow(last))];
}
// Đang ở tab Lịch: bảng + phần tải bài cũ từ Facebook chạy theo khoảng ngày đang xem
function plSyncRange() {
  if (pgTab !== "plan") return;
  const [a, b] = plRange();
  sheetPickDefault = false;
  if (sheetFrom !== a || sheetTo !== b) { sheetFrom = a; sheetTo = b; sheetDraft = null; fbNewFilter(); }
}
function plJump(iso) { if (pgTab === "plan") plCursor = iso; }
function pgSetTab(t) {
  pgTab = t;
  if (t === "list") sheetPickDefault = true;
  if (t !== "plan") pgCreate = false;
  loadSheet();
}
function plGo(n) {
  if (!n) plCursor = sheetToday();
  else if (plMode === "week") plCursor = isoAdd(plRange()[0], n * 7);
  else plCursor = (n > 0 ? isoAdd(plCursor.slice(0, 8) + "01", 32) : isoAdd(plCursor.slice(0, 8) + "01", -1)).slice(0, 8) + "01";
  plLoad();
}
function plSetMode(m) { plMode = m; try { localStorage.setItem("pl-mode", m); } catch (e) { /* kệ */ } plLoad(); }
// Đổi tuần/tháng: tải bài của khoảng mới rồi mới vẽ
async function plLoad() {
  const p = pageById(activePageId);
  if (p && await plFetch(p)) { plPaint(true); fbEnsure(p); }
}
async function plFetch(p, quiet) {         // quiet: lượt tự làm mới, tool đang mở lại thì đừng báo lỗi
  const [a, b] = plRange();
  let d;
  plSyncRange();
  try { d = await fetchSheet(p); } catch (e) { if (!quiet) toast(e.message, true); return false; }
  const now = plRange();                  // trong lúc chờ đã chuyển Page/tuần khác thì bỏ
  if (activePageId !== p.id || pgTab !== "plan" || now[0] !== a || now[1] !== b) return false;
  sheetData = d;
  return true;
}
function pgHeadHtml(p) {
  const t = (k, label) => `<button class="${pgTab === k ? "active" : ""}" onclick="pgSetTab('${k}')">${label}</button>`;
  return `<div class="pl-head"><div><h2>Lịch đăng</h2><p>Lên lịch, duyệt và quản lý bài của <b>${esc(p.name)}</b>. Giờ hiển thị là ${tzLabel()}.</p></div>
    <span class="grow"></span><div class="seg">${t("plan", "Lịch")}${t("list", "Danh sách")}${t("cfg", "Cấu hình Page")}</div>
    ${pgTab === "cfg" ? "" : `<button class="primary" style="padding:8px 16px" onclick="pgToggleCreate()">+ Tạo bài</button>`}</div>`;
}
function pgToggleCreate(on, iso) {
  pgCreate = on === undefined ? !pgCreate : on;
  $("pg-create").hidden = !pgCreate;
  if (!pgCreate) return;
  if (iso) {
    $("ai-when").value = "at"; $("ai-date").value = iso; aiWhen();
    ["mn-date", "add-date", "bulk-date"].forEach(i => { if ($(i)) $(i).value = iso; });
  }
  $("pg-create").scrollIntoView({ block: "nearest", behavior: "smooth" });
}
function plItems(p) {
  const f = fbFeeds[p.id + "|" + p.page_id], tail = x => String(x).split("_").pop(), feed = new Map();
  if (f) [...f.posts.values(), ...f.sched].forEach(x => {
    feed.set(tail(x.id), x);
    const m = /(?:\/videos\/|\/reel\/|\/posts\/|story_fbid=|fbid=)(\d+)/.exec(x.link || "");
    if (m) feed.set(m[1], x);
  });
  const score = st => st && st.reactions !== null && st.reactions !== undefined ? st.reactions + 2 * (st.comments || 0) + 3 * (st.shares || 0) : null;
  const rows = sheetData.items.concat(fbRows(p, sheetData.fbIds)).map(it => {
    const x = it.fbRow ? it : it.fb_post_id ? feed.get(tail(it.fb_post_id)) : null;
    const st = it.fbRow ? it : (statsCache.pageId === p.id && statsCache.items[it.id]) || x;
    const eng = score(st);
    return { it, feed: x, ts: itTs(it), st: eng === null ? null : st, eng };
  }).sort((a, b) => a.ts - b.ts);
  // Nổi bật: tương tác gấp đôi mức giữa của chính Page (cần từ 5 bài có số),
  // tính cả bài của tool nằm ngoài khoảng ngày đang tải
  const shown = new Set(sheetData.items.map(it => it.id));
  const rest = sheetData.fbIds.filter(r => !shown.has(r.id))
    .map(r => score((statsCache.pageId === p.id && statsCache.items[r.id]) || feed.get(tail(r.fb_post_id))));
  const eng = rows.map(r => r.eng).concat(rest).filter(v => v !== null).sort((a, b) => a - b);
  const mid = eng.length >= 5 ? eng[Math.floor(eng.length / 2)] : 0;
  rows.forEach(r => { r.hot = mid > 0 && r.eng >= mid * 2; r.day = sheetDayOf(new Date(r.ts * 1000)); });
  return rows.filter(r => !plFilter || (plFilter === "hot" ? r.hot : plFilter === "posted" ? !itState(r.it)[1] : itState(r.it)[0] === plFilter));
}
function plCard(r) {
  const { it } = r, [cls, label] = itState(it), pic = itPic(it, r.feed), kind = itKind(it);
  const open = it.fbRow ? `plOpenFb('${esc(it.id)}')` : `openPreview(${it.id})`;
  const n = r.st ? [["♥", r.st.reactions], ["💬", r.st.comments], ["↗", r.st.shares]].filter(x => x[1]).map(x => `${x[0]} ${fmtN(x[1])}`).join("  ") : "";
  return `<div class="pl-post ${cls} ${pic ? "" : "noimg"}" role="button" tabindex="0" ${itMovable(it) ? `draggable="true" data-id="${it.id}"` : ""}
      onclick="${open}" onkeydown="if (event.key === 'Enter' && event.target === this) ${open}" title="${esc(itText(it).slice(0, 300))}">
    <div class="pl-t">${ICO[kind]}<span>${fmtTime(r.ts)}</span></div>
    ${r.hot ? '<span class="pl-pill hot">Nổi bật</span>' : ""}${label ? `<span class="pl-pill">${label}</span>` : ""}
    ${pic ? `<div class="pl-pic">${pic}<i class="l">${ICO[kind]}</i><i class="r">${ICO.fb}</i></div>` : ""}
    <div class="pl-x">${esc(cls === "bad" ? it.error || itText(it) : itText(it) || "(bài không có chữ)")}</div>
    ${n ? `<div class="pl-n">${n}</div>` : ""}
    ${cls === "wait" ? `<button class="pl-act" onclick="event.stopPropagation(); itApprove(${it.id}, this)">Duyệt</button>` : ""}
    ${cls === "bad" ? `<button class="pl-act" onclick="event.stopPropagation(); retryItem(${it.id})">Thử lại</button>` : ""}
  </div>`;
}
function plPaint(force) {
  const box = $("pl-box"), p = pageById(activePageId);
  if (!box || !p || sheetData.pageId !== p.id || (!force && box.querySelector(".drag"))) return;
  const [a, b] = plRange(), today = sheetToday(), by = {};
  if (sheetData.from && (sheetData.from > a || sheetData.to < b)) return;   // bài của khoảng này đang tải
  plItems(p).forEach(r => (by[r.day] = by[r.day] || []).push(r));
  const cur = plMode === "week" ? isoAdd(a, 3) : plCursor, days = [];
  for (let d = a; d <= b; d = isoAdd(d, 1)) days.push(d);
  const seg = (m, l) => `<button class="${plMode === m ? "active" : ""}" onclick="plSetMode('${m}')">${l}</button>`;
  const opt = (v, l) => `<option value="${v}" ${plFilter === v ? "selected" : ""}>${l}</option>`;
  const html = `<div class="pl-bar"><div><div class="seg">${seg("week", "Tuần")}${seg("month", "Tháng")}</div>
      <button class="pl-nav" onclick="plGo(-1)" aria-label="Lùi">‹</button><button class="pl-nav" onclick="plGo(0)">Hôm nay</button>
      <button class="pl-nav" onclick="plGo(1)" aria-label="Tiến">›</button></div>
      <b>Tháng ${Number(cur.slice(5, 7))} năm ${cur.slice(0, 4)}</b>
      <div><select aria-label="Lọc bài" onchange="plFilter = this.value; plPaint(true)">${opt("", "Mọi bài")}${opt("wait", "Chờ duyệt")}${opt("work", "Đang làm")}${opt("posted", "Đã đăng")}${opt("hot", "Nổi bật")}${opt("bad", "Bị lỗi")}</select></div></div>
    <div class="pl-sync">${fbStatusHtml(p)}</div><div class="pl-scroll">` + (plMode === "week"
    ? `<div class="pl-week">${days.map(d => `<div class="pl-day ${d === today ? "today" : ""}" data-day="${d}">
        <div class="pl-dh">${D7[isoDow(d)]} <span class="n">${Number(d.slice(8))}</span>${d >= today ? `<button onclick="pgToggleCreate(true, '${d}')" title="Tạo bài ngày này">+</button>` : ""}</div>
        ${(by[d] || []).map(plCard).join("")}</div>`).join("")}</div>`
    : `<div class="pl-month">${D7.map(x => `<div class="pl-mh">${x}</div>`).join("")}${days.map(d => {
        const l = by[d] || [];
        return `<div class="pl-cell ${d === today ? "today" : ""} ${d.slice(0, 7) === plCursor.slice(0, 7) ? "" : "off"}" data-day="${d}"><span class="n">${Number(d.slice(8))}</span>
          ${l.slice(0, 4).map(r => `<button class="pl-mini ${itState(r.it)[0]}" ${itMovable(r.it) ? `draggable="true" data-id="${r.it.id}"` : ""}
            onclick="${r.it.fbRow ? `plOpenFb('${esc(r.it.id)}')` : `openPreview(${r.it.id})`}"><b>${fmtTime(r.ts)}</b><span>${esc(itText(r.it)) || "(không có chữ)"}</span></button>`).join("")}
          ${l.length > 4 ? `<button class="pl-mini" onclick="plCursor='${d}'; plSetMode('week')">+${l.length - 4} bài nữa</button>` : ""}</div>`;
      }).join("")}</div>`) + `</div><div class="pl-legend"><span style="--c:var(--ok-bg)">Đã hẹn / đã đăng</span><span style="--c:var(--wait-bg)">Chờ duyệt</span>
      <span style="--c:var(--work-bg)">Đang làm</span><span style="--c:var(--err-bg)">Bị lỗi</span><span class="hint2">Kéo thẻ sang ngày khác để đổi lịch (bài chưa lên Facebook)</span></div>`;
  if (box._html === html) return;       // không đổi gì thì khỏi vẽ lại (ảnh khỏi chớp)
  const sc = box.querySelector(".pl-scroll"), x = sc ? sc.scrollLeft : 0;
  box._html = html; box.innerHTML = html;
  if (x) box.querySelector(".pl-scroll").scrollLeft = x;
}
let plDragId = 0;
document.addEventListener("dragstart", e => {
  const c = e.target.closest && e.target.closest("#pl-box [data-id]");
  if (!c) return;
  plDragId = Number(c.dataset.id); c.classList.add("drag");
  e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", c.dataset.id);
});
document.addEventListener("dragend", () => {
  if (!plDragId) return;
  plDragId = 0;
  document.querySelectorAll("#pl-box .drag, #pl-box .over").forEach(x => x.classList.remove("drag", "over"));
});
document.addEventListener("dragover", e => {
  const d = plDragId && e.target.closest && e.target.closest("#pl-box [data-day]");
  if (!d) return;
  e.preventDefault();
  document.querySelectorAll("#pl-box .over").forEach(x => { if (x !== d) x.classList.remove("over"); });
  d.classList.add("over");
});
document.addEventListener("drop", async e => {
  const d = plDragId && e.target.closest && e.target.closest("#pl-box [data-day]");
  if (!d) return;
  e.preventDefault();
  const it = sheetData.items.find(x => x.id === plDragId), day = d.dataset.day;
  if (it && it.slot_date !== day) await itMove(it.id, day, it.slot_time);
});
async function plRefresh() {              // tự làm mới: chỉ vẽ lại lịch, không đụng form đang gõ
  const p = pageById(activePageId);
  if (!p || $("pv-modal")) return;
  if (await plFetch(p, true)) { plPaint(); ensureStats(p.id); fbEnsure(p); }
}
async function itMove(id, day, time, pageId) {
  const now = clockIn(pageTz(pageId || activePageId));
  if (`${day} ${time}` <= `${now.date} ${now.time}`) { toast(`${time} ngày ${day.split("-").reverse().join("/")} đã qua, chọn giờ khác.`, true); return; }
  if (await act(() => api("PUT", "/api/queue/" + id, { slot_date: day, slot_time: time }), `Đã chuyển sang ${time} ngày ${day.split("-").reverse().join("/")}.`)) refreshCurrent();
}
async function itApprove(id, btn) {
  if (await act(() => api("POST", `/api/queue/${id}/approve`), r => r.message, btn)) { closePreview(); refreshCurrent(); }
}
async function itReject(id, btn) {
  if (!confirm("Bỏ bài này? Bài sẽ bị xoá khỏi lịch.")) return;
  if (await act(() => api("POST", `/api/queue/${id}/reject`), r => r.message, btn)) { closePreview(); refreshCurrent(); }
}
function plOpenFb(id) {
  const p = pageById(activePageId), f = fbFeed(p), x = f.posts.get(id) || f.sched.find(v => v.id === id);
  if (!x) return;
  modal(`Bài trên Page · ${fmtDateTime(x.ts)}`, `<div class="pv-top">${x.picture ? `<div class="pv-media"><img referrerpolicy="no-referrer" src="${esc(x.picture)}" alt=""></div>` : ""}
    <div class="pv-info"><div style="white-space:pre-wrap; max-height:320px; overflow:auto">${esc(x.message || "(bài không có chữ)")}</div>
    <div class="muted">Cảm xúc ${fmtN(x.reactions)} · Bình luận ${fmtN(x.comments)} · Chia sẻ ${fmtN(x.shares)}</div></div></div>
    <div class="row">${linkBtn(x.link, "Mở trên Facebook")}<button class="danger" onclick="plDelFb('${esc(id)}', this)">Xoá trên Facebook</button></div>`);
}
async function plDelFb(id, btn) { await deleteFbPost(id, btn); if (!fbFeed(pageById(activePageId)).posts.has(id)) closePreview(); }
function modal(title, body) {
  closePreview();
  const box = document.createElement("div");
  box.id = "pv-modal";
  box.style.cssText = "position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:40;display:flex;align-items:flex-start;justify-content:center;overflow:auto;padding:24px 12px";
  box.innerHTML = `<div class="card" style="max-width:900px;width:100%"><div class="row"><h3 style="margin:0">${esc(title)}</h3><span style="flex:1"></span>
    <button onclick="closePreview()">Đóng</button></div>${body}</div>`;
  document.body.appendChild(box);
}
document.addEventListener("keydown", e => { if (e.key === "Escape" && $("pv-modal") && getComputedStyle($("collage-overlay")).display === "none") closePreview(); });
// Phần đầu cửa sổ Xem trước: ảnh/video, giờ đăng, các nút xử lý bài
function pvTopHtml(id, d) {
  const it = d.item, open = ["pending", "error"].includes(it.status), wait = it.status === "pending" && it.approval === "wait";
  const [, label] = itState(it), now = it.slot_time === "now" || !it.slot_date, tz = pageTz(it.page_id);
  const media = d.has_video && !it.fb_post_id ? `<video controls preload="metadata" src="/api/queue/${id}/video" onerror="this.parentNode.remove()"></video>`
    : d.has_image ? `<img src="/api/queue/${id}/image?t=${Date.now()}" alt="">`
    : it.has_composite ? `<img src="/api/queue/${id}/composite" alt="">` : "";
  return `<div class="pv-top">${media ? `<div class="pv-media">${media}</div>` : ""}<div class="pv-info">
    <div class="tagrow" style="margin:0"><span class="tag">${esc(it.page_name)}</span><span class="tag">${label || "Đã đăng"}</span>
      <span class="tag">${d.fb_only ? "Chỉ Facebook" : "WordPress + Facebook"}</span>${it.origin ? `<span class="tag">${{ plan: "Theo kế hoạch", agent: "AI Agent tạo", ai: "AI viết", scrape: "Từ bài cào", video: "Video Muse" }[it.origin] || ""}</span>` : ""}</div>
    ${it.error ? `<div class="err">${esc(it.error)}</div>` : ""}
    ${open ? `<div class="row"><b>Giờ đăng${tz === baseTz ? "" : ` (${tzLabel(tz)})`}</b><input type="date" id="pv-date" data-page="${it.page_id}" value="${esc(it.slot_date || clockIn(tz).date)}" ${now ? "disabled" : ""}>
      <input type="time" id="pv-time" value="${esc(now ? "08:00" : it.slot_time)}" ${now ? "disabled" : ""}>
      <label style="margin:0"><input type="checkbox" id="pv-now" ${now ? "checked" : ""} onchange="$('pv-date').disabled = $('pv-time').disabled = this.checked"> Đăng ngay</label>
      <button class="small" onclick="pvMove(${id})">Đổi giờ</button></div>`
      : `<div><b>${it.scheduled_ts ? fmtPage(it.scheduled_ts, it.page_id) : ""}</b></div>`}
    <div class="row">${linkBtn(it.fb_link, "Bài Facebook")}${linkBtn(it.wp_link, "Bài WordPress")}
      ${open && !d.has_video ? `<button class="small" onclick="pvDraw(${id})">Vẽ ảnh AI mới</button><button class="small" onclick="pvCollage(${id}, '${esc(it.video_id)}')">Ghép ảnh</button>` : ""}
      ${it.status === "error" ? `<button class="small" onclick="retryItem(${id}); closePreview()">Thử lại</button>` : ""}
      ${it.status !== "processing" && !wait ? `<button class="small danger" onclick="pvDelete(${id}, this)">Xoá bài</button>` : ""}</div>
    ${wait ? `<div class="row"><button class="primary" onclick="pvApprove(${id}, this)">Lưu và duyệt</button><button class="danger" onclick="itReject(${id}, this)">Bỏ bài</button>
      <span class="muted">Duyệt xong tool tự đăng ${d.fb_only ? "Facebook" : "WordPress, rồi Facebook và bình luận link"}.</span></div>` : ""}
  </div></div>`;
}
async function pvMove(id) {
  if (!$("pv-now").checked) return itMove(id, $("pv-date").value, $("pv-time").value, Number($("pv-date").dataset.page));
  if (await act(() => api("PUT", "/api/queue/" + id, { slot_date: "", slot_time: "now" }), "Bài sẽ đăng ngay khi tới lượt.")) refreshCurrent();
}
async function pvApprove(id, btn) { if (await savePreview(id, false)) await itApprove(id, btn); }
async function pvDraw(id) {
  const prompt = window.prompt("Mô tả ảnh muốn vẽ (để trống thì AI tự nghĩ theo bài):", "");
  if (prompt !== null) act(() => api("POST", `/api/queue/${id}/ai-image`, { prompt }), "Đang vẽ ở nền, xong ảnh tự gắn vào bài.");
}
async function pvCollage(id, videoId) {
  if (!await act(() => api("PUT", "/api/queue/" + id, { make_photo: true, image_mode: "composite" }))) return;
  closePreview(); openCollage(id, videoId);
}
async function pvDelete(id, btn) {
  const it = currentView === "sheet" && sheetData.items.find(x => x.id === id);
  if (it && it.fb_post_id) {              // đã lên Facebook: hỏi và xoá cả trên Page
    await deleteSheetItem(id, btn);
    if (!btn.disabled) return;
  } else if (!confirm("Xoá bài này khỏi tool? (Bài đã lên Facebook thì vẫn còn trên Page.)")
    || !await act(() => api("DELETE", "/api/queue/" + id), "Đã xoá.")) return;
  closePreview(); refreshCurrent();
}

// ---------- Tạo bài bằng AI (trong Lịch đăng) ----------
function aiFormHtml(p) {
  return `<details id="ai-details" class="addsec" name="addsec" style="--sc:#0a66ff" ontoggle="addSecToggle(this)" open>
    <summary><span class="chev">▶</span><span class="ttl">AI viết bài theo yêu cầu</span><span class="hint">nói chủ đề, AI viết bài + vẽ ảnh, bạn duyệt rồi mới đăng</span></summary>
    <div class="addsec-body">
      <div class="field"><label>Yêu cầu</label><textarea id="ai-req" rows="3" placeholder="vd: 5 mẹo giữ rau tươi cả tuần, giọng gần gũi, kết bằng 1 câu hỏi"></textarea></div>
      <div class="field"><label>Tư liệu để AI dựa vào (không bắt buộc)</label><textarea id="ai-src" rows="3"></textarea></div>
      <div class="row"><label><input type="checkbox" id="ai-wp" ${p.make_wp === 0 ? "" : "checked"}> Làm bài WordPress, gắn link vào bình luận</label>
        <label><input type="checkbox" id="ai-img" checked onchange="aiImg()"> AI vẽ ảnh</label>
        <label>Bài WordPress dài <input type="number" id="ai-words" value="700" min="150" max="3000" step="50" style="width:80px"> từ</label></div>
      <div class="field" id="ai-imgbox" style="margin-top:8px"><label>Prompt vẽ ảnh (để trống thì AI tự nghĩ theo bài)</label><textarea id="ai-imgp" rows="2" placeholder="vd: giỏ rau tươi trên bàn gỗ, nắng sớm, chụp cận cảnh"></textarea></div>
      <div class="row" style="margin-top:8px"><select id="ai-when" onchange="aiWhen()"><option value="auto">Khung giờ trống kế tiếp</option><option value="at">Chọn ngày giờ</option><option value="now">Đăng ngay khi duyệt</option></select>
        <span id="ai-at" hidden><input type="date" id="ai-date" value="${usNow ? usNow.date : ""}"> <input type="time" id="ai-time" value="08:00"></span>
        <button class="primary" onclick="aiCreate(this)">Tạo bài</button></div>
    </div></details>`;
}
function aiWhen() { $("ai-at").hidden = $("ai-when").value !== "at"; }
function aiImg() { $("ai-imgbox").hidden = !$("ai-img").checked; }
const AI_IDS = ["ai-req", "ai-src", "ai-imgp", "ai-words", "ai-when", "ai-date", "ai-time"];
function aiSnap() { return $("ai-req") ? { page: sheetPageId, v: AI_IDS.map(i => $(i).value), wp: $("ai-wp").checked, img: $("ai-img").checked, open: $("ai-details").open } : null; }
function aiRestore(s, pageId) {
  if (!s || s.page !== pageId) return;
  AI_IDS.forEach((i, n) => { $(i).value = s.v[n]; });
  $("ai-wp").checked = s.wp; $("ai-img").checked = s.img; $("ai-details").open = s.open; aiWhen(); aiImg();
}
async function aiCreate(btn) {
  const when = $("ai-when").value;
  const r = await act(() => api("POST", "/api/queue/ai", { page_id: activePageId, request: $("ai-req").value, source: $("ai-src").value,
    make_wp: $("ai-wp").checked, image: $("ai-img").checked ? "ai" : "none", image_prompt: $("ai-imgp").value, words: $("ai-words").value,
    slot_time: when === "at" ? $("ai-time").value : when, slot_date: when === "at" ? $("ai-date").value : "" }),
    d => `Đã xếp ${d.slot_time === "now" ? "đăng ngay" : d.slot_time + " ngày " + d.slot_date.split("-").reverse().join("/")}. AI đang viết.`, btn);
  if (!r) return;
  $("ai-req").value = $("ai-src").value = $("ai-imgp").value = "";
  plJump(r.slot_date || sheetToday()); pgCreate = false; loadSheet();
}

// ---------- Chọn nhiều Page ----------
const picked = {};
function pagePicker(key) {
  const on = picked[key] = picked[key] || new Set();
  return `<div class="row" style="margin-bottom:5px"><b>Page nhận bài</b><button class="small" onclick="ppAll('${key}', 1)">Chọn hết</button><button class="small" onclick="ppAll('${key}', 0)">Bỏ hết</button>
    ${pageGroups.map(g => `<button class="small" onclick="ppGroup('${key}', ${g.id})">${esc(g.name)}</button>`).join("")}</div>
    <div class="pp" id="pp-${key}">${pagesCache.map(p => `<label><input type="checkbox" value="${p.id}" ${on.has(p.id) ? "checked" : ""}
      onchange="ppSet('${key}', ${p.id}, this.checked)">${esc(p.name)}</label>`).join("") || '<span class="muted">Chưa có Page nào.</span>'}</div>`;
}
function ppSet(key, id, on) { on ? picked[key].add(id) : picked[key].delete(id); }
function ppSync(key) { document.querySelectorAll(`#pp-${key} input`).forEach(i => { i.checked = picked[key].has(Number(i.value)); }); }
function ppAll(key, on) { picked[key] = new Set(on ? pagesCache.map(p => p.id) : []); ppSync(key); }
function ppGroup(key, gid) { pagesCache.filter(p => p.group_id === gid).forEach(p => picked[key].add(p.id)); ppSync(key); }
const wpSelect = id => `<select id="${id}"><option value="">Bài WordPress: theo từng Page</option><option value="1">Có bài WordPress</option><option value="0">Chỉ Facebook</option></select>`;
const wpValue = id => $(id).value === "" ? null : $(id).value === "1";

// ---------- Chờ duyệt ----------
let apItems = [];
const apPick = new Set();
async function apLoad() {
  try { apItems = (await api("GET", "/api/queue?status=pending")).items.filter(i => i.approval === "wait"); }
  catch (e) { toast(e.message, true); return; }
  waitCount = apItems.length; renderRail();
  [...apPick].forEach(id => { if (!apItems.some(i => i.id === id)) apPick.delete(id); });
  const html = `<div class="vh"><h2>Chờ duyệt</h2><span class="grow"></span>
    ${apItems.length ? `<button onclick="apAll()">${apPick.size === apItems.length ? "Bỏ chọn" : "Chọn hết"}</button>
      <button class="primary" id="ap-go" onclick="apApprove(this)" ${apPick.size ? "" : "disabled"}>Duyệt ${apPick.size || ""} bài đã chọn</button>` : ""}
    <p>Bài AI làm xong dừng ở đây. Duyệt xong tool mới đăng WordPress rồi Facebook.</p></div>
    ${apItems.length ? `<div class="ap-grid">${apItems.map(it => {
      const pic = itPic(it, null);
      return `<div class="ap"><div class="row"><label style="margin:0"><input type="checkbox" ${apPick.has(it.id) ? "checked" : ""} onchange="apToggle(${it.id}, this.checked)"> <b>${esc(it.page_name)}</b></label>
        <span style="flex:1"></span><span class="muted">${it.slot_date ? fmtPage(it.slot_ts, it.page_id) : "đăng ngay"}</span></div>
        ${pic ? `<div class="pl-pic">${pic}<i class="l">${ICO[itKind(it)]}</i><i class="r">${ICO.fb}</i></div>` : ""}
        <div class="txt">${esc(itText(it))}</div><div class="muted">${it.fb_only ? "Chỉ Facebook" : "WordPress: " + esc(it.video_title || "")}</div>
        <div class="row"><button class="primary" onclick="itApprove(${it.id}, this)">Duyệt</button><button onclick="openPreview(${it.id})">Xem, sửa</button>
        <button class="danger" onclick="itReject(${it.id}, this)">Bỏ</button></div></div>`;
    }).join("")}</div>` : `<div class="card empty2">Không có bài nào chờ duyệt.</div>`}`;
  const box = $("view-approve");
  if (box._html !== html) { box._html = html; box.innerHTML = html; }
}
function apToggle(id, on) { on ? apPick.add(id) : apPick.delete(id); apLoad(); }
function apAll() { const all = apPick.size === apItems.length; apPick.clear(); if (!all) apItems.forEach(i => apPick.add(i.id)); apLoad(); }
async function apApprove(btn) {
  const r = await act(() => api("POST", "/api/queue/approve", { ids: [...apPick] }), d => `Đã duyệt ${d.done} bài.` + (d.errors.length ? " " + d.errors[0] : ""), btn);
  if (r) { apPick.clear(); apLoad(); }
}

// ---------- Tìm bài: cào bài viết / Reel ----------
let fdWhat = "posts", fdData = { items: [], sources: [], total: 0 }, fdVias = null, fdTimer = null, fdShown = 100;
const fdPick = new Set(), fdF = { src: "", q: "", min: "", unused: true };
async function fdOpen() {
  const s = await act(() => api("GET", "/api/scrape/vias"));
  if (!s) return;
  fdVias = s;
  $("view-find").innerHTML = `<div class="vh"><h2>Tìm bài</h2><div class="seg"><button data-w="posts" onclick="fdSet('posts')">Bài viết</button><button data-w="reels" onclick="fdSet('reels')">Reel</button></div>
      <p>Cào Page khác để tìm bài đang nổi, rồi cho AI viết thành bài mới hoặc Muse làm thành video mới.</p></div>
    <div class="card"><div class="field"><label>Link Page Facebook, mỗi dòng 1 link</label><textarea id="fd-links" rows="3" placeholder="https://www.facebook.com/tenpage"></textarea></div>
      <div class="row"><label>Tối đa <input type="number" id="fd-count" value="50" min="1" max="1000" style="width:80px"> <span id="fd-unit">bài</span> mỗi Page</label>
        <label><input type="checkbox" id="fd-headless" ${s.settings.scrape_headless === "1" ? "checked" : ""} onchange="fdSave('scrape_headless', this.checked ? '1' : '0')"> Chạy ẩn (không hiện cửa sổ trình duyệt)</label>
        <button class="primary" id="fd-go" onclick="fdStart(this)">Bắt đầu cào</button><button id="fd-stop" onclick="act(() => api('POST', '/api/scrape/stop'), 'Đang dừng...')" hidden>Dừng</button></div>
      <div id="fd-status" class="muted" style="margin-top:7px"></div>
      <details style="margin-top:8px" id="fd-vias"><summary><b>Đăng nhập Facebook để cào</b> <span class="muted" id="fd-vsum"></span></summary><div id="fd-vbox" style="margin-top:8px"></div></details></div>
    <div class="card"><div class="row" id="fd-filter"></div><div class="tb-wrap" id="fd-list" style="margin-top:8px"></div>
      <div class="stick" id="fd-use" hidden></div></div>`;
  fdViaPaint(); fdSet(fdWhat);
}
function fdSave(k, v) { return act(() => api("PUT", "/api/settings", { [k]: v }), "Đã lưu."); }
function fdSet(w) {
  fdWhat = w; fdPick.clear(); fdShown = 100; fdF.src = "";
  document.querySelectorAll("#view-find [data-w]").forEach(b => b.classList.toggle("active", b.dataset.w === w));
  $("fd-unit").textContent = w === "posts" ? "bài" : "Reel";
  fdUsePaint(); fdLoad(); fdPoll();
}
async function fdLoad() {
  const d = await act(() => api("GET", "/api/scrape/" + fdWhat));
  if (!d || !$("fd-list")) return;
  fdData = d; fdFilterPaint(); fdPaint();
}
async function fdPoll() {
  clearTimeout(fdTimer);
  if (currentView !== "find" || !$("fd-status")) return;
  let running = false;
  try {
    const { status: s } = await api("GET", "/api/scrape/status");
    if (!$("fd-status")) return;
    running = s.running;
    $("fd-status").textContent = (s.running ? "⏳ " : "") + (s.message || "") + (s.error ? " ❌ " + s.error : "");
    $("fd-go").disabled = s.running; $("fd-stop").hidden = !s.running;
    if (fdPoll.was && !running) { fdLoad(); fdViaLoad(); }
    fdPoll.was = running;
  } catch (e) { /* kệ */ }
  fdTimer = setTimeout(fdPoll, running ? 2000 : 8000);
}
async function fdStart(btn) {
  const r = await act(() => api("POST", "/api/scrape/start", { what: fdWhat, links: $("fd-links").value, count: $("fd-count").value }),
    d => `Đang cào ${d.slugs.length} Page.` + (d.bad.length ? ` Bỏ ${d.bad.length} dòng không phải link Page.` : ""), btn);
  if (r) { fdPoll.was = true; fdPoll(); }
}
const fdId = r => String(fdWhat === "posts" ? r.post_id : r.reel_id);
function fdRows() {
  const q = fdF.q.toLowerCase(), min = parseFloat(fdF.min) || 0;
  return fdData.items.filter(r => (!fdF.src || r.page_slug === fdF.src) && (!fdF.unused || !r.used) && (!min || (r.score || 0) >= min) && (!q || r.caption.toLowerCase().includes(q)))
    .sort((a, b) => (b.score || 0) - (a.score || 0));
}
function fdFilterPaint() {
  $("fd-filter").innerHTML = `<select onchange="fdF.src = this.value; fdPaint()"><option value="">Mọi nguồn (${fdData.total})</option>${fdData.sources.map(s => `<option value="${esc(s.slug)}" ${fdF.src === s.slug ? "selected" : ""}>${esc(s.name)} (${s.n})</option>`).join("")}</select>
    <input type="text" placeholder="Tìm trong nội dung..." value="${esc(fdF.q)}" style="flex:1; min-width:150px; width:auto" oninput="fdF.q = this.value; fdPaint()">
    <label title="Gấp mấy lần mức thường của chính Page nguồn">Nổi từ <input type="number" min="0" step="0.5" value="${esc(fdF.min)}" style="width:64px" oninput="fdF.min = this.value; fdPaint()"> lần</label>
    <label><input type="checkbox" ${fdF.unused ? "checked" : ""} onchange="fdF.unused = this.checked; fdPaint()"> Ẩn bài đã dùng</label>
    <button class="small danger" onclick="fdClear()">Xoá danh sách</button>`;
}
function fdPaint() {
  const rows = fdRows(), show = rows.slice(0, fdShown), reel = fdWhat === "reels";
  $("fd-list").innerHTML = !rows.length ? `<div class="empty2">${fdData.total ? "Không có bài nào khớp bộ lọc." : "Chưa cào gì. Dán link Page ở trên rồi bấm Bắt đầu cào."}</div>` :
    `<table class="tb"><thead><tr><th><input type="checkbox" aria-label="Chọn hết" ${show.every(r => fdPick.has(fdId(r))) ? "checked" : ""} onchange="fdPickAll(this.checked)"></th><th class="num">Độ nổi</th><th>Nội dung</th><th>Nguồn</th><th class="num">${reel ? "Lượt xem" : "Tương tác"}</th><th>Ngày</th></tr></thead><tbody>
    ${show.map(r => `<tr><td><input type="checkbox" aria-label="Chọn" ${fdPick.has(fdId(r)) ? "checked" : ""} onchange="fdToggle('${esc(fdId(r))}', this.checked)"></td>
      <td class="num"><b>${r.score ? "×" + r.score : "—"}</b></td><td style="min-width:260px"><div class="clip">${esc(r.caption) || '<span class="muted">(không có chữ)</span>'}</div><a href="${esc(r.url)}" target="_blank" rel="noopener">Xem bài gốc</a>${r.used ? ' <span class="tag">đã dùng</span>' : ""}</td>
      <td>${esc(r.page_name || r.page_slug)}</td><td class="num">${reel ? fmtN(r.views) : `♥ ${fmtN(r.likes)}<br>💬 ${fmtN(r.comments)}<br>↗ ${fmtN(r.shares)}`}</td>
      <td>${r.created_time ? new Date(r.created_time * 1000).toLocaleDateString("vi-VN") : ""}</td></tr>`).join("")}</tbody></table>
    ${rows.length > fdShown ? `<div style="text-align:center; padding:10px"><button onclick="fdShown += 200; fdPaint()">Hiện thêm (còn ${rows.length - fdShown})</button></div>` : ""}`;
}
function fdToggle(id, on) { on ? fdPick.add(id) : fdPick.delete(id); fdUsePaint(); }
function fdPickAll(on) { fdRows().slice(0, fdShown).forEach(r => on ? fdPick.add(fdId(r)) : fdPick.delete(fdId(r))); fdPaint(); fdUsePaint(); }
function fdUsePaint() {
  const box = $("fd-use"), n = fdPick.size;
  box.hidden = !n;
  if (!n) { box.innerHTML = ""; return; }
  if (box.dataset.w !== fdWhat || !box.innerHTML) {
    box.dataset.w = fdWhat;
    delete box.dataset.vo;
    box.innerHTML = pagePicker("fd") + (fdWhat === "posts" ? `<div class="field" style="margin-top:8px"><label>Dặn thêm cho AI (không bắt buộc)</label><textarea id="fu-req" rows="2" placeholder="vd: viết giọng hài hước, thêm 1 câu hỏi ở cuối"></textarea></div>
        <div class="row">${wpSelect("fu-wp")}<label><input type="checkbox" id="fu-img" checked> AI vẽ ảnh</label>`
      : `<div class="field" style="margin-top:8px"><label>Prompt: yêu cầu thêm cho video (không bắt buộc)</label><textarea id="fu-req" rows="2"></textarea></div>
        <div class="row">${voHtml("fu")}${wpSelect("fu-wp")}`)
      + `<label><input type="checkbox" id="fu-every"> Page nào cũng nhận mọi bài</label><button class="primary" id="fu-go" onclick="fdUse(this)"></button></div>
        <div class="muted" style="margin-top:4px">Không tick thì chia lần lượt cho các Page. Mỗi bài tự vào khung giờ trống kế tiếp và dừng ở Chờ duyệt.</div>` + (fdWhat === "posts" ? "" : '<div class="muted" id="fu-price" aria-live="polite"></div>');
  }
  if (fdWhat === "reels" && !box.dataset.vo) { box.dataset.vo = 1; voLoad("fu"); }
  $("fu-go").textContent = fdWhat === "posts" ? `Viết lại ${n} bài` : `Làm ${n} video`;
}
async function fdUse(btn) {
  const page_ids = [...picked.fd];
  if (!page_ids.length) { toast("Chọn ít nhất 1 Page nhận bài.", true); return; }
  const common = { page_ids, every_page: $("fu-every").checked, make_wp: wpValue("fu-wp") };
  const r = fdWhat === "posts"
    ? await act(() => api("POST", "/api/scrape/use", { ...common, ids: [...fdPick], request: $("fu-req").value, image: $("fu-img").checked ? "ai" : "none" }),
        d => `Đã tạo ${d.created.length} bài, AI đang viết.` + (d.skipped.length ? ` Bỏ ${d.skipped.length}.` : ""), btn)
    : await act(() => api("POST", "/api/videos", { ...common, links: fdData.items.filter(x => fdPick.has(fdId(x))).map(x => x.url), ...voValue("fu"), prompt: $("fu-req").value }),
        d => `Đã xếp ${d.ids.length} video, tool làm ở nền (xem tab Video).` + (d.skipped.length ? " Bỏ: " + d.skipped[0] : ""), btn);
  if (r) { fdPick.clear(); fdUsePaint(); fdLoad(); }
}
async function fdClear() {
  const name = fdF.src ? "của nguồn này" : "đã cào";
  if (!confirm(`Xoá mọi ${fdWhat === "posts" ? "bài" : "Reel"} ${name} khỏi danh sách?`)) return;
  if (await act(() => api("POST", "/api/scrape/clear", { what: fdWhat, slug: fdF.src }), "Đã xoá.")) { fdF.src = ""; fdPick.clear(); fdUsePaint(); fdLoad(); }
}
async function fdViaLoad() { try { fdVias = await api("GET", "/api/scrape/vias"); fdViaPaint(); } catch (e) { /* kệ */ } }
function fdViaPaint() {
  const box = $("fd-vbox"), s = fdVias;
  if (!box || !s || box.contains(document.activeElement) && document.activeElement.tagName === "TEXTAREA") return;
  $("fd-vsum").textContent = `profile chính: ${s.main_ready ? "đã có phiên" : "chưa đăng nhập"}${s.vias.length ? ` · ${s.vias.length} via` : ""}`;
  if (!s.main_ready && !s.vias.length) $("fd-vias").open = true;
  const btns = id => `<button class="small" onclick="fdLogin(${id})">Đăng nhập trên cửa sổ</button><button class="small" onclick="fdCookie(${id})">Dán cookie</button>`;
  box.innerHTML = `<table class="tb"><thead><tr><th>Dùng</th><th>Tài khoản</th><th>Trạng thái</th><th>Proxy</th><th></th></tr></thead><tbody>
    <tr><td><input type="checkbox" aria-label="Dùng profile chính" ${s.settings.scrape_use_main === "1" ? "checked" : ""} onchange="fdSave('scrape_use_main', this.checked ? '1' : '0')"></td><td><b>Profile chính</b></td>
      <td>${s.main_ready ? "đã có phiên" : "chưa đăng nhập"}${s.main ? ` · gia hạn: ${esc(s.main.result)}` : ""}</td><td>${s.has_proxy ? "có" : "đi thẳng"}</td>
      <td>${btns(0)} <button class="small" onclick="fdProxy()">Proxy</button> <button class="small danger" onclick="fdLogout()">Đăng xuất</button></td></tr>
    ${s.vias.map(v => `<tr><td><input type="checkbox" aria-label="Dùng via" ${v.enabled ? "checked" : ""} onchange="act(() => api('PUT', '/api/scrape/vias/${v.id}', { enabled: this.checked }))"></td><td>${esc(v.name)}</td>
      <td>${esc(v.status)}${v.keepalive ? ` · gia hạn: ${esc(v.keepalive.result)}` : ""}</td><td>${v.has_proxy ? "có" : "đi thẳng"}</td><td>${btns(v.id)} <button class="small danger" onclick="fdViaDel(${v.id})">Xoá</button></td></tr>`).join("")}</tbody></table>
    <div class="row" style="margin-top:8px"><input type="text" id="via-name" placeholder="Tên via" style="width:150px"><input type="text" id="via-proxy" class="mono" placeholder="Proxy host:port:user:pass (không bắt buộc)" style="flex:1; min-width:220px">
      <button onclick="fdViaAdd()">+ Thêm via</button><label>Cào cùng lúc <input type="number" min="1" max="10" value="${esc(s.settings.scrape_concurrent)}" style="width:60px" onchange="fdSave('scrape_concurrent', this.value)"> luồng</label></div>
    <div class="muted" style="margin-top:5px">Nên dùng nick phụ. Phiên đăng nhập và cookie chỉ nằm trên máy này. Tool tự gia hạn phiên mỗi ngày.</div>`;
}
async function fdLogin(id) { if (await act(() => api("POST", "/api/scrape/login", { via_id: id }), "Cửa sổ trình duyệt đang mở, hãy đăng nhập trên đó.")) { fdPoll.was = true; fdPoll(); } }
function fdCookie(id) {
  modal("Dán cookie Facebook", `<div class="field" style="margin-top:10px"><label>Cookie (dạng c_user=...; xs=... hoặc JSON). Chỉ lưu trong profile trình duyệt trên máy này.</label><textarea id="ck-text" rows="6" class="mono"></textarea></div>
    <button class="primary" onclick="fdCookieGo(${id}, this)">Nạp cookie</button>`);
}
async function fdCookieGo(id, btn) { if (await act(() => api("POST", "/api/scrape/cookie", { via_id: id, cookie: $("ck-text").value }), "Đang nạp cookie...", btn)) { closePreview(); fdPoll.was = true; fdPoll(); } }
async function fdProxy() {
  const v = window.prompt("Proxy cho profile chính (host:port:user:pass). Để trống là đi thẳng:", "");
  if (v !== null && await fdSave("scrape_proxy", v.trim())) fdViaLoad();
}
async function fdLogout() { if (confirm("Đăng xuất profile chính? Phiên và cookie sẽ bị xoá khỏi máy này.") && await act(() => api("POST", "/api/scrape/logout"), "Đã đăng xuất.")) fdViaLoad(); }
async function fdViaAdd() { if (await act(() => api("POST", "/api/scrape/vias", { name: $("via-name").value, proxy: $("via-proxy").value }), "Đã thêm via.")) fdViaLoad(); }
async function fdViaDel(id) { if (confirm("Xoá via này cùng phiên đăng nhập của nó?") && await act(() => api("DELETE", "/api/scrape/vias/" + id), "Đã xoá.")) fdViaLoad(); }

// ---------- Video ----------
let vdTimer = null;
const vnd = n => Number(n).toLocaleString("vi-VN") + "đ";
const voOpts = (list, on) => list.map(x => Array.isArray(x) ? x : [x, x]).map(([v, t]) => `<option value="${esc(v)}" ${String(v) === String(on) ? "selected" : ""}>${esc(t)}</option>`).join("");
// Cụm chọn nơi làm + mô hình + số giây + độ nét + khung hình. k: "vn" tab Video, "fu" Reel đã cào,
// "s" Cài đặt. Giây, nét, khung chỉ hiện những gì mô hình đang chọn có (máy chủ trả về).
const VO_S = { by: "s-video_provider", md: "s-video_model", sec: "s-video_seconds", res: "s-video_resolution", asp: "s-video_aspect" };
const voEl = (k, x) => $(k === "s" ? VO_S[x] || "s-" + x : `${k}-${x}`);
const VO_TEXT = { sec: v => v + " giây", res: v => v === "gốc" ? "Nét gốc" : v, asp: v => ({ "9:16": "Dọc 9:16", "16:9": "Ngang 16:9", "1:1": "Vuông 1:1", auto: "Như video gốc" }[v] || v) };
const VO_LABEL = { sec: "Thời lượng", res: "Độ nét", asp: "Khung hình" };
const voWant = {};      // lựa chọn của người dùng, giữ lại khi đổi qua đổi lại mô hình
const voBy = k => `<select id="${k === "s" ? VO_S.by : k + "-by"}" aria-label="Làm bằng" onchange="voFill('${k}')"><option value="aigiare">Làm bằng aigiare</option><option value="muse">Làm bằng acc Muse</option></select>`;
const voModel = (k, v = "") => `<input type="hidden" id="${k === "s" ? VO_S.md : k + "-md"}" value="${esc(v)}"><button type="button" class="md-btn" id="${k}-mdb" onclick="voPick('${k}')">Chọn mô hình</button>`;
const voPicks = k => ["sec", "res", "asp"].map(x => `<select id="${k === "s" ? VO_S[x] : `${k}-${x}`}" aria-label="${VO_LABEL[x]}" onchange="voWant['${k}'].${x} = this.value; voFill('${k}')"></select>`).join("");
const voHtml = k => voBy(k) + voModel(k) + voPicks(k);
function voStart(k, s) {
  voEl(k, "by").value = s.video_provider; voEl(k, "md").value = s.video_model;
  const wish = $(k === "vn" ? "vn-prompt" : "fu-req");
  if (k !== "s" && wish && s.video_prompt) wish.placeholder = "Để trống thì dùng prompt chung: " + s.video_prompt;
  voWant[k] = { sec: s.video_seconds, res: s.video_resolution, asp: s.video_aspect };
  for (const x in VO_TEXT) voEl(k, x).innerHTML = voOpts([[voWant[k][x], VO_TEXT[x](voWant[k][x])]]);     // hiện mức đã lưu trong lúc chờ web trả lời
  return voFill(k);
}
async function voLoad(k) {
  try { const d = await api("GET", "/api/settings"); if (voEl(k, "by")) await voStart(k, d.settings); }
  catch (e) { toast(e.message, true); }
}
const voAsk = k => ({ seconds: voWant[k].sec, resolution: voWant[k].res, aspect: voWant[k].asp, ...(k === "fu" ? { kind: "reel" } : {}) });
async function voFill(k) {
  const by = voEl(k, "by"), box = voEl(k, "price"), btn = $(k + "-mdb"), paid = by.value === "aigiare";
  btn.hidden = !paid;
  if ($(k + "-mdf")) $(k + "-mdf").hidden = !paid;
  const ask = new URLSearchParams({ ...voAsk(k), provider: by.value, model: voEl(k, "md").value, snap: 1 }).toString();
  box.dataset.ask = ask; box.textContent = paid ? "Đang xem giá..." : "";
  let q;
  try { q = await api("GET", "/api/videos/quote?" + ask); } catch (e) { q = { error: e.message }; }
  if (voEl(k, "by") !== by || box.dataset.ask !== ask) return;      // đã đổi lựa chọn khác
  if (q.error) { btn.textContent = voEl(k, "md").value; box.innerHTML = `<span class="err">${esc(q.error)}</span>`; return; }
  if (paid) btn.textContent = q.name;
  for (const [x, list, now] of [["sec", q.choices.seconds, q.seconds], ["res", q.choices.resolutions, q.resolution], ["asp", q.choices.aspects, q.aspect]]) {
    const el = voEl(k, x);
    el.hidden = !list.length;       // mô hình tự quyết, không có gì để chọn
    el.innerHTML = list.length ? voOpts(list.map(v => [v, VO_TEXT[x](v)]), now) : voOpts([voWant[k][x]]);
  }
  if (!paid) return;
  const byText = new Map();       // các việc cùng giá thì gộp 1 dòng
  for (const [kind, t] of k === "fu" ? [["reel", ""]] : [["reel", "làm lại Reel"], ["youtube", "từ link YouTube"], ["words", "từ lời mô tả"]]) {
    const line = q.choices.kinds.includes(kind) ? voLine(q[kind]) : "mô hình này không làm được";
    byText.set(line, [...(byText.get(line) || []), t]);
  }
  box.innerHTML = (q.down ? '<span class="err">Mô hình này đang bảo trì, hãy chọn mô hình khác.</span> ' : "")
    + [...byText].map(([line, t]) => byText.size === 1 ? line : `${t.join(", ").replace(/^./, c => c.toUpperCase())}: ${line}`).join(". ") + ".";
}
const voValue = k => {
  const on = x => voEl(k, x).hidden ? {} : { [{ sec: "seconds", res: "resolution", asp: "aspect" }[x]]: voEl(k, x).value };
  return { provider: voEl(k, "by").value, ...on("sec"), ...on("res"), ...on("asp"), ...(voEl(k, "by").value === "aigiare" ? { model: voEl(k, "md").value } : {}) };
};
const voEta = s => !s ? "" : s < 90 ? ", chờ khoảng 1 phút" : `, chờ khoảng ${Math.round(s / 60)} phút`;
const voLine = q => q.error ? `<span class="err">${esc(q.error)}</span>` : `<b>${q.price == null ? "giá báo lúc gửi" : vnd(q.price) + "/video"}</b>${voEta(q.eta)}`;
function voPick(k) { mdOpen({ type: "video", now: voEl(k, "md").value, ask: voAsk(k), pick: id => { voEl(k, "md").value = id; voFill(k); } }); }

// ---------- Bảng chọn mô hình aigiare ----------
let mdCtx = null, mdRows = [];
async function mdOpen(ctx) {
  mdCtx = ctx; mdRows = null;
  modal(ctx.type === "image" ? "Chọn mô hình ảnh" : "Chọn mô hình video", `<div class="row" style="margin:10px 0"><input type="text" id="md-q" placeholder="Tìm theo tên, hoặc dán mã mô hình" aria-label="Tìm mô hình" style="flex:1; min-width:200px; width:auto" oninput="mdPaint()">
      <label><input type="checkbox" id="md-down" onchange="mdPaint()"> Hiện cả mô hình đang bảo trì</label></div>
    <div class="muted" id="md-note" aria-live="polite">Đang tải danh sách từ aigiare...</div><div class="md-list" id="md-list"></div>`);
  $("md-q").focus();
  let d;
  try { d = await api("GET", "/api/aigiare/models?" + new URLSearchParams({ ...ctx.ask, type: ctx.type })); } catch (e) { d = { items: [], error: e.message }; }
  if (mdCtx !== ctx || !$("md-list")) return;
  mdRows = d.items.sort((a, b) => (a.price == null) - (b.price == null) || a.price - b.price || a.name.localeCompare(b.name));
  mdCtx.error = d.error;
  mdPaint();
}
const mdSpan = l => l.length > 4 && l[l.length - 1] - l[0] === l.length - 1 ? `${l[0]} đến ${l[l.length - 1]} giây` : l.join(", ") + " giây";
function mdAbout(m) {
  if (mdCtx.type === "image") return [m.levels.map(x => x.label + (x.price == null ? "" : " " + vnd(x.price))).join(", "), m.draw && m.edit ? "" : m.draw ? "chỉ vẽ mới" : "chỉ sửa ảnh có sẵn"];
  return [m.seconds.length ? mdSpan(m.seconds) : "", m.resolutions.map(VO_TEXT.res).join(", "), m.aspects.filter(a => a !== "auto").slice(0, 5).join(", "),
    !m.kinds.includes("reel") ? "không làm lại Reel được" : !m.kinds.includes("youtube") ? "chỉ làm lại Reel" : !m.kinds.includes("words") ? "cần link Reel hoặc YouTube" : ""];
}
function mdAt(m) {      // giá đang tính cho mức nào, chỉ ghi khi khác mức đang chọn
  const a = m.at, w = mdCtx.ask; if (!a) return "";
  return [a.seconds && String(a.seconds) !== String(w.seconds) ? a.seconds + " giây" : "", a.resolution !== w.resolution ? VO_TEXT.res(a.resolution) : ""].filter(Boolean).join(", ");
}
function mdPaint() {
  if (!mdRows) return;
  const q = $("md-q").value.trim(), words = q.toLowerCase().split(/\s+/).filter(Boolean), all = $("md-down").checked;
  const rows = mdRows.filter(m => (all || !m.down || m.id === mdCtx.now) && words.every(w => `${m.id} ${m.name} ${m.group}`.toLowerCase().includes(w)));
  const own = /^[\w.:\/-]{3,100}$/.test(q) && !mdRows.some(m => m.id === q);
  $("md-note").innerHTML = mdCtx.error ? `<span class="err">Chưa tải được danh sách: ${esc(mdCtx.error)}.</span> Vẫn dán mã mô hình vào ô trên được.`
    : `${rows.length} mô hình, rẻ nhất trước. ${mdCtx.type === "image" ? "Giá cho 1 ảnh." : `Giá cho 1 video ${esc(mdCtx.ask.seconds)} giây, ${esc(VO_TEXT.res(mdCtx.ask.resolution))}, không có mức đó thì lấy mức gần nhất.`}`;
  $("md-list").innerHTML = (own ? `<button type="button" class="md-row" onclick="mdOwn(this)"><span><b>Dùng mã "${esc(q)}"</b><span class="muted">Mô hình không thấy trong danh sách, tool sẽ hỏi aigiare</span></span></button>` : "")
    + rows.map(m => { const at = mdAt(m); return `<button type="button" class="md-row ${m.id === mdCtx.now ? "on" : ""}" data-id="${esc(m.id)}" onclick="mdTake(this.dataset.id)"><span><b>${esc(m.name)}</b>${m.down ? ' <span class="tag">đang bảo trì</span>' : ""}<span class="muted">${esc(mdAbout(m).filter(Boolean).join(" · "))}</span><span class="muted mono">${esc(m.id)}</span></span>
      <span class="md-price">${m.price == null ? '<span class="muted">giá báo lúc gửi</span>' : `<b>${vnd(m.price)}</b>`}${at && m.price != null ? `<span class="muted">${esc(at)}</span>` : ""}</span></button>`; }).join("");
}
function mdTake(id) { const pick = mdCtx.pick; mdCtx = null; closePreview(); pick(id); }
async function mdOwn(btn) {
  const id = $("md-q").value.trim();
  const d = await act(() => api("GET", "/api/aigiare/models?" + new URLSearchParams({ type: mdCtx.type, id })), "", btn);
  if (d && d.items.length) mdTake(id); else if (d) toast(d.error, true);
}
const VD_STATE = { waiting: "Đang chờ", making: "Đang làm", done: "Xong", error: "Lỗi" };
async function vdOpen() {
  const s = await act(() => api("GET", "/api/settings"));
  if (!s) return;
  $("view-video").innerHTML = `<div class="vh"><h2>Video</h2><p>Dán link Reel/video Facebook hoặc YouTube, tool làm thành video mới rồi tự xếp vào lịch và chờ bạn duyệt. Link YouTube: bài WordPress viết story theo prompt của Page và transcript, caption cắt từ story.</p></div>
    <div class="card"><div class="field"><label>Link video, mỗi dòng 1 link. Làm bằng aigiare thì có thể bỏ trống và mô tả video ở ô dưới</label><textarea id="vn-links" rows="4" placeholder="https://www.facebook.com/reel/..."></textarea></div>
      ${pagePicker("vd")}<div class="muted" style="margin:4px 0 8px">Không chọn Page nào thì chỉ làm video, xong tự đưa vào lịch sau.</div>
      <div class="field"><label>Prompt: yêu cầu thêm, hoặc mô tả video khi không có link</label><textarea id="vn-prompt" rows="3" placeholder="vd: đổi con mèo thành con chó, bối cảnh bãi biển lúc hoàng hôn"></textarea></div>
      <div class="row">${voHtml("vn")}${wpSelect("vn-wp")}
        <label><input type="checkbox" id="vn-every"> Page nào cũng nhận mọi video</label>
        <label>Làm cùng lúc <input type="number" min="1" max="10" value="${esc(s.settings.video_parallel)}" style="width:60px" onchange="fdSave('video_parallel', this.value)"></label>
        <button class="primary" onclick="vdAdd(this)">Làm video</button></div><div class="muted" id="vn-price" style="margin-top:6px" aria-live="polite"></div></div>
    <div class="card" id="vn-acc"></div><div class="card"><div class="tb-wrap" id="vn-list"></div></div>`;
  voLoad("vn"); vdLoad();
}
async function vdAdd(btn) {
  const r = await act(() => api("POST", "/api/videos", { links: $("vn-links").value, page_ids: [...picked.vd], every_page: $("vn-every").checked, ...voValue("vn"),
    prompt: $("vn-prompt").value, make_wp: wpValue("vn-wp") }), d => `Đã thêm ${d.ids.length} video.` + (d.skipped.length ? " Bỏ: " + d.skipped[0] : ""), btn);
  if (r) { $("vn-links").value = ""; vdLoad(); }
}
async function vdLoad() {
  clearTimeout(vdTimer);
  if (currentView !== "video" || !$("vn-list")) return;
  try {
    const [d, a, w] = await Promise.all([api("GET", "/api/videos"), api("GET", "/api/videos/accounts"), api("GET", "/api/videos/wallet")]);
    if (!$("vn-list")) return;
    const rest = a.accounts.filter(x => x.rest_until), free = a.accounts.filter(x => x.enabled && x.ok !== false && !x.rest_until);
    $("vn-acc").innerHTML = `<div style="margin-bottom:6px"><b>Ví aigiare:</b> ${!w.ready ? "chưa có key" : w.error ? `<span class="err">${esc(w.error)}</span>` : w.credits == null ? "đang xem..." : vnd(w.credits)}${w.ready ? `. Hôm nay đã dùng ${vnd(w.spent)} / ${vnd(w.limit)}` : ""}
        <button class="small" onclick="showView('settings')">${w.ready ? "Đổi hạn mức" : "Điền key"}</button></div>
      <b>Tài khoản Muse:</b> ${a.running ? (a.error ? `<span class="err">${esc(a.error)}</span>` : `${free.length} dùng được / ${a.accounts.length}${rest.length ? `, ${rest.length} đang nghỉ` : ""}`) : "muse2api chưa chạy, tự bật khi có video cần làm"}
      ${rest.length ? `<button class="small" onclick="act(() => api('POST', '/api/videos/accounts/wake', {}), 'Đã cho dùng lại.').then(vdLoad)">Cho dùng lại hết</button>` : ""} <button class="small" onclick="showView('muse')">Quản lý tài khoản</button>
      ${rest.map(x => `<div class="muted">${esc(x.label)}: ${esc(x.note)}</div>`).join("")}`;
    if (!$("vn-list").contains(document.activeElement) || document.activeElement.tagName !== "SELECT") $("vn-list").innerHTML = !d.items.length ? '<div class="empty2">Chưa có video nào.</div>' :
      `<table class="tb"><thead><tr><th>#</th><th>Video</th><th>Page</th><th>Trạng thái</th><th></th></tr></thead><tbody>${d.items.map(v => `<tr><td>${v.id}</td>
        <td style="min-width:200px"><div class="clip">${esc(v.title || (v.kind === "text" ? v.prompt : (v.kind === "reel" ? "Reel" : "YouTube") + " " + v.source_id.slice(0, 60)))}</div>${v.url ? `<a href="${esc(v.url)}" target="_blank" rel="noopener">Video gốc</a> ` : ""}<span class="muted">${v.seconds} giây, ${v.provider === "aigiare" ? `${esc(v.resolution)}, ` : ""}${v.aspect === "auto" ? "như video gốc" : esc(v.aspect)}${v.provider === "aigiare" ? `, ${esc(v.model || "aigiare")}${v.cost ? ", " + vnd(v.cost) : ""}` : ", acc Muse"}</span></td>
        <td>${esc(v.page_name || "chưa chọn")}</td><td><b>${VD_STATE[v.state]}</b> ${v.state === "waiting" || v.state === "making" ? `<span class="muted">${esc(v.step.replace(/^Đang chờ: /, ""))}</span>` : ""}${v.state === "making" ? `<div class="bar"><div style="width:${v.progress}%"></div></div>` : ""}${v.error ? `<div class="err">${esc(v.error)}</div>` : ""}</td>
        <td><div class="row">${v.has_file ? `<button class="small" onclick="vdPlay(${v.id})">Xem</button>` : ""}${v.queue_id ? `<button class="small" onclick="openPreview(${v.queue_id})">Mở bài #${v.queue_id}</button>` : ""}
          ${v.state === "done" && v.has_file && !v.queue_id ? `<select aria-label="Đưa vào lịch của Page" onchange="vdSchedule(${v.id}, this.value)"><option value="">Đưa vào lịch...</option>${pagesCache.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select>` : ""}
          ${v.can_switch ? `<button class="small" onclick="vdModel(${v.id})">Đổi mô hình</button>` : ""}${v.state !== "making" ? `<button class="small" onclick="vdRedo(${v.id}, ${v.provider === "aigiare" && !v.can_resume ? 1 : 0})">Làm lại</button>` : ""}<button class="small danger" onclick="vdDel(${v.id}, ${v.provider === "aigiare" && v.state === "making" ? 1 : 0})">Xoá</button></div></td></tr>`).join("")}</tbody></table>`;
  } catch (e) { /* tool đang mở lại */ }
  vdTimer = setTimeout(vdLoad, 6000);
}
function vdPlay(id) { modal("Video #" + id, `<div style="text-align:center; margin-top:10px"><video controls autoplay style="max-width:100%; max-height:70vh" src="/api/videos/${id}/file"></video></div>`); }
async function vdSchedule(id, page) { if (page) { await act(() => api("POST", `/api/videos/${id}/schedule`, { page_id: Number(page) }), r => r.message); document.activeElement.blur(); vdLoad(); } }
async function vdRedo(id, pay) { if ((!pay || confirm("Làm lại là đặt đơn mới, tốn thêm tiền ở aigiare. Tiếp tục?")) && await act(() => api("POST", `/api/videos/${id}/redo`, {}), r => r.message)) vdLoad(); }
async function vdModel(id) {
  const v = (await api("GET", "/api/videos")).items.find(x => x.id === id);
  if (v) mdOpen({ type: "video", now: v.model_id, ask: { seconds: v.seconds, resolution: v.resolution, aspect: v.aspect, kind: v.kind === "reel" ? "reel" : "" },
    pick: async model => { if (await act(() => api("POST", `/api/videos/${id}/model`, { model }), r => r.message)) vdLoad(); } });
}
async function vdDel(id, paid) { if (confirm(paid ? "Video đang làm dở. Đơn đã chạy thì tiền không lấy lại được. Vẫn xoá?" : "Xoá video này? Bài đã xếp lịch vẫn giữ.") && await act(() => api("DELETE", "/api/videos/" + id), "Đã xoá.")) vdLoad(); }

// ---------- AI Agent ----------
let agTimer = null, agLast = -1, agState = null;
const AG_TIPS = ["Hôm nay có gì cần duyệt?", "Lên kế hoạch ngày mai cho mọi Page theo sổ tay", "Page nào tuần này tốt nhất, vì sao?", "Các bài đang lỗi vì sao, sửa giúp tôi"];
async function agOpen() {
  $("view-agent").innerHTML = `<div class="ag-chat" ondragover="agDrag(event, true)" ondragleave="agDrag(event, false)" ondrop="agDrop(event)"><div class="ag-log" id="ag-log" aria-live="polite"></div>
      <div class="ag-tips">${AG_TIPS.map(t => `<button class="small" onclick="agTip(this)">${esc(t)}</button>`).join("")}</div>
      <div class="ag-files" id="ag-files" hidden></div>
      <div class="ag-in"><button class="ag-clip" title="Gửi ảnh, video hoặc file chữ (có thể kéo thả vào đây, hoặc dán bằng Ctrl+V)" aria-label="Gửi file" onclick="$('ag-pick').click()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.4 11.1 12.3 20.3a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5"/></svg></button>
        <input type="file" id="ag-pick" multiple hidden accept="${AG_ACCEPT}" onchange="agPick(this.files); this.value = ''">
        <textarea id="ag-text" rows="1" placeholder="Giao việc cho AI, gửi kèm được ảnh, video, file chữ..." onpaste="if (event.clipboardData.files.length) { event.preventDefault(); agPick(event.clipboardData.files); }" oninput="agGrow(this)" onkeydown="if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); agSend(); }"></textarea>
        <button class="primary" id="ag-send" style="padding:11px 20px" onclick="agSend()">Gửi</button></div></div><div class="ag-side" id="ag-side"></div>`;
  agLast = -1;
  agChips(); await agLoad(true); agPoll(); $("ag-text").focus();
}
function agTip(b) { $("ag-text").value = b.textContent; agGrow($("ag-text")); $("ag-text").focus(); }
function agGrow(t) { t.style.height = "auto"; t.style.height = Math.min(180, t.scrollHeight + 2) + "px"; }
const agFmt = t => esc(t).replace(/https?:\/\/[^\s<]+/g, u => `<a href="${u}" target="_blank" rel="noopener">${u}</a>`);
async function agLoad(side) {
  let d;
  try { d = await api("GET", "/api/agent"); } catch (e) { toast(e.message, true); return; }
  agState = d;
  if (!$("ag-log")) return;
  const box = $("ag-log");
  box.innerHTML = (d.messages.length ? d.messages.map(m => `<div class="ag-m ${m.role === "user" ? "me" : ""}">${agMedia(m.files)}${agFmt(m.content)}<time>${new Date(m.ts * 1000).toLocaleString("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" })}</time></div>`).join("")
    : `<div class="empty2">${d.has_key ? "Nhắn việc bạn muốn làm, gửi kèm ảnh hay video cũng được. AI tự gọi chức năng của tool, bài làm ra dừng ở Chờ duyệt." : "Điền Gemini API key ở khung bên phải để bắt đầu."}</div>`) + '<div class="ag-steps" id="ag-steps"></div>';
  agLast = d.messages.length ? d.messages[d.messages.length - 1].id : 0;
  agLive(d.live); box.scrollTop = box.scrollHeight;
  if (side) agSide(d);
}
function agLive(l) {
  if (!$("ag-steps")) return;
  $("ag-steps").textContent = l.busy ? "⏳ Đang làm" + (l.steps.length ? ": " + l.steps.slice(-6).map(s => s.replace(/_/g, " ")).join(" → ") : "...") : "";
  $("ag-send").disabled = l.busy;
}
async function agPoll() {
  clearTimeout(agTimer);
  if (currentView !== "agent" || !$("ag-log")) return;
  let busy = false;
  try {
    const d = await api("GET", "/api/agent/live");
    busy = d.live.busy;
    if (d.last_id !== agLast) await agLoad(!busy && !typing("view-agent")); else agLive(d.live);
  } catch (e) { /* kệ */ }
  agTimer = setTimeout(agPoll, busy ? 1200 : 4000);
}
async function agSend() {
  const t = $("ag-text"), message = t.value.trim();
  if (!message && !agFiles.length || $("ag-send").disabled) return;
  if (agFiles.some(f => !f.id)) { toast("Đợi tải file lên xong rồi gửi.", true); return; }
  $("ag-send").disabled = true;
  try { await api("POST", "/api/agent/chat", { message, file_ids: agFiles.map(f => f.id) }); t.value = ""; agFiles = []; agChips(); agGrow(t); setTimeout(agPoll, 300); }
  catch (e) { toast(e.message, true); $("ag-send").disabled = false; }
}
// File gửi kèm: tải lên ngay khi chọn, bấm Gửi thì chỉ gửi mã file
let agFiles = [];           // {id, name, kind, note} đã tải xong; đang tải thì có x (request) và up (%)
const AG_ACCEPT = ".jpg,.jpeg,.png,.webp,.gif,.bmp,.mp4,.mov,.m4v,.mkv,.avi,.webm,.txt,.md,.csv,.docx";
function agPick(list) {
  for (const file of list) {
    if (agFiles.length >= 10) { toast("Mỗi tin gửi tối đa 10 file.", true); break; }
    const x = new XMLHttpRequest(), f = { name: file.name || "anh.png", x, up: 0 };
    const fail = why => { agFiles = agFiles.filter(o => o !== f); agChips(); toast(`${f.name}: ${why}`, true); };
    agFiles.push(f);
    x.open("POST", "/api/agent/files");
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.setRequestHeader("X-File-Name", encodeURIComponent(f.name));
    x.upload.onprogress = e => { f.up = Math.floor(e.loaded / e.total * 100); agChips(); };
    x.onerror = () => fail("tải lên không được, tool còn mở không?");
    x.onload = () => {
      let d = {};
      try { d = JSON.parse(x.responseText); } catch (e) { /* báo lỗi ở dưới */ }
      if (!d.ok) return fail(d.error || "HTTP " + x.status);
      Object.assign(f, d.file, { x: null }); agChips();
    };
    x.send(file);
  }
  agChips();
  if ($("ag-text")) $("ag-text").focus();
}
function agChips() {
  const box = $("ag-files");
  if (!box) return;
  box.hidden = !agFiles.length;
  box.innerHTML = agFiles.map((f, i) => `<div class="ag-chip">${f.kind === "image" ? `<img src="/api/agent/files/${f.id}" alt="">` : `<span class="ag-ext">${esc(f.name.split(".").pop().slice(0, 5))}</span>`}
    <span class="ag-name" title="${esc(f.name)}">${esc(f.name)}</span><span class="muted">${f.id ? esc(f.note) : f.up < 100 ? f.up + "%" : "đang xử lý"}</span>
    <button title="Bỏ file này" aria-label="Bỏ ${esc(f.name)}" onclick="agUnpick(${i})">✕</button></div>`).join("");
}
function agUnpick(i) {
  const [f] = agFiles.splice(i, 1);
  if (f.x) f.x.abort(); else api("DELETE", "/api/agent/files/" + f.id).catch(() => {});
  agChips();
}
function agDrag(e, on) {
  if (![...e.dataTransfer.types].includes("Files")) return;
  e.preventDefault(); e.currentTarget.classList.toggle("drop", on);
}
function agDrop(e) { agDrag(e, false); if (e.dataTransfer.files.length) agPick(e.dataTransfer.files); }
function agMedia(files) {
  if (!files || !files.length) return "";
  return `<div class="ag-media">${files.map(f => !f ? '<span class="ag-gone">File đã xoá</span>'
    : f.kind === "image" ? `<img src="/api/agent/files/${f.id}" loading="lazy" alt="${esc(f.name)}" title="#${f.id} ${esc(f.name)}" onclick="agView(${f.id}, this.alt)">`
    : f.kind === "video" ? `<video src="/api/agent/files/${f.id}" controls preload="metadata" title="#${f.id} ${esc(f.name)}"></video>`
    : `<a href="/api/agent/files/${f.id}" target="_blank" rel="noopener">📄 ${esc(f.name)}</a>`).join("")}</div>`;
}
function agView(id, name) { modal(`#${id} ${name}`, `<div style="text-align:center; margin-top:10px"><img src="/api/agent/files/${id}" alt="" style="max-width:100%; max-height:75vh"></div>`); }
function agSide(d) {
  const dn = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"];
  const when = s => s.every_hours ? `mỗi ${s.every_hours} giờ` : s.once_date ? `${s.at_time} ngày ${s.once_date}` : `${s.at_time} ${s.days ? s.days.split(",").map(x => dn[x]).join(", ") : "mỗi ngày"}`;
  $("ag-side").innerHTML = `<div class="card"><h3>Gemini</h3>
      <div class="field"><label>API key ${d.has_key ? "(đã lưu, gõ để đổi)" : ""}</label><input type="password" id="ag-key" autocomplete="off" placeholder="${d.has_key ? "••••••••" : "AIza..."}"></div>
      <div class="field"><label>Model</label><input type="text" id="ag-model" value="${esc(d.model)}"></div>
      <div class="row"><button class="primary" onclick="agSave(this, true)">Lưu và thử</button><a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener">Lấy key</a></div>
      <div class="field" style="margin-top:10px"><label><input type="checkbox" id="ag-on" ${d.enabled ? "checked" : ""} onchange="agSave()"> Tự kiểm tra và làm việc mỗi <input type="number" id="ag-hours" min="0.5" max="168" step="0.5" value="${esc(d.interval_hours)}" style="width:62px" onchange="agSave()"> giờ</label>
        <div class="muted">Lượt tự chạy chỉ được tạo bài, không được duyệt, xoá hay đổi cài đặt.</div></div>
      <div class="muted">Telegram: ${d.telegram ? "đã nối, nhắn cho bot như chat ở đây" : "chưa nối, điền ở Cài đặt"}</div></div>
    <div class="card"><h3>Lệnh hẹn giờ</h3>${d.schedules.map(s => `<div style="margin-bottom:8px"><label style="margin:0"><input type="checkbox" ${s.enabled ? "checked" : ""} onchange="agSched({ id: ${s.id}, enabled: this.checked })"> <b>${esc(when(s))}</b></label>
        <button class="small danger" style="float:right" onclick="agSched({ id: ${s.id}, delete: true })">Xoá</button><div>${esc(s.command)}</div>${s.last_result ? `<div class="muted clip">Lần trước: ${esc(s.last_result)}</div>` : ""}</div>`).join("") || '<div class="muted">Chưa có. Nhắn vd: "8h sáng mỗi ngày báo cáo cho tôi".</div>'}</div>
    <div class="card"><h3>Lệnh đã học</h3>${d.commands.map(c => `<details><summary><b>${esc(c.name)}</b> <span class="muted">${esc(c.description)}</span></summary><div style="white-space:pre-wrap; margin:5px 0">${esc(c.steps)}</div><button class="small danger" data-n="${esc(c.name)}" onclick="agForget(this.dataset.n)">Quên lệnh này</button></details>`).join("") || '<div class="muted">Chưa có. Nhắn vd: "học lệnh sáng thứ hai: ...".</div>'}</div>
    <div class="card"><h3>Ghi nhớ dài hạn</h3><textarea id="ag-mem" rows="8">${esc(d.memory)}</textarea><div class="row" style="margin-top:6px"><button onclick="act(() => api('PUT', '/api/agent/memory', { content: $('ag-mem').value }), 'Đã lưu ghi nhớ.', this)">Lưu ghi nhớ</button>
      <button class="danger" onclick="agClear()">Xoá hội thoại</button></div></div>
    <div class="muted" style="padding:0 4px 10px">Nội dung chat được gửi tới Google. Token, cookie, mật khẩu, key và proxy đang lưu trong tool luôn bị che trước khi gửi. Ảnh và file chữ bạn gửi kèm cũng được gửi tới Google, video thì không. Tool không che được chữ trong ảnh, nên đừng gửi ảnh chụp có mật khẩu hay token.</div>`;
}
async function agSave(btn, test) {
  if (await act(() => api("PUT", "/api/agent/config", { gemini_key: $("ag-key").value, model: $("ag-model").value, enabled: $("ag-on").checked, interval_hours: $("ag-hours").value, test: !!test }),
    test ? "Key dùng được, đã lưu." : "Đã lưu.", btn) && test) agLoad(true);
}
async function agSched(body) { if (body.delete && !confirm("Xoá lệnh hẹn giờ này?")) return; await act(() => api("POST", "/api/agent/schedule", body), "Đã lưu."); agLoad(true); }
async function agForget(name) { if (confirm(`Quên lệnh "${name}"?`) && await act(() => api("POST", "/api/agent/command", { name, delete: true }), "Đã quên.")) agLoad(true); }
async function agClear() { if (confirm("Xoá toàn bộ hội thoại? Ghi nhớ dài hạn vẫn giữ.") && await act(() => api("POST", "/api/agent/clear"), "Đã xoá.")) agLoad(true); }

// ---------- Báo cáo ----------
let rpDays = 7;
async function rpLoad() {
  const d = await act(() => api("GET", "/api/reports?days=" + rpDays));
  if (!d || currentView !== "report") return;
  const r = d.report, t = r.total, kind = { text: "Chữ", photo: "Ảnh", video: "Video" };
  $("view-report").innerHTML = `<div class="vh"><h2>Báo cáo</h2><div class="seg">${[[1, "24 giờ"], [7, "7 ngày"], [30, "30 ngày"]].map(([n, l]) => `<button class="${rpDays === n ? "active" : ""}" onclick="rpDays = ${n}; rpLoad()">${l}</button>`).join("")}</div>
      <span class="grow"></span><button onclick="rpRefresh(this)">Lấy số liệu mới từ Facebook</button><button onclick="act(() => api('POST', '/api/reports/send', {}), 'Đã gửi Telegram.', this)">Gửi Telegram ngay</button>
      <p>Số bài tính các bài tool này đăng. Lượt xem và tương tác lấy từ Facebook ở lần cập nhật gần nhất.</p></div>
    <div class="kpis">${[["posted", "Đã đăng"], ["scheduled", "Đã hẹn giờ"], ["waiting", "Chờ duyệt"], ["working", "Đang làm"], ["error", "Bị lỗi"]].map(([k, l]) => `<div class="kpi"><b>${t[k]}</b><span>${l}</span></div>`).join("")}</div>
    <div class="card"><h3>Theo Page</h3><div class="tb-wrap"><table class="tb"><thead><tr><th>Page</th><th class="num">Đã đăng</th><th class="num">Chữ / Ảnh / Video</th><th class="num">Kèm WordPress</th><th class="num">Đã hẹn</th><th class="num">Chờ duyệt</th><th class="num">Lỗi</th><th class="num">Theo dõi</th><th class="num">Xem 28 ngày</th><th class="num">Tương tác 28 ngày</th></tr></thead><tbody>
      ${r.pages.map(p => { const s = p.stats || {}; return `<tr><td><a href="#" onclick="showView('sheet', ${p.page_id}); return false">${esc(p.name)}</a>${p.token_status === "error" ? ' <span class="tag tag-warn">token hỏng</span>' : ""}</td><td class="num"><b>${p.posted}</b></td>
        <td class="num">${p.kinds.text} / ${p.kinds.photo} / ${p.kinds.video}</td><td class="num">${p.with_wp}</td><td class="num">${p.scheduled}</td><td class="num">${p.waiting}</td><td class="num">${p.error}</td><td class="num">${fmtN(s.followers)}</td><td class="num">${fmtN(s.views28)}</td><td class="num">${fmtN(s.engage28)}</td></tr>`; }).join("") || '<tr><td colspan="10" class="empty2">Chưa có Page nào.</td></tr>'}</tbody></table></div></div>
    <div class="card"><h3>Bài tốt nhất</h3>${r.top.length ? `<div class="tb-wrap"><table class="tb"><thead><tr><th>Bài</th><th>Page</th><th>Loại</th><th>Ngày</th><th class="num">Lượt xem</th><th class="num">Cảm xúc</th><th class="num">Bình luận</th><th class="num">Chia sẻ</th></tr></thead><tbody>${r.top.map(x => `<tr><td style="min-width:220px"><a href="${esc(x.link)}" target="_blank" rel="noopener">${esc(x.title)}</a></td><td>${esc(x.page)}</td><td>${kind[x.kind]}</td><td>${new Date(x.ts * 1000).toLocaleDateString("vi-VN")}</td>
      <td class="num">${fmtN(x.views)}</td><td class="num">${fmtN(x.reactions)}</td><td class="num">${fmtN(x.comments)}</td><td class="num">${fmtN(x.shares)}</td></tr>`).join("")}</tbody></table></div>` : '<div class="empty2">Chưa có số liệu. Bấm "Lấy số liệu mới từ Facebook", đợi ít phút rồi mở lại.</div>'}</div>
    ${r.errors.length ? `<div class="card"><h3>Bài lỗi</h3>${r.errors.map(e => `<div class="row" style="padding:6px 0; border-top:1px solid var(--line)"><div style="flex:1; min-width:220px"><b>${esc(e.page)}</b> · ${esc(e.title)}<div class="err">${esc(e.error)}</div></div><button class="small" onclick="openPreview(${e.item_id})">Mở</button></div>`).join("")}</div>` : ""}`;
}
async function rpRefresh(btn) {
  btn.disabled = true;
  for (const p of pagesCache) { try { await api("POST", `/api/pages/${p.id}/stats`, {}); } catch (e) { /* Page lỗi token */ } }
  toast("Đang lấy số liệu ở nền, đợi ít phút rồi mở lại Báo cáo."); btn.disabled = false;
}

// ---------- Cài đặt: AI viết bài, Telegram, duyệt ----------
const PROV = [["gemini", "Gemini", "gemini_key", "gemini_model", "Dùng chung key với AI Agent. Lấy ở aistudio.google.com"],
  ["openai", "OpenAI (ChatGPT)", "openai_key", "openai_model", "Lấy ở platform.openai.com"],
  ["anthropic", "Claude (Anthropic)", "anthropic_key", "anthropic_model", "Lấy ở console.anthropic.com"],
  ["deepseek", "DeepSeek", "deepseek_key", "deepseek_model", "Lấy ở platform.deepseek.com"],
  ["custom", "API khác", "custom_key", "custom_model", "Dịch vụ nào theo chuẩn OpenAI cũng được: OpenRouter, Groq, xAI, relay riêng...", "custom_base_url"],
  ["sub2api", "Sub2API", "sub2api_key", "sub2api_model", "Claude qua relay", "sub2api_base_url"],
  ["muse_spark", "Muse Spark (Meta)", "muse_api_key", "muse_spark_model", "Key ở dev.meta.ai, dùng chung với ảnh Muse API"],
  ["muse2api", "Tài khoản Muse", null, null, "Không cần key, dùng tài khoản ở tab Muse"]];
const PROV_IDS = PROV.flatMap(p => [p[2], p[3], p[5]]).filter(Boolean);
function provHtml() {
  return PROV.map(([id, name, key, model, note, url]) => `<div class="prov" data-prov="${id}"><label><input type="radio" name="prov" value="${id}" onchange="provPick()"> ${name}</label>
    ${key ? `<input type="password" id="s-${key}" autocomplete="off" placeholder="API key" aria-label="API key ${name}"><input type="text" id="s-${model}" placeholder="Model" aria-label="Model ${name}">` : "<span></span><span></span>"}
    <button class="small" onclick="provTest('${id}', this)">Lưu và thử</button>${url ? `<input type="text" id="s-${url}" class="mono" placeholder="Base URL, vd https://openrouter.ai/api/v1" aria-label="Base URL ${name}" style="grid-column:2 / -1">` : ""}<div class="note">${note}</div></div>`).join("");
}
function provSync() { document.querySelectorAll(".prov").forEach(d => { const on = d.dataset.prov === $("s-ai_provider").value; d.classList.toggle("on", on); d.querySelector("input[type=radio]").checked = on; }); }
function provPick() { $("s-ai_provider").value = document.querySelector("input[name=prov]:checked").value; provSync(); }
async function provTest(id, btn) {
  btn.disabled = true;
  if (await saveSettings()) await act(() => api("POST", "/api/test-ai", { ai_provider: id }), r => `Dùng được. AI trả lời: ${r.text}`);
  btn.disabled = false;
}
// ---------- Cài đặt: AI làm ảnh ----------
// Mỗi cách làm ảnh: [tên, ô chứa key dùng chung, chỗ điền key, ghi chú khi không cần key]
const IMG = { aigiare: ["aigiare, trả tiền từng ảnh", "aigiare_key", "phần Làm video", ""],
  muse2api: ["Tài khoản Muse, miễn phí", "", "", "Không cần key, dùng tài khoản ở tab Muse."],
  muse_api: ["Muse Image API của Meta, khoảng $0.01/ảnh", "muse_api_key", "dòng Muse Spark, phần AI viết bài", ""],
  ai: ["Gemini", "gemini_key", "dòng Gemini, phần AI viết bài", ""],
  crop: ["Chỉ cắt ảnh gốc, không dùng AI", "", "", "Không cần key. Ảnh vẽ mới cho bài AI vẫn dùng tài khoản Muse."] };
function imageCardHtml(s) {
  return `<div class="card"><h3>AI làm ảnh</h3>
    <div class="grid2"><div class="field"><label for="s-image_mode">Làm ảnh bằng</label>
        <select id="s-image_mode" onchange="imgSync()">${voOpts(Object.entries(IMG).map(([k, v]) => [k, v[0]]))}</select></div>
      <div class="field" id="img-model"><label>Mô hình aigiare</label><input type="hidden" id="s-image_aigiare_model" value="${esc(s.image_aigiare_model)}"><button type="button" class="md-btn" id="img-mdb" onclick="imgPick()">Chọn mô hình</button>
        <span id="img-level"><select id="s-image_aigiare_level" aria-label="Mức ảnh" onchange="imgPrice()">${voOpts([[s.image_aigiare_level, s.image_aigiare_level]])}</select></span>
        <div class="muted" id="img-price" aria-live="polite"></div></div></div>
    <p id="img-key" class="muted" aria-live="polite"></p>
    <button class="primary" onclick="saveSettings()">Lưu cài đặt</button></div>`;
}
function imgSync() {
  const mode = $("s-image_mode"); if (!mode) return;
  const [, key, where, note] = IMG[mode.value] || IMG.aigiare;
  $("img-model").hidden = mode.value !== "aigiare";
  const has = key && $("s-" + key).value.trim();
  $("img-key").innerHTML = !key ? note : `Dùng chung key ở ${where}: ${has ? "đã có key." : `<b>chưa có key</b>, tạm thời ${mode.value === "aigiare" ? "dùng tài khoản Muse" : "vẽ mới thì dùng tài khoản Muse, ảnh có sẵn thì chỉ cắt"}. <button class="small" onclick="imgKey('${key}')">Điền key</button>`}`
    + (mode.value === "aigiare" ? " Tiền ảnh tính chung vào mức tiêu tối đa mỗi ngày. Lỗi hoặc hết tiền thì tự chuyển sang tài khoản Muse." : "");
}
function imgKey(key) { const el = $("s-" + key); el.scrollIntoView({ block: "center" }); el.focus(); }
document.addEventListener("input", e => { if (/^s-(aigiare|gemini|muse_api)_key$/.test(e.target.id)) imgSync(); });
let imgCard = null;
function imgPick() { mdOpen({ type: "image", now: $("s-image_aigiare_model").value, ask: {}, pick: id => { $("s-image_aigiare_model").value = id; imgFill(); } }); }
async function imgFill() {
  const id = $("s-image_aigiare_model").value; let d;
  imgCard = null; $("img-mdb").textContent = id; $("img-price").textContent = "Đang xem giá...";
  try { d = await api("GET", "/api/aigiare/models?" + new URLSearchParams({ type: "image", id })); } catch (e) { d = { items: [], error: e.message }; }
  if (!$("img-mdb") || $("s-image_aigiare_model").value !== id) return;
  imgCard = d.items[0];
  const level = $("s-image_aigiare_level");
  $("img-level").hidden = !imgCard || !imgCard.levels.length;
  if (!imgCard) { $("img-price").innerHTML = `<span class="err">${esc(d.error)}</span>`; return; }
  $("img-mdb").textContent = imgCard.name;
  level.innerHTML = imgCard.levels.length ? voOpts(imgCard.levels.map(x => [x.id, x.label]), level.value) : '<option value=""></option>';
  imgPrice();
}
function imgPrice() {
  const m = imgCard, x = m.levels.find(l => l.id === $("s-image_aigiare_level").value) || m;
  $("img-price").innerHTML = (m.down ? '<span class="err">Đang bảo trì, tạm thời dùng tài khoản Muse. Hãy chọn mô hình khác.</span> ' : "") + `<b>${x.price == null ? "Giá báo lúc gửi" : vnd(x.price) + "/ảnh"}</b>.`
    + (m.edit ? "" : " Chỉ vẽ ảnh mới, còn ảnh có sẵn thì dùng tài khoản Muse.") + (m.draw ? "" : " Chỉ sửa ảnh có sẵn, còn vẽ mới thì dùng tài khoản Muse.");
}
// ---------- Cập nhật tool từ GitHub ----------
function updateCardHtml() {
  return `<div class="card"><h3>Cập nhật tool</h3>
    <button id="up-go" onclick="upRun(this)">Cập nhật</button>
    <span class="muted">Lấy bản mới nhất từ GitHub. Dữ liệu, key và cài đặt trên máy này giữ nguyên.</span>
    <div id="up-out" style="margin-top:8px; white-space:pre-line" aria-live="polite"></div></div>`;
}
const upName = v => v && v.sha ? `${new Date(v.date).toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" })}, ${v.message}` : "chưa rõ (tải bằng file ZIP)";
async function upRun(btn) {
  const say = t => { if ($("up-out")) $("up-out").textContent = t; };
  btn.disabled = true; say("Đang xem bản mới trên GitHub...");
  try {
    const d = await api("GET", "/api/update");
    if (d.up_to_date) say("Đang là bản mới nhất: " + upName(d.latest));
    else if (!confirm(`Bản mới: ${upName(d.latest)}\nĐang dùng: ${upName(d.installed)}\n\nTải về và thay code của tool? Dữ liệu, key và cài đặt giữ nguyên. Nếu bạn tự sửa code trên máy này thì phần sửa sẽ bị ghi đè.`)) say("Chưa cập nhật.");
    else {
      say("Đang tải và cập nhật...");
      const r = await api("POST", "/api/update", {});
      say(!r.changed.length ? "Code trên máy đã giống bản mới nhất: " + upName(r.latest)
        : `Đã cập nhật ${r.changed.length} file: ${upName(r.latest)}\n` + (r.need_restart ? "Tắt hẳn tool, mở lại rồi bấm Ctrl+F5." : "Bấm Ctrl+F5 để thấy bản mới."));
    }
  } catch (e) { say("Chưa cập nhật được: " + e.message); }
  btn.disabled = false;
}

function extraSettingsHtml(s) {
  return `<div class="card"><h3>Duyệt bài và Telegram</h3>
    <div class="field"><label><input type="checkbox" id="s-approval_on" ${s.approval_on === "1" ? "checked" : ""}> Bài AI làm ra phải chờ duyệt rồi mới đăng</label><div class="muted">Page nào muốn tự đăng thì bật riêng ở Lịch đăng, Cấu hình Page. Bài bạn tự gõ, không dùng AI, thì không cần duyệt.</div></div>
    <div class="grid2"><div class="field"><label><input type="checkbox" id="s-tg_enabled" ${s.tg_enabled === "1" ? "checked" : ""}> Dùng Telegram để ra lệnh, duyệt bài, nhận báo cáo</label></div>
      <div class="field"><label><input type="checkbox" id="s-report_on" ${s.report_on === "1" ? "checked" : ""}> Gửi báo cáo mỗi ngày lúc <input type="time" id="s-report_time"> (giờ máy)</label></div>
      <div class="field"><label>Token bot (tạo ở @BotFather)</label><input type="password" id="s-tg_bot_token" autocomplete="off"></div>
      <div class="field"><label>Chat ID của bạn</label><div class="row"><input type="text" id="s-tg_chat_id" style="flex:1; width:auto"><button onclick="tgFind(this)">Tìm giúp</button></div>
        <div class="muted">Nhắn bất kỳ cho bot 1 tin rồi bấm Tìm giúp. Chỉ chat riêng của bạn ra lệnh được.</div></div></div>
    <button onclick="tgTest(this)">Lưu và gửi thử</button> <button class="primary" onclick="saveSettings()">Lưu cài đặt</button></div>
  <div class="card"><h3>Làm video</h3>
    <p class="muted">aigiare.top là web làm video và ảnh, trả tiền từng lần làm. Đăng ký, nạp tiền rồi tạo key ở mục API của web, dán vào đây. Key chỉ lưu trong máy này và chỉ gửi tới aigiare.top.</p>
    <div class="grid2"><div class="field"><label>Key aigiare</label><input type="password" id="s-aigiare_key" class="mono" autocomplete="off"></div>
      <div class="field"><label>Tiêu tối đa mỗi ngày, cả video và ảnh (đồng)</label><input type="text" inputmode="numeric" id="s-video_daily_limit" placeholder="20000"><div class="muted">Chạm mức này thì tool dừng, sang ngày mới tự làm tiếp. Điền 0 là không tiêu đồng nào.</div></div>
      <div class="field"><label for="s-video_provider">Nơi làm video</label>${voBy("s")}</div>
      <div class="field" id="s-mdf"><label>Mô hình aigiare</label>${voModel("s", s.video_model)}</div>
      <div class="field"><label>Mỗi video</label><div class="row">${voPicks("s")}</div>
        <div class="muted" id="s-price" aria-live="polite"></div><div class="muted">Chỉ hiện những mức nơi làm đang chọn có. Ở tab Video vẫn đổi được cho từng lần làm.</div></div></div>
    <div class="field"><label for="s-video_prompt">Prompt chung cho mọi video (không bắt buộc)</label><textarea id="s-video_prompt" rows="2" placeholder="vd: phong cách hoạt hình, màu ấm, không có chữ trên hình"></textarea>
      <div class="muted">Lần nào bạn ghi yêu cầu riêng lúc làm video thì theo yêu cầu riêng đó.</div></div>
    <div class="field"><label for="s-video_base_prompt">Prompt gốc khi làm lại Reel</label><textarea id="s-video_base_prompt" rows="4"></textarea>
      <div class="muted">Để trống thì dùng prompt đang hiện mờ.</div></div>
    <button onclick="agTestKey(this)">Lưu và kiểm tra ví</button> <button class="primary" onclick="saveSettings()">Lưu cài đặt</button> <span id="ag-key-result" class="muted" aria-live="polite"></span></div>`;
}
async function agTestKey(btn) {
  const out = $("ag-key-result"); btn.disabled = true; out.textContent = "Đang kiểm tra...";
  if (await saveSettings()) {
    try { const w = await api("GET", "/api/videos/wallet?fresh=1"); out.textContent = !w.ready ? "Chưa điền key." : w.error ? "Lỗi: " + w.error : `Key dùng được, ví còn ${vnd(w.credits)}.`; }
    catch (e) { out.textContent = "Lỗi: " + e.message; }
  } else out.textContent = "";
  btn.disabled = false;
}
async function tgFind(btn) { const r = await act(() => api("POST", "/api/telegram/find", { token: $("s-tg_bot_token").value }), "Đã tìm thấy Chat ID.", btn); if (r) $("s-tg_chat_id").value = r.chat_id; }
async function tgTest(btn) {
  $("s-tg_enabled").checked = true; btn.disabled = true;
  if (await saveSettings()) await act(() => api("POST", "/api/telegram/test", {}), "Đã gửi 1 tin thử, xem Telegram của bạn.");
  btn.disabled = false;
}
