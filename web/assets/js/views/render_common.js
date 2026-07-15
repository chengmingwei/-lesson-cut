// 渲染视图公用工具：源文件选择、输出路径推导、spec 提交。
import { api, FILE_TYPES } from "../api.js";
import { toastError, toastOk } from "../components/toast.js";

/**
 * 打开视频文件选择对话框并 probe 元信息。
 * @returns {Promise<{path:string, media:object}|null>}
 */
export async function pickVideoAndProbe() {
    const picked = await api.pickFile("open", FILE_TYPES.video, "");
    if (!picked || !picked.path) return null;
    const media = await api.probeFile(picked.path);
    return { path: picked.path, media };
}

/**
 * 打开图片文件选择对话框。
 */
export async function pickImage() {
    const picked = await api.pickFile("open", FILE_TYPES.image, "");
    return picked && picked.path ? picked.path : "";
}

/**
 * 打开保存对话框。
 * @param {string} defaultName
 */
export async function pickSavePath(defaultName) {
    const picked = await api.pickFile("save", FILE_TYPES.save_mp4, defaultName);
    return picked && picked.path ? picked.path : "";
}

/**
 * 提交渲染任务的统一包装：附加错误捕获与 toast。
 * @param {object} spec
 * @param {string} title
 * @returns {Promise<object|null>}
 */
export async function submitRender(spec, title) {
    try {
        const task = await api.renderSubmit(spec, title || "");
        toastOk(`已入队：${task.title}`);
        return task;
    } catch (err) {
        toastError(`提交失败：${err.message}`);
        return null;
    }
}

/**
 * 根据源路径推导默认输出路径：原文件名 + `_out.mp4`。
 * @param {string} source
 */
export function deriveOutputPath(source) {
    if (!source) return "";
    const sep = source.includes("\\") ? "\\" : "/";
    const idx = source.lastIndexOf(sep);
    const dir = idx >= 0 ? source.slice(0, idx) : "";
    const base = idx >= 0 ? source.slice(idx + 1) : source;
    const dot = base.lastIndexOf(".");
    const stem = dot > 0 ? base.slice(0, dot) : base;
    const outName = `${stem}_out.mp4`;
    return dir ? `${dir}${sep}${outName}` : outName;
}

/**
 * 生成通用的"源文件 + 输出路径"面板 HTML。
 * @param {string} viewId view 名称，用于选择器隔离。
 */
export function sourceBlockHtml(viewId) {
    return `
    <div class="panel">
        <div class="panel-title">源文件</div>
        <div class="form-inline">
            <input type="text" data-role="source-path" placeholder="选择要处理的视频..." readonly />
            <button class="btn" data-act="pick-source">选择视频</button>
        </div>
        <div class="hint" data-role="media-info">未加载源文件</div>
        <div class="form-inline mt8">
            <input type="text" data-role="output-path" placeholder="输出文件路径" />
            <button class="btn" data-act="pick-output">另存为</button>
        </div>
    </div>`;
}

/**
 * 绑定源文件面板的通用交互。
 * @param {HTMLElement} root
 * @param {(media:object)=>void} onMedia
 */
export function wireSourceBlock(root, onMedia) {
    const srcInput = root.querySelector('[data-role="source-path"]');
    const outInput = root.querySelector('[data-role="output-path"]');
    const info = root.querySelector('[data-role="media-info"]');
    root.querySelector('[data-act="pick-source"]').addEventListener("click", async () => {
        try {
            const picked = await pickVideoAndProbe();
            if (!picked) return;
            srcInput.value = picked.path;
            outInput.value = deriveOutputPath(picked.path);
            info.textContent = formatMediaInfo(picked.media);
            if (typeof onMedia === "function") onMedia(picked.media);
        } catch (err) {
            toastError(`探测失败：${err.message}`);
        }
    });
    root.querySelector('[data-act="pick-output"]').addEventListener("click", async () => {
        const p = await pickSavePath("output.mp4");
        if (p) outInput.value = p;
    });
}

/**
 * 把 MediaInfo 格式化为人类可读文本。
 */
export function formatMediaInfo(info) {
    if (!info) return "未加载源文件";
    const dur = info.duration ? info.duration.toFixed(1) + "s" : "?";
    const fps = info.fps ? info.fps.toFixed(2) : "?";
    const audio = info.has_audio ? "有音频" : "无音频";
    return `时长 ${dur} · ${info.width}x${info.height} · ${fps} fps · ${audio}`;
}

/**
 * 读取源文件与输出路径。
 */
export function readSourceBlock(root) {
    return {
        source: root.querySelector('[data-role="source-path"]').value.trim(),
        output: root.querySelector('[data-role="output-path"]').value.trim(),
    };
}
