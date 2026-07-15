// 硬件加速压缩视图（PRD 4.2.5）：CRF 档位 / 目标体积 / 硬件优先编码器。
import { api } from "../api.js";
import { toastError, toastOk } from "../components/toast.js";
import {
    sourceBlockHtml, wireSourceBlock, readSourceBlock, submitRender,
} from "./render_common.js";

const HTML = `
<div class="render-grid">
    ${sourceBlockHtml("compress")}
    <div class="panel">
        <div class="panel-title">硬件加速矩阵</div>
        <div class="hint" data-role="hw-desc">检测中...</div>
        <label class="checkbox-row mt8">
            <input type="checkbox" data-k="prefer-hw" checked />
            <span>优先使用硬件编码（关闭则回退 libx264 -preset veryfast）</span>
        </label>
    </div>
    <div class="panel">
        <div class="panel-title">压缩模式</div>
        <div class="form-grid">
            <label>模式
                <select data-k="mode">
                    <option value="crf" selected>CRF 档位</option>
                    <option value="target_size">目标体积</option>
                </select>
            </label>
            <label>CRF 档位
                <select data-k="crf-level">
                    <option value="high">高质量</option>
                    <option value="balanced" selected>均衡</option>
                    <option value="compact">紧凑</option>
                </select>
            </label>
            <label>目标体积(MB)
                <input type="number" min="1" max="20000" step="1" value="500" data-k="target-mb" />
            </label>
            <label>音频码率(kbps)
                <input type="number" min="64" max="320" step="16" value="128" data-k="audio-kbps" />
            </label>
        </div>
        <div class="hint">CRF：h264_nvenc/qsv/amf 用 -cq/-global_quality/-qp；目标体积按 target_mb*8192/duration - audio_kbps 计算并近似两遍。</div>
    </div>
    <div class="panel panel-actions">
        <button class="btn btn-primary" data-act="submit">▶ 提交渲染</button>
    </div>
</div>`;

export function mount(root) {
    root.innerHTML = HTML;
    wireSourceBlock(root, null);
    loadHwInfo(root);
    root.querySelector('[data-act="submit"]').addEventListener("click", () => onSubmit(root));
    return { refresh() {} };
}

async function loadHwInfo(root) {
    try {
        const info = await api.getHardwareInfo(false);
        root.querySelector('[data-role="hw-desc"]').textContent = info.description || "无硬件加速";
    } catch (err) {
        root.querySelector('[data-role="hw-desc"]').textContent = `检测失败：${err.message}`;
    }
}

async function onSubmit(root) {
    const { source, output } = readSourceBlock(root);
    if (!source || !output) {
        toastError("请先选择源视频与输出路径");
        return;
    }
    const mode = root.querySelector('[data-k="mode"]').value;
    const targetMb = parseFloat(root.querySelector('[data-k="target-mb"]').value) || 0;
    if (mode === "target_size" && targetMb <= 0) {
        toastError("目标体积必须大于 0");
        return;
    }
    const spec = {
        source_path: source, output_path: output,
        compress: {
            enabled: true, mode,
            crf_level: root.querySelector('[data-k="crf-level"]').value,
            target_size_mb: targetMb,
            audio_bitrate: parseInt(root.querySelector('[data-k="audio-kbps"]').value, 10),
            prefer_hw: root.querySelector('[data-k="prefer-hw"]').checked,
        },
    };
    await submitRender(spec, "视频压缩");
}
