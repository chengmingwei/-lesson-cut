// 水印叠加视图（PRD 4.2.4）：图片水印(九宫格 + 缩放 + 透明度) + 文字水印(强制描边)。
import { toastError } from "../components/toast.js";
import {
    sourceBlockHtml, wireSourceBlock, readSourceBlock,
    submitRender, pickImage,
} from "./render_common.js";

const POSITIONS = [
    ["top_left", "左上"], ["top_center", "上中"], ["top_right", "右上"],
    ["middle_left", "左中"], ["center", "居中"], ["middle_right", "右中"],
    ["bottom_left", "左下"], ["bottom_center", "下中"], ["bottom_right", "右下"],
];

const posOptions = POSITIONS.map(([v, l]) =>
    `<option value="${v}">${l}</option>`).join("");

const HTML = `
<div class="render-grid">
    ${sourceBlockHtml("watermark")}
    <div class="panel">
        <div class="panel-title">图片水印</div>
        <label class="checkbox-row">
            <input type="checkbox" data-k="img-enabled" />
            <span>启用图片水印</span>
        </label>
        <div class="form-inline">
            <input type="text" data-k="img-path" placeholder="选择 PNG/JPG..." readonly />
            <button class="btn" data-act="pick-img">选择图片</button>
        </div>
        <div class="form-grid">
            <label>位置
                <select data-k="img-pos">${posOptions.replace('value="bottom_right"', 'value="bottom_right" selected')}</select>
            </label>
            <label>缩放(相对原图)
                <input type="number" min="0.1" max="1" step="0.05" value="0.4" data-k="img-scale" />
            </label>
            <label>透明度
                <input type="number" min="0.1" max="1" step="0.05" value="0.8" data-k="img-opacity" />
            </label>
            <label>横向边距(px)
                <input type="number" min="0" max="500" step="1" value="20" data-k="img-mx" />
            </label>
            <label>纵向边距(px)
                <input type="number" min="0" max="500" step="1" value="20" data-k="img-my" />
            </label>
        </div>
    </div>
    <div class="panel">
        <div class="panel-title">文字水印（自动强制描边）</div>
        <label class="checkbox-row">
            <input type="checkbox" data-k="text-enabled" />
            <span>启用文字水印</span>
        </label>
        <label>文字内容
            <input type="text" data-k="text-content" placeholder="例如：LessonCut" />
        </label>
        <div class="form-grid">
            <label>字号(px)
                <input type="number" min="12" max="200" step="1" value="32" data-k="text-size" />
            </label>
            <label>颜色
                <input type="text" value="white" data-k="text-color" />
            </label>
            <label>位置
                <select data-k="text-pos">${posOptions.replace('value="bottom_left"', 'value="bottom_left" selected')}</select>
            </label>
            <label>横向边距
                <input type="number" min="0" max="500" step="1" value="20" data-k="text-mx" />
            </label>
            <label>纵向边距
                <input type="number" min="0" max="500" step="1" value="20" data-k="text-my" />
            </label>
            <label>描边宽度
                <input type="number" min="1" max="10" step="1" value="2" data-k="text-bw" />
            </label>
        </div>
        <div class="hint">按 PRD 强制描边（borderw=2:bordercolor=black），杜绝白底文字不可见。</div>
    </div>
    <div class="panel panel-actions">
        <button class="btn btn-primary" data-act="submit">▶ 提交渲染</button>
    </div>
</div>`;

export function mount(root) {
    root.innerHTML = HTML;
    wireSourceBlock(root, null);
    root.querySelector('[data-act="pick-img"]').addEventListener("click", async () => {
        const p = await pickImage();
        if (p) root.querySelector('[data-k="img-path"]').value = p;
    });
    root.querySelector('[data-act="submit"]').addEventListener("click", () => onSubmit(root));
    return { refresh() {} };
}

function readWatermarkSpec(root) {
    const imgEnabled = root.querySelector('[data-k="img-enabled"]').checked;
    const textEnabled = root.querySelector('[data-k="text-enabled"]').checked;
    return {
        image: imgEnabled ? {
            path: root.querySelector('[data-k="img-path"]').value.trim(),
            position: root.querySelector('[data-k="img-pos"]').value,
            scale: parseFloat(root.querySelector('[data-k="img-scale"]').value),
            opacity: parseFloat(root.querySelector('[data-k="img-opacity"]').value),
            margin_x: parseInt(root.querySelector('[data-k="img-mx"]').value, 10),
            margin_y: parseInt(root.querySelector('[data-k="img-my"]').value, 10),
        } : null,
        text: textEnabled ? {
            text: root.querySelector('[data-k="text-content"]').value,
            font_size: parseInt(root.querySelector('[data-k="text-size"]').value, 10),
            font_color: root.querySelector('[data-k="text-color"]').value.trim() || "white",
            position: root.querySelector('[data-k="text-pos"]').value,
            margin_x: parseInt(root.querySelector('[data-k="text-mx"]').value, 10),
            margin_y: parseInt(root.querySelector('[data-k="text-my"]').value, 10),
            border_width: parseInt(root.querySelector('[data-k="text-bw"]').value, 10),
        } : null,
    };
}

async function onSubmit(root) {
    const { source, output } = readSourceBlock(root);
    if (!source || !output) {
        toastError("请先选择源视频与输出路径");
        return;
    }
    const wm = readWatermarkSpec(root);
    if (!wm.image && !wm.text) {
        toastError("请至少启用一种水印");
        return;
    }
    if (wm.image && !wm.image.path) {
        toastError("请选择图片水印文件");
        return;
    }
    if (wm.text && !wm.text.text.trim()) {
        toastError("请填写文字水印内容");
        return;
    }
    const spec = {
        source_path: source, output_path: output,
        watermark: wm,
        compress: { enabled: true, mode: "crf", crf_level: "balanced" },
    };
    await submitRender(spec, "水印叠加");
}
