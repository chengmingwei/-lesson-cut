// 全局设置视图（阶段 4）：覆盖 schema 全字段——
// OBS 连接 / FFmpeg 路径 / 硬件矩阵 / 定时默认 / 提醒方式 / 输出路径 / 日志级别。
import { api } from "../api.js";
import { toastError, toastOk } from "../components/toast.js";

// ============================================================
// HTML 模板
// ============================================================
const HTML = `
<div class="render-grid">
    <div class="panel">
        <div class="panel-title">OBS 连接</div>
        <div class="form-grid">
            <label>主机</label><input type="text" id="obs-host" placeholder="127.0.0.1" />
            <label>端口</label><input type="number" id="obs-port" min="1" max="65535" value="4455" />
            <label>密码</label><input type="password" id="obs-password" placeholder="OBS WebSocket 密码" />
            <label>启动自动连接</label>
            <label class="checkbox-row"><input type="checkbox" id="obs-auto" /> 启动应用时自动连接 OBS</label>
        </div>
        <div class="actions">
            <button class="btn btn-primary" id="btn-obs-connect">保存并连接</button>
            <button class="btn" id="btn-obs-refresh">刷新状态</button>
        </div>
    </div>

    <div class="panel">
        <div class="panel-title">FFmpeg 环境 <span class="hint">(内置 → 自定义 → PATH)</span></div>
        <dl class="kv-list" id="ff-kv">
            <dt>ffmpeg</dt><dd data-k="ffmpeg">检测中…</dd>
            <dt>ffprobe</dt><dd data-k="ffprobe">检测中…</dd>
            <dt>版本</dt><dd data-k="version">-</dd>
            <dt>来源</dt><dd data-k="source">-</dd>
        </dl>
        <div class="form-grid" style="margin-top:10px">
            <label>自定义路径</label>
            <input type="text" id="ff-custom" placeholder="留空自动查找" />
            <label>字幕字体</label>
            <input type="text" id="ff-font" placeholder="C:\\Windows\\Fonts\\msyh.ttc" />
        </div>
        <div class="actions">
            <button class="btn" id="btn-ff-pick-bin">选择 ffmpeg</button>
            <button class="btn" id="btn-ff-pick-font">选择字体</button>
            <button class="btn btn-primary" id="btn-ff-save">保存并重新探测</button>
        </div>
    </div>
</div>

<div class="panel">
    <div class="panel-title">硬件加速矩阵</div>
    <div id="hw-summary" style="color:var(--text-secondary);margin-bottom:10px">探测中…</div>
    <div class="hw-matrix" id="hw-matrix"></div>
    <div class="form-grid" style="margin-top:12px">
        <label>启用硬件加速</label>
        <label class="checkbox-row"><input type="checkbox" id="hw-enabled" /> 关闭后回退 libx264 CPU 编码</label>
        <label>渲染模式</label>
        <select id="hw-mode">
            <option value="single_pass">单次高效渲染（Single-Pass Filtergraph）</option>
            <option value="serial">串行分步渲染（调试用）</option>
        </select>
        <label>最大并发任务</label>
        <input type="number" id="hw-concurrency" min="1" max="4" value="1" />
    </div>
</div>

<div class="render-grid">
    <div class="panel">
        <div class="panel-title">定时录制 · 默认值</div>
        <div class="form-grid">
            <label>单段时长(分钟)</label>
            <input type="number" id="tm-duration" min="1" max="180" value="15" />
            <label>预告提醒(秒)</label>
            <select id="tm-prewarn">
                <option value="0">关闭</option>
                <option value="10">10 秒</option>
                <option value="30">30 秒</option>
                <option value="60">1 分钟</option>
                <option value="120">2 分钟</option>
            </select>
            <label>到时动作</label>
            <select id="tm-ontimeout">
                <option value="remind_only">仅提醒</option>
                <option value="auto_pause">自动暂停</option>
                <option value="auto_stop">自动停止</option>
            </select>
            <label>循环分段录制</label>
            <label class="checkbox-row"><input type="checkbox" id="tm-loop" /> 启用</label>
            <label>循环间隔休息(秒)</label>
            <input type="number" id="tm-rest" min="10" max="3600" value="300" />
            <label>最大分段数</label>
            <input type="number" id="tm-max" min="1" max="100" value="8" />
        </div>
    </div>

    <div class="panel">
        <div class="panel-title">提醒方式</div>
        <div class="form-grid">
            <label>轻提醒</label>
            <label class="checkbox-row"><input type="checkbox" id="rm-light" /> 页面浮层</label>
            <label>强提醒</label>
            <label class="checkbox-row"><input type="checkbox" id="rm-strong" /> 模态弹窗</label>
            <label>系统通知</label>
            <label class="checkbox-row"><input type="checkbox" id="rm-toast" /> Windows Toast</label>
            <label>提示音</label>
            <label class="checkbox-row"><input type="checkbox" id="rm-sound" /> 到时播放 wav</label>
            <label>自定义音频</label>
            <input type="text" id="rm-sound-file" placeholder="留空使用系统默认 SystemAsterisk" />
        </div>
        <div class="actions">
            <button class="btn" id="btn-rm-pick">选择 wav</button>
        </div>
    </div>
</div>

<div class="panel">
    <div class="panel-title">输出路径 & 命名 & 日志</div>
    <div class="form-grid">
        <label>输出根目录</label>
        <input type="text" id="out-root" placeholder="留空=用户视频/LessonCut" />
        <label>命名模板</label>
        <input type="text" id="out-tmpl" placeholder="{date}_{title}_{index}" />
        <label>按日期归档</label>
        <label class="checkbox-row"><input type="checkbox" id="out-archive" /> 自动放入按日期命名的子目录</label>
        <label>日志级别</label>
        <select id="log-level">
            <option value="DEBUG">DEBUG</option>
            <option value="INFO">INFO</option>
            <option value="WARNING">WARNING</option>
            <option value="ERROR">ERROR</option>
        </select>
    </div>
    <div class="actions" style="margin-top:12px">
        <button class="btn" id="btn-out-pick">选择输出目录</button>
        <button class="btn btn-primary" id="btn-save-all">保存所有设置</button>
        <button class="btn" id="btn-reload">重新加载</button>
    </div>
    <div class="hint" style="margin-top:8px">
        命名模板变量：<code>{date}</code>/<code>{time}</code>/<code>{index}</code>/<code>{duration}</code>/<code>{title}</code>/<code>{session}</code>
    </div>
</div>
`;

// 硬件矩阵展示的全量编码器列表（与后端 _ENCODER_MAP 保持一致）。
const HW_CANDIDATES = [
    "h264_nvenc", "hevc_nvenc", "h264_qsv", "hevc_qsv",
    "h264_amf", "hevc_amf", "h264_videotoolbox",
];

/** 渲染 FFmpeg 面板。 */
function renderFf(root, info) {
    const set = (k, v) => {
        const el = root.querySelector(`#ff-kv [data-k="${k}"]`);
        if (el) el.textContent = v == null ? "-" : String(v);
    };
    set("ffmpeg", info.ffmpeg);
    set("ffprobe", info.ffprobe);
    set("version", info.version);
    set("source", info.source);
}

/** 渲染硬件矩阵。 */
function renderHw(root, hw) {
    const box = root.querySelector("#hw-matrix");
    const sum = root.querySelector("#hw-summary");
    if (!box || !sum) return;
    box.innerHTML = "";
    const available = new Set(hw.encoders || []);
    const preferred = hw.preferred || "";
    const cpuFallback = hw.cpu_fallback === true;
    const gpu = (hw.gpu_names || []).join(", ") || "未识别";
    sum.textContent = `${hw.description || ""}｜可用硬件编码器 ${available.size} 个｜` +
        `首选 H.264: ${preferred || "libx264 (CPU)"}｜GPU: ${gpu}｜` +
        `CPU 兜底: ${cpuFallback ? "libx264 可用" : "未检测到 libx264"}`;
    HW_CANDIDATES.forEach((k) => {
        const ok = available.has(k);
        const div = document.createElement("div");
        div.className = "hw-cell";
        div.dataset.avail = ok ? "yes" : "no";
        div.innerHTML = `<span class="name">${k}</span>` +
            `<span class="val">${ok ? (k === preferred ? "可用 (首选)" : "可用") : "不可用"}</span>`;
        box.appendChild(div);
    });
}

/** 加载 FFmpeg + 硬件面板。 */
async function loadFfAndHw(root, force = false) {
    try {
        const ff = await api.getFfmpegInfo(force);
        renderFf(root, ff);
    } catch (e) {
        toastError(`FFmpeg 探测失败: ${e.message}`);
        renderFf(root, { ffmpeg: "未找到", ffprobe: "未找到", version: "-", source: "-" });
    }
    try {
        const hw = await api.getHardwareInfo(force);
        renderHw(root, hw);
    } catch (e) {
        toastError(`硬件探测失败: ${e.message}`);
    }
}

// 表单 key -> DOM id 映射，便于批量绑定。
const FIELD_MAP = {
    "obs.host": { id: "obs-host", kind: "text" },
    "obs.port": { id: "obs-port", kind: "int" },
    "obs.password": { id: "obs-password", kind: "text" },
    "obs.auto_connect": { id: "obs-auto", kind: "bool" },
    "ffmpeg.custom_path": { id: "ff-custom", kind: "text" },
    "ffmpeg.font_file": { id: "ff-font", kind: "text" },
    "hw.acceleration_enabled": { id: "hw-enabled", kind: "bool" },
    "hw.render_mode": { id: "hw-mode", kind: "text" },
    "hw.max_concurrency": { id: "hw-concurrency", kind: "int" },
    "timer.duration_minutes": { id: "tm-duration", kind: "int" },
    "timer.prewarn_seconds": { id: "tm-prewarn", kind: "int" },
    "timer.on_timeout": { id: "tm-ontimeout", kind: "text" },
    "timer.loop_enabled": { id: "tm-loop", kind: "bool" },
    "timer.loop_rest_seconds": { id: "tm-rest", kind: "int" },
    "timer.loop_max_segments": { id: "tm-max", kind: "int" },
    "reminder.light_enabled": { id: "rm-light", kind: "bool" },
    "reminder.strong_enabled": { id: "rm-strong", kind: "bool" },
    "reminder.system_toast": { id: "rm-toast", kind: "bool" },
    "reminder.sound_enabled": { id: "rm-sound", kind: "bool" },
    "reminder.sound_file": { id: "rm-sound-file", kind: "text" },
    "output.root_dir": { id: "out-root", kind: "text" },
    "output.naming_template": { id: "out-tmpl", kind: "text" },
    "output.archive_by_date": { id: "out-archive", kind: "bool" },
    "logging.level": { id: "log-level", kind: "text" },
};

/** 将 settings 字典填入表单。 */
function fillForm(root, s) {
    for (const [key, spec] of Object.entries(FIELD_MAP)) {
        const el = root.querySelector(`#${spec.id}`);
        if (!el) continue;
        const v = s[key];
        if (spec.kind === "bool") el.checked = Boolean(v);
        else if (spec.kind === "int") el.value = String(v ?? 0);
        else el.value = v ?? "";
    }
}

/** 从表单读取 payload（仅返回 schema 内已知字段）。 */
function readForm(root) {
    const payload = {};
    for (const [key, spec] of Object.entries(FIELD_MAP)) {
        const el = root.querySelector(`#${spec.id}`);
        if (!el) continue;
        if (spec.kind === "bool") payload[key] = Boolean(el.checked);
        else if (spec.kind === "int") payload[key] = Number(el.value);
        else payload[key] = String(el.value ?? "");
    }
    return payload;
}

/** 加载全部设置。 */
async function loadAll(root) {
    try {
        const s = await api.getSettings();
        fillForm(root, s);
    } catch (e) {
        toastError(`加载设置失败: ${e.message}`);
    }
}

/** 弹出文件/目录选择器并写回 input value。 */
async function pickPath(root, targetId, opts) {
    try {
        const res = await api.pickFile(opts.mode, opts.fileTypes || null, opts.saveFilename || "");
        if (!res || !res.selected) return;
        const val = Array.isArray(res.selected) ? res.selected[0] : res.selected;
        const el = root.querySelector(`#${targetId}`);
        if (el) el.value = val;
    } catch (e) {
        toastError(`选择失败: ${e.message}`);
    }
}

/** 绑定所有事件。 */
function wire(root) {
    root.querySelector("#btn-obs-connect").addEventListener("click", async () => {
        const host = root.querySelector("#obs-host").value.trim();
        const port = Number(root.querySelector("#obs-port").value);
        const password = root.querySelector("#obs-password").value;
        const auto = root.querySelector("#obs-auto").checked;
        try {
            await api.updateSettings({
                "obs.host": host, "obs.port": port,
                "obs.password": password, "obs.auto_connect": auto,
            });
            await api.obsReconnect(host, port, password);
            toastOk("已发起连接，请稍候…");
        } catch (e) {
            toastError(`连接失败: ${e.message}`);
        }
    });
    root.querySelector("#btn-obs-refresh").addEventListener("click", async () => {
        try {
            const s = await api.obsStatus();
            toastOk(`OBS ${s.connected ? "已连接" : "未连接"}`);
        } catch (e) { toastError(e.message); }
    });
    root.querySelector("#btn-ff-save").addEventListener("click", async () => {
        const custom = root.querySelector("#ff-custom").value.trim();
        const font = root.querySelector("#ff-font").value.trim();
        try {
            await api.updateSettings({ "ffmpeg.custom_path": custom, "ffmpeg.font_file": font });
            await loadFfAndHw(root, true);
            toastOk("FFmpeg 环境已更新");
        } catch (e) { toastError(`保存失败: ${e.message}`); }
    });
    root.querySelector("#btn-ff-pick-bin").addEventListener("click", () =>
        pickPath(root, "ff-custom", { mode: "open", fileTypes: ["Executables (*.exe)"] }));
    root.querySelector("#btn-ff-pick-font").addEventListener("click", () =>
        pickPath(root, "ff-font", { mode: "open", fileTypes: ["Fonts (*.ttf;*.ttc;*.otf)"] }));
    root.querySelector("#btn-rm-pick").addEventListener("click", () =>
        pickPath(root, "rm-sound-file", { mode: "open", fileTypes: ["WAV (*.wav)"] }));
    root.querySelector("#btn-out-pick").addEventListener("click", () =>
        pickPath(root, "out-root", { mode: "folder" }));
    root.querySelector("#btn-save-all").addEventListener("click", async () => {
        try {
            const payload = readForm(root);
            await api.updateSettings(payload);
            toastOk("全部设置已保存");
        } catch (e) { toastError(`保存失败: ${e.message}`); }
    });
    root.querySelector("#btn-reload").addEventListener("click", () => loadAll(root));
}

/** 挂载设置视图。 */
export function mount(root) {
    root.innerHTML = HTML;
    wire(root);
    loadAll(root);
    loadFfAndHw(root, false);
    return { refresh: () => { loadAll(root); loadFfAndHw(root, true); } };
}
