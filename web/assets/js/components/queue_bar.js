// 底部常驻任务队列组件（PRD 4.2.1 + 4.2.5.3 + 5.1）。
import { api } from "../api.js";
import bus from "../bus.js";
import { toastError, toastOk, toastWarn } from "./toast.js";

const STATUS_LABEL = {
    pending: "等待",
    paused: "已暂停",
    running: "运行中",
    success: "已完成",
    failed: "失败",
    canceled: "已取消",
};

let hostEl = null;
const tasks = new Map(); // task_id -> task snapshot

/**
 * 初始化底部队列组件。
 * @param {HTMLElement} host
 */
export async function mountQueueBar(host) {
    hostEl = host;
    bus.on("render.task_update", (task) => onUpdate(task));
    bus.on("render.task_done", (task) => onUpdate(task));
    try {
        const snap = await api.renderSnapshot();
        for (const t of snap) tasks.set(t.task_id, t);
    } catch (err) {
        console.warn("[queue] 拉取快照失败", err);
    }
    render();
}

function onUpdate(task) {
    if (!task || !task.task_id) return;
    tasks.set(task.task_id, task);
    if (task.status === "success") toastOk(`✔ ${task.title} 完成`);
    else if (task.status === "failed") toastError(`✘ ${task.title}: ${task.error || "失败"}`);
    else if (task.status === "canceled") toastWarn(`⛔ ${task.title} 已取消`);
    render();
}

function render() {
    if (!hostEl) return;
    const items = Array.from(tasks.values()).sort((a, b) => b.created_at - a.created_at);
    if (items.length === 0) {
        hostEl.innerHTML = `<div class="queue-empty">当前没有渲染任务</div>`;
        return;
    }
    hostEl.innerHTML = items.map(renderRow).join("");
    wireRowActions();
}

function renderRow(t) {
    const pct = Math.max(0, Math.min(1, t.progress || 0)) * 100;
    const label = STATUS_LABEL[t.status] || t.status;
    const barCls = t.status === "failed"
        ? "bar bar-fail"
        : (t.status === "success" ? "bar bar-ok" : "bar");
    return `<div class="queue-row" data-id="${t.task_id}" data-status="${t.status}">
        <div class="q-title" title="${escapeHtml(t.title)}">${escapeHtml(t.title)}</div>
        <div class="q-status">${label}</div>
        <div class="q-bar"><div class="${barCls}" style="width:${pct.toFixed(1)}%"></div></div>
        <div class="q-progress">${pct.toFixed(0)}%</div>
        <div class="q-stats">${renderStats(t)}</div>
        <div class="q-actions">${rowActionButtons(t)}</div>
    </div>`;
}

/**
 * 渲染压缩统计（PRD 4.2.5.3）：原大小/成品大小/压缩率/耗时。
 * 成功态才显示完整数据，其它状态只展示原大小占位。
 * @param {object} t
 */
function renderStats(t) {
    const src = fmtBytes(t.source_size);
    if (t.status !== "success") return `<span class="stat-src">${src}</span>`;
    const out = fmtBytes(t.output_size);
    const ratio = t.size_ratio > 0 ? `${(t.size_ratio * 100).toFixed(0)}%` : "—";
    const cost = t.elapsed_seconds > 0 ? `${t.elapsed_seconds.toFixed(1)}s` : "—";
    return `<span class="stat-src" title="原文件">${src}</span>
        <span class="stat-arrow">→</span>
        <span class="stat-out" title="成品">${out}</span>
        <span class="stat-ratio" title="压缩率">${ratio}</span>
        <span class="stat-cost" title="耗时">${cost}</span>`;
}

/**
 * 根据任务状态渲染操作按钮组。
 * @param {object} t
 */
function rowActionButtons(t) {
    const status = t.status;
    if (status === "pending") {
        return btn("pause", "暂停", "ghost")
            + btn("cancel", "取消", "warn");
    }
    if (status === "paused") {
        return btn("resume", "恢复", "primary")
            + btn("cancel", "取消", "warn");
    }
    if (status === "running") {
        return btn("cancel", "取消", "warn");
    }
    if (status === "success") {
        return btn("open", "打开目录", "primary")
            + btn("remove", "删除", "ghost");
    }
    return btn("remove", "删除", "ghost");
}

function btn(act, label, kind) {
    return `<button class="btn btn-mini btn-${kind}" data-act="${act}">${label}</button>`;
}

function wireRowActions() {
    const map = {
        cancel: async (id) => { await api.renderCancel(id); },
        pause: async (id) => { await api.renderPause(id); },
        resume: async (id) => { await api.renderResume(id); },
        remove: async (id) => {
            await api.renderRemove(id);
            tasks.delete(id);
            render();
        },
        open: async (id) => {
            const t = tasks.get(id);
            const target = (t && t.output_path) || "";
            if (!target) {
                toastWarn("尚未生成成品文件");
                return;
            }
            await api.openOutputDir(target);
        },
    };
    hostEl.querySelectorAll(".q-actions button[data-act]").forEach((el) => {
        el.addEventListener("click", async (e) => {
            const row = e.target.closest(".queue-row");
            const id = row && row.dataset.id;
            const act = e.target.dataset.act;
            const handler = map[act];
            if (!id || !handler) return;
            try { await handler(id); } catch (err) { toastError(err.message); }
        });
    });
}

/**
 * 字节格式化为人类可读大小（KB/MB/GB）。
 * @param {number} bytes
 * @returns {string}
 */
function fmtBytes(bytes) {
    const n = Number(bytes || 0);
    if (n <= 0) return "—";
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
    return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function escapeHtml(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
}
