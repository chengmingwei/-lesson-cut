// 智能裁剪视图（PRD 4.2.2）：首尾裁剪 + 智能静音切除 + 输出路径。
import { toastError } from "../components/toast.js";
import {
    sourceBlockHtml, wireSourceBlock, readSourceBlock, submitRender,
} from "./render_common.js";

const HTML = `
<div class="render-grid">
    ${sourceBlockHtml("crop")}
    <div class="panel">
        <div class="panel-title">首尾裁剪</div>
        <div class="form-grid">
            <label>开头裁剪(秒)
                <input type="number" min="0" max="600" step="0.5" value="0" data-k="head" />
            </label>
            <label>结尾裁剪(秒)
                <input type="number" min="0" max="600" step="0.5" value="0" data-k="tail" />
            </label>
        </div>
        <div class="hint">按 PRD 4.2.2：先 ffprobe 拿绝对时长，再用 select 表达式在 filter 图中裁剪，避免 -ss/-to 与后续滤镜冲突。</div>
    </div>
    <div class="panel">
        <div class="panel-title">智能静音切除</div>
        <label class="checkbox-row">
            <input type="checkbox" data-k="silence-enabled" />
            <span>启用（自动跳过连续静音段）</span>
        </label>
        <div class="form-grid">
            <label>静音判定(dB)
                <input type="number" min="-60" max="-10" step="1" value="-30" data-k="silence-db" />
            </label>
            <label>连续静音时长(秒)
                <input type="number" min="0.5" max="30" step="0.5" value="3" data-k="silence-dur" />
            </label>
        </div>
        <div class="hint">首次运行 ffmpeg -af silencedetect 解析区间；二次直接塞入主指令 aselect/select。</div>
    </div>
    <div class="panel panel-actions">
        <button class="btn btn-primary" data-act="submit">▶ 提交渲染</button>
    </div>
</div>`;

export function mount(root) {
    root.innerHTML = HTML;
    wireSourceBlock(root, null);
    root.querySelector('[data-act="submit"]').addEventListener("click", () => onSubmit(root));
    return { refresh() {} };
}

function readCropSpec(root) {
    return {
        head_seconds: parseFloat(root.querySelector('[data-k="head"]').value) || 0,
        tail_seconds: parseFloat(root.querySelector('[data-k="tail"]').value) || 0,
    };
}

function readSilenceSpec(root) {
    const enabled = root.querySelector('[data-k="silence-enabled"]').checked;
    return {
        enabled,
        noise_db: parseFloat(root.querySelector('[data-k="silence-db"]').value) || -30,
        duration_seconds: parseFloat(root.querySelector('[data-k="silence-dur"]').value) || 3,
    };
}

async function onSubmit(root) {
    const { source, output } = readSourceBlock(root);
    if (!source || !output) {
        toastError("请先选择源视频与输出路径");
        return;
    }
    const spec = {
        source_path: source,
        output_path: output,
        crop: readCropSpec(root),
        silence: readSilenceSpec(root),
        compress: { enabled: true, mode: "crf", crf_level: "balanced" },
    };
    await submitRender(spec, "智能裁剪");
}
