// 应用入口：负责挂载各视图 + 顶部状态灯轮询 + 底部任务队列。
import bus from "./bus.js";
import { api, waitApiReady } from "./api.js";
import { toastError, toastOk } from "./components/toast.js";
import { mountQueueBar } from "./components/queue_bar.js";
import * as timerView from "./views/timer_view.js";
import * as settingsView from "./views/settings_view.js";
import * as cropView from "./views/crop_view.js";
import * as composeView from "./views/compose_view.js";
import * as watermarkView from "./views/watermark_view.js";
import * as compressView from "./views/compress_view.js";

const VIEW_MAP = {
    timer: timerView,
    settings: settingsView,
    crop: cropView,
    compose: composeView,
    watermark: watermarkView,
    compress: compressView,
};

const mounted = {}; // view -> instance

/**
 * 切换 Tab。
 */
function selectTab(name) {
    const tabs = document.querySelectorAll(".tab-bar .tab");
    tabs.forEach((t) => {
        const active = t.dataset.view === name;
        t.setAttribute("aria-selected", active ? "true" : "false");
    });
    const sections = document.querySelectorAll(".view-container .view");
    sections.forEach((s) => {
        s.hidden = s.dataset.view !== name;
    });
    ensureMount(name);
}

/**
 * 首次访问 Tab 时延迟挂载。
 */
function ensureMount(name) {
    if (mounted[name]) {
        if (typeof mounted[name].refresh === "function") {
            mounted[name].refresh();
        }
        return;
    }
    const view = VIEW_MAP[name];
    const root = document.querySelector(`.view-container .view[data-view="${name}"]`);
    if (!view || !root) return;
    try {
        mounted[name] = view.mount(root) || {};
    } catch (e) {
        console.error("[main] 挂载失败", name, e);
        root.innerHTML = `<div class="panel"><div class="panel-title">视图加载失败</div><pre>${e.message}</pre></div>`;
    }
}

/**
 * 设置顶部状态灯。
 */
function setChip(id, state, label) {
    const chip = document.getElementById(id);
    if (!chip) return;
    chip.dataset.state = state;
    const lab = chip.querySelector(".label");
    if (lab && label) lab.textContent = label;
}

/**
 * 刷新顶部状态灯（OBS / 录制 / FFmpeg）。
 */
async function refreshChips() {
    try {
        const s = await api.obsStatus();
        setChip("obs-status", s.connected ? "ok" : "disconnected",
            s.connected ? `OBS: ${s.host}:${s.port}` : "OBS: 未连接");
        if (s.record) {
            const st = s.record.active ? (s.record.paused ? "paused" : "active") : "stopped";
            const label = s.record.active
                ? (s.record.paused ? `暂停 ${s.record.timecode || ""}` : `录制中 ${s.record.timecode || ""}`)
                : "未录制";
            setChip("rec-status", st, label);
        } else {
            setChip("rec-status", "stopped", "未录制");
        }
    } catch (e) {
        setChip("obs-status", "error", `OBS: ${e.message}`);
    }
    try {
        const ff = await api.getFfmpegInfo(false);
        setChip("ffmpeg-status", "ok", `FFmpeg: ${ff.source}`);
    } catch (e) {
        setChip("ffmpeg-status", "error", "FFmpeg: 未找到");
    }
}

/**
 * 绑定 Tab 点击与全局事件。
 */
function wireGlobal() {
    document.querySelectorAll(".tab-bar .tab").forEach((btn) => {
        btn.addEventListener("click", () => selectTab(btn.dataset.view));
    });
    bus.on("obs.connected", () => { toastOk("OBS 已连接"); refreshChips(); });
    bus.on("obs.disconnected", () => refreshChips());
    bus.on("obs.auth_failed", (p) => toastError(`OBS 鉴权失败: ${p?.message ?? ""}`));
    bus.on("recorder.state_changed", () => refreshChips());
    window.setInterval(refreshChips, 3500);
}

/**
 * 页面启动流程。
 */
async function boot() {
    try {
        await waitApiReady(10000);
    } catch (e) {
        document.body.innerHTML = `<div style="padding:40px;color:#e6ebf2;font-family:sans-serif">
            <h2>启动失败</h2><p>${e.message}</p>
            <p>请通过应用主程序启动，而不是直接在浏览器打开 index.html。</p></div>`;
        return;
    }
    wireGlobal();
    selectTab("timer");
    refreshChips();
    const queueHost = document.getElementById("queue-list");
    if (queueHost) mountQueueBar(queueHost);
    try {
        const info = await api.appInfo();
        console.log("[main] app_info", info);
    } catch (e) {
        console.warn("[main] app_info fail", e);
    }
}

document.addEventListener("DOMContentLoaded", boot);
