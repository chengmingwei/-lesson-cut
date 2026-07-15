// pywebview 桥接封装。
// 后端通过 JsApi 暴露的方法都会被封装成 window.pywebview.api.<name>，
// 返回结构统一为 { ok, data } 或 { ok:false, code, message, detail }。

/**
 * 等待 pywebview.api 就绪（页面早期加载时可能尚未注入）。
 * @param {number} timeoutMs
 * @returns {Promise<object>}
 */
export function waitApiReady(timeoutMs = 5000) {
    return new Promise((resolve, reject) => {
        const start = Date.now();
        const tick = () => {
            if (window.pywebview && window.pywebview.api) {
                resolve(window.pywebview.api);
                return;
            }
            if (Date.now() - start > timeoutMs) {
                reject(new Error("pywebview.api 未就绪 (是否在浏览器直接打开?)"));
                return;
            }
            setTimeout(tick, 60);
        };
        tick();
    });
}

/**
 * 调用后端方法，自动解包 { ok, data }，失败时抛出 Error（带 code/detail）。
 * @param {string} name
 * @param  {...any} args
 */
export async function call(name, ...args) {
    const api = await waitApiReady();
    const fn = api[name];
    if (typeof fn !== "function") {
        throw new Error(`未知 API 方法: ${name}`);
    }
    const result = await fn(...args);
    if (!result || typeof result !== "object") {
        return result;
    }
    if (result.ok === true) {
        return result.data;
    }
    const err = new Error(result.message || "调用失败");
    err.code = result.code || "LC_UNKNOWN";
    err.detail = result.detail || {};
    throw err;
}

// 常用方法快捷入口
export const api = {
    appInfo: () => call("app_info"),
    getSettings: () => call("get_settings"),
    updateSettings: (patch) => call("update_settings", patch),
    resetSettings: () => call("reset_settings"),
    getFfmpegInfo: (force = false) => call("get_ffmpeg_info", force),
    getHardwareInfo: (force = false) => call("get_hardware_info", force),
    obsStatus: () => call("obs_status"),
    obsReconnect: (host, port, password) => call("obs_reconnect", host, port, password),
    obsRecordStart: () => call("obs_record_start"),
    obsRecordStop: () => call("obs_record_stop"),
    obsRecordPause: () => call("obs_record_pause"),
    obsRecordResume: () => call("obs_record_resume"),
    obsRecordDirectory: () => call("obs_record_directory"),
    // 定时录制（PRD 4.1）
    timerSnapshot: () => call("timer_snapshot"),
    timerConfigure: (patch) => call("timer_configure", patch),
    timerStart: () => call("timer_start"),
    timerPause: () => call("timer_pause"),
    timerResume: () => call("timer_resume"),
    timerStop: () => call("timer_stop"),
    timerEndSession: () => call("timer_end_session"),
    timerReset: () => call("timer_reset"),
    // FFmpeg 单次渲染引擎（PRD 4.2）
    probeFile: (path) => call("probe_file", path),
    pickFile: (mode = "open", fileTypes = null, saveFilename = "") =>
        call("pick_file", mode, fileTypes, saveFilename),
    renderSubmit: (spec, title = "") => call("render_submit", spec, title),
    renderCancel: (taskId) => call("render_cancel", taskId),
    renderPause: (taskId) => call("render_pause", taskId),
    renderResume: (taskId) => call("render_resume", taskId),
    renderRemove: (taskId) => call("render_remove", taskId),
    renderSnapshot: () => call("render_snapshot"),
    renderTask: (taskId) => call("render_task", taskId),
    openOutputDir: (path) => call("open_output_dir", path),
};

// 常用文件类型
export const FILE_TYPES = {
    video: ["Video files (*.mp4;*.mkv;*.mov;*.avi;*.flv)", "All files (*.*)"],
    image: ["Image files (*.png;*.jpg;*.jpeg;*.bmp)", "All files (*.*)"],
    save_mp4: ["MP4 file (*.mp4)"],
};
