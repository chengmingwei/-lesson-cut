// 定时录制视图（PRD 4.1 全量）：进度环 + 状态控制 + 配置面板 + 循环分段列表。
// 依赖：
//   api.timer*      - Python 端 timer_* JsApi 方法
//   bus             - 前端事件总线, 接收 timer.tick / state_changed / prewarn / timeout / reminder.show
//   progress_ring   - 中央进度环
//   modal           - 强提醒模态
import { api } from "../api.js";
import bus from "../bus.js";
import { toastError, toastOk, toastWarn } from "../components/toast.js";
import { createProgressRing, formatTime } from "../components/progress_ring.js";
import { showReminderModal } from "../components/modal.js";

const STATE_LABEL = {
    idle: "空闲",
    recording: "录制中",
    paused: "已暂停",
    rest: "休息中",
    finished: "已结束",
};

const HTML = `
<div class="timer-grid">
    <div class="panel panel-ring">
        <div class="panel-title">当前录制段</div>
        <div class="ring-slot"></div>
        <div class="segment-info">
            <div>第 <b data-k="seg-index">0</b> 段 · 状态 <b data-k="seg-state">--</b></div>
            <div class="hint" data-k="seg-hint">未开始录制</div>
        </div>
        <div class="actions actions-primary">
            <button class="btn btn-primary" data-act="start">▶ 开始</button>
            <button class="btn" data-act="pause">⏸ 暂停</button>
            <button class="btn" data-act="resume">⏵ 恢复</button>
            <button class="btn btn-danger" data-act="stop">⏹ 停止</button>
        </div>
        <div class="actions actions-secondary">
            <button class="btn btn-warn" data-act="end">🏁 结束本次课程并导出</button>
            <button class="btn btn-ghost" data-act="reset">↺ 重置</button>
        </div>
    </div>
    <div class="panel panel-config">
        <div class="panel-title">节奏配置</div>
        <div class="form-grid">
            <label>单段时长(分钟)
                <input type="number" min="1" max="180" step="1" data-cfg="duration_minutes" />
            </label>
            <label>预告提醒
                <select data-cfg="prewarn_seconds">
                    <option value="0">关闭</option>
                    <option value="10">剩 10 秒</option>
                    <option value="30">剩 30 秒</option>
                    <option value="60">剩 1 分钟</option>
                    <option value="120">剩 2 分钟</option>
                </select>
            </label>
            <label>到时动作
                <select data-cfg="on_timeout">
                    <option value="remind_only">仅提醒</option>
                    <option value="auto_pause">自动暂停</option>
                    <option value="auto_stop">自动停止</option>
                </select>
            </label>
            <label class="switch">
                <input type="checkbox" data-cfg="loop_enabled" />
                <span>启用循环分段</span>
            </label>
            <label>休息间隔(秒)
                <input type="number" min="10" max="3600" step="10" data-cfg="loop_rest_seconds" />
            </label>
            <label>最大分段数
                <input type="number" min="1" max="100" step="1" data-cfg="loop_max_segments" />
            </label>
        </div>
        <div class="actions"><button class="btn btn-primary" data-act="apply-cfg">应用配置</button></div>
        <div class="hint" data-k="cfg-hint"></div>
    </div>
    <div class="panel panel-segments">
        <div class="panel-title">分段记录 <span class="hint" data-k="segments-count">0 段</span></div>
        <table class="segments-table">
            <thead><tr><th>#</th><th>时长</th><th>结束原因</th></tr></thead>
            <tbody data-k="segments-body"><tr class="empty"><td colspan="3">尚无已完成分段</td></tr></tbody>
        </table>
        <div class="last-error hint" data-k="last-error"></div>
    </div>
</div>
`;

const CFG_KEYS = [
    "duration_minutes", "prewarn_seconds", "on_timeout",
    "loop_enabled", "loop_rest_seconds", "loop_max_segments",
];

const segmentReasons = new Map(); // index -> reason string

let ring = null;
let rootEl = null;

/**
 * 渲染快照到 UI。
 * @param {object} snap
 */
function render(snap) {
    if (!rootEl || !snap) return;
    const stateKey = snap.state || "idle";
    const stateLabel = STATE_LABEL[stateKey] || stateKey;
    setText("seg-index", snap.segment_index || 0);
    setText("seg-state", stateLabel);
    setText("last-error", snap.last_error || "");
    updateRing(snap, stateKey, stateLabel);
    updateHint(snap, stateKey);
    updateButtons(stateKey);
    fillConfig(snap.config || {});
    renderSegments(snap.segments || []);
}

function setText(key, value) {
    const el = rootEl.querySelector(`[data-k="${key}"]`);
    if (el) el.textContent = String(value ?? "");
}

function updateRing(snap, stateKey, stateLabel) {
    if (!ring) return;
    if (stateKey === "rest") {
        const total = Number(snap.config?.loop_rest_seconds) || 1;
        const remaining = Math.max(0, Number(snap.rest_remaining_seconds) || 0);
        const elapsed = Math.max(0, total - remaining);
        ring.update({
            elapsedSeconds: elapsed, totalSeconds: total,
            stateLabel: `${stateLabel} · 下一段准备中`, mode: "rest",
        });
        return;
    }
    ring.update({
        elapsedSeconds: Number(snap.elapsed_seconds) || 0,
        totalSeconds: Math.max(1, Number(snap.total_seconds) || 1),
        stateLabel, mode: "progress",
    });
}

function updateHint(snap, stateKey) {
    let text = "";
    if (stateKey === "recording") {
        text = `距离本段结束还有 ${formatTime(snap.remaining_seconds)}`;
    } else if (stateKey === "paused") {
        text = `已暂停 · 累计已录 ${formatTime(snap.elapsed_seconds)}`;
    } else if (stateKey === "rest") {
        text = `距离下一段开始 ${formatTime(snap.rest_remaining_seconds)}`;
    } else if (stateKey === "finished") {
        text = `已完成 ${snap.segments?.length ?? 0} 段, 可导出`;
    } else {
        text = "点击 ▶ 开始 进行第一段录制";
    }
    setText("seg-hint", text);
}

function updateButtons(stateKey) {
    const map = {
        start: stateKey === "idle" || stateKey === "finished",
        pause: stateKey === "recording",
        resume: stateKey === "paused",
        stop: stateKey === "recording" || stateKey === "paused" || stateKey === "rest",
        end: stateKey !== "finished",
        reset: stateKey === "idle" || stateKey === "finished",
    };
    rootEl.querySelectorAll("[data-act]").forEach((btn) => {
        const act = btn.dataset.act;
        if (act in map) btn.disabled = !map[act];
    });
}

function fillConfig(cfg) {
    // 若用户正在编辑, 不覆盖焦点内的字段
    for (const key of CFG_KEYS) {
        const el = rootEl.querySelector(`[data-cfg="${key}"]`);
        if (!el) continue;
        if (document.activeElement === el) continue;
        if (el.type === "checkbox") {
            el.checked = Boolean(cfg[key]);
        } else {
            el.value = String(cfg[key] ?? "");
        }
    }
}

function collectConfig() {
    const patch = {};
    for (const key of CFG_KEYS) {
        const el = rootEl.querySelector(`[data-cfg="${key}"]`);
        if (!el) continue;
        if (el.type === "checkbox") {
            patch[key] = el.checked;
        } else if (el.type === "number") {
            const num = Number(el.value);
            if (Number.isFinite(num)) patch[key] = num;
        } else {
            patch[key] = el.value;
        }
    }
    return patch;
}

function renderSegments(segments) {
    const body = rootEl.querySelector('[data-k="segments-body"]');
    if (!body) return;
    setText("segments-count", `${segments.length} 段`);
    if (!segments.length) {
        body.innerHTML = '<tr class="empty"><td colspan="3">尚无已完成分段</td></tr>';
        return;
    }
    const rows = segments.map((seg) => {
        const dur = formatTime(Math.round((seg.duration_ms || 0) / 1000));
        const reason = segmentReasons.get(seg.index) || "";
        return `<tr><td>${seg.index}</td><td>${dur}</td><td>${reason}</td></tr>`;
    });
    body.innerHTML = rows.join("");
}

async function callAction(act) {
    const map = {
        start: [api.timerStart, "已启动录制"],
        pause: [api.timerPause, "已暂停"],
        resume: [api.timerResume, "已恢复"],
        stop: [api.timerStop, "已停止本段"],
        end: [api.timerEndSession, "已结束本次课程"],
        reset: [api.timerReset, "已重置"],
    };
    const entry = map[act];
    if (!entry) return;
    try {
        const snap = await entry[0]();
        render(snap);
        toastOk(entry[1]);
    } catch (e) {
        toastError(`${act} 失败: ${e.message}`);
    }
}

async function applyConfig() {
    const patch = collectConfig();
    try {
        await api.timerConfigure(patch);
        await refresh();
        toastOk("配置已保存");
    } catch (e) {
        toastError(`配置保存失败: ${e.message}`);
    }
}

async function refresh() {
    try {
        const snap = await api.timerSnapshot();
        render(snap);
    } catch (e) {
        toastError(`加载定时器状态失败: ${e.message}`);
    }
}

/**
 * 事件订阅。
 */
function subscribeEvents() {
    bus.on("timer.tick", (p) => render(p));
    bus.on("timer.state_changed", (p) => render(p));
    bus.on("timer.segment_completed", (p) => {
        if (p && typeof p.index === "number") {
            segmentReasons.set(p.index, p.reason || "");
        }
        toastOk(`第 ${p?.index ?? "?"} 段完成 (${p?.reason ?? ""})`);
    });
    bus.on("timer.prewarn", (p) => {
        toastWarn(`⏰ 距离本段结束 ${p?.remaining_seconds ?? "?"} 秒`, 3500);
    });
    bus.on("timer.timeout", (p) => {
        const action = p?.action || "";
        toastWarn(`本段已到时 (${action})`, 3500);
    });
    bus.on("timer.session_ended", (p) => {
        const total = Array.isArray(p?.segments) ? p.segments.length : 0;
        toastOk(`本次课程已结束, 共 ${total} 段`, 5000);
    });
    bus.on("reminder.show", (p) => {
        if (!p) return;
        if (p.level === "strong") {
            showReminderModal({
                title: p.title || "提醒",
                message: p.message || "",
                extra: extractExtra(p),
            });
        } else {
            toastWarn(`${p.title || "提醒"}: ${p.message || ""}`, 3000);
        }
    });
}

function extractExtra(payload) {
    const keep = ["remaining_seconds", "segment_index", "action"];
    const out = {};
    for (const k of keep) {
        if (payload[k] !== undefined) out[k] = payload[k];
    }
    return out;
}

/**
 * 挂载定时录制视图。
 * @param {HTMLElement} root
 */
export function mount(root) {
    root.innerHTML = HTML;
    rootEl = root;
    ring = createProgressRing({ size: 240, stroke: 14 });
    const slot = root.querySelector(".ring-slot");
    if (slot) slot.appendChild(ring.el);

    root.querySelectorAll("[data-act]").forEach((btn) => {
        const act = btn.dataset.act;
        if (act === "apply-cfg") {
            btn.addEventListener("click", () => applyConfig());
        } else {
            btn.addEventListener("click", () => callAction(act));
        }
    });

    subscribeEvents();
    refresh();
    return { refresh };
}
