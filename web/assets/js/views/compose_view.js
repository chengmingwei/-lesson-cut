// 视频合成视图（PRD 4.2.3）：片头 + 正片 + 片尾 + xfade 转场 + 参数对齐。
import { api, FILE_TYPES } from "../api.js";
import { toastError } from "../components/toast.js";
import {
    sourceBlockHtml, wireSourceBlock, readSourceBlock,
    submitRender,
} from "./render_common.js";

const HTML = `
<div class="render-grid">
    ${sourceBlockHtml("compose")}
    <div class="panel">
        <div class="panel-title">片头 / 片尾</div>
        <div class="form-inline">
            <input type="text" data-k="intro-path" placeholder="选择片头视频(可选)..." readonly />
            <button class="btn" data-act="pick-intro">选择片头</button>
            <button class="btn btn-ghost" data-act="clear-intro">清除</button>
        </div>
        <div class="hint" data-role="intro-info">未选择片头</div>
        <div class="form-inline mt8">
            <input type="text" data-k="outro-path" placeholder="选择片尾视频(可选)..." readonly />
            <button class="btn" data-act="pick-outro">选择片尾</button>
            <button class="btn btn-ghost" data-act="clear-outro">清除</button>
        </div>
        <div class="hint" data-role="outro-info">未选择片尾</div>
    </div>
    <div class="panel">
        <div class="panel-title">转场与对齐</div>
        <div class="form-grid">
            <label>转场类型
                <select data-k="transition">
                    <option value="fade">淡入淡出</option>
                    <option value="cut">硬切</option>
                </select>
            </label>
            <label>转场时长(秒)
                <select data-k="transition-sec">
                    <option value="0.5">0.5</option>
                    <option value="1" selected>1</option>
                    <option value="1.5">1.5</option>
                </select>
            </label>
            <label>统一分辨率宽
                <input type="number" min="360" max="7680" step="2" value="1920" data-k="tw" />
            </label>
            <label>统一分辨率高
                <input type="number" min="360" max="4320" step="2" value="1080" data-k="th" />
            </label>
            <label>统一帧率
                <input type="number" min="15" max="120" step="1" value="30" data-k="tfps" />
            </label>
        </div>
        <div class="hint">首处 xfade offset = 片头 - 转场；末处 = 片头 + 正片净时长 - 转场（由后端根据 ffprobe 结果自动计算）。</div>
    </div>
    <div class="panel panel-actions">
        <button class="btn btn-primary" data-act="submit">▶ 提交渲染</button>
    </div>
</div>`;

export function mount(root) {
    root.innerHTML = HTML;
    wireSourceBlock(root, null);
    wireIntroOutro(root);
    root.querySelector('[data-act="submit"]').addEventListener("click", () => onSubmit(root));
    return { refresh() {} };
}

function wireIntroOutro(root) {
    root.querySelector('[data-act="pick-intro"]').addEventListener("click", () => pickAndProbe(root, "intro"));
    root.querySelector('[data-act="pick-outro"]').addEventListener("click", () => pickAndProbe(root, "outro"));
    root.querySelector('[data-act="clear-intro"]').addEventListener("click", () => clearSlot(root, "intro"));
    root.querySelector('[data-act="clear-outro"]').addEventListener("click", () => clearSlot(root, "outro"));
}

async function pickAndProbe(root, role) {
    try {
        const picked = await api.pickFile("open", FILE_TYPES.video, "");
        if (!picked || !picked.path) return;
        const media = await api.probeFile(picked.path);
        root.querySelector(`[data-k="${role}-path"]`).value = picked.path;
        root.dataset[`${role}Duration`] = String(media.duration || 0);
        root.querySelector(`[data-role="${role}-info"]`).textContent =
            `时长 ${media.duration.toFixed(2)}s · ${media.width}x${media.height}`;
    } catch (err) {
        toastError(`探测 ${role} 失败：${err.message}`);
    }
}

function clearSlot(root, role) {
    root.querySelector(`[data-k="${role}-path"]`).value = "";
    root.dataset[`${role}Duration`] = "0";
    root.querySelector(`[data-role="${role}-info"]`).textContent = `未选择${role === "intro" ? "片头" : "片尾"}`;
}

async function onSubmit(root) {
    const { source, output } = readSourceBlock(root);
    if (!source || !output) {
        toastError("请先选择正片与输出路径");
        return;
    }
    const intro = root.querySelector('[data-k="intro-path"]').value.trim();
    const outro = root.querySelector('[data-k="outro-path"]').value.trim();
    if (!intro && !outro) {
        toastError("片头/片尾至少选择其一");
        return;
    }
    const spec = {
        source_path: source, output_path: output,
        compose: {
            intro_path: intro, outro_path: outro,
            transition: root.querySelector('[data-k="transition"]').value,
            transition_seconds: parseFloat(root.querySelector('[data-k="transition-sec"]').value),
            target_width: parseInt(root.querySelector('[data-k="tw"]').value, 10),
            target_height: parseInt(root.querySelector('[data-k="th"]').value, 10),
            target_fps: parseFloat(root.querySelector('[data-k="tfps"]').value),
            intro_duration: parseFloat(root.dataset.introDuration || "0"),
            outro_duration: parseFloat(root.dataset.outroDuration || "0"),
        },
        compress: { enabled: true, mode: "crf", crf_level: "balanced" },
    };
    await submitRender(spec, "视频合成");
}
