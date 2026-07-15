// 进度环组件（SVG）：显示 remaining/total 比例 + 中央剩余时间。
// 用法：
//   const ring = createProgressRing({ size: 220, stroke: 12 });
//   root.appendChild(ring.el);
//   ring.update({ elapsedSeconds, totalSeconds, stateLabel });

const NS = "http://www.w3.org/2000/svg";

/**
 * 格式化秒数为 mm:ss / hh:mm:ss。
 * @param {number} sec
 */
export function formatTime(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    const hh = Math.floor(s / 3600);
    const mm = Math.floor((s % 3600) / 60);
    const ss = s % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return hh > 0 ? `${pad(hh)}:${pad(mm)}:${pad(ss)}` : `${pad(mm)}:${pad(ss)}`;
}

/**
 * 生成 SVG 进度环节点。
 * @param {{size?: number, stroke?: number}} [opt]
 */
export function createProgressRing(opt = {}) {
    const size = opt.size || 220;
    const stroke = opt.stroke || 12;
    const radius = (size - stroke) / 2;
    const cx = size / 2;
    const cy = size / 2;
    const circumference = 2 * Math.PI * radius;

    const wrap = document.createElement("div");
    wrap.className = "progress-ring";
    wrap.style.width = `${size}px`;
    wrap.style.height = `${size}px`;

    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("viewBox", `0 0 ${size} ${size}`);

    const bg = document.createElementNS(NS, "circle");
    bg.setAttribute("cx", String(cx));
    bg.setAttribute("cy", String(cy));
    bg.setAttribute("r", String(radius));
    bg.setAttribute("stroke-width", String(stroke));
    bg.setAttribute("class", "ring-bg");
    bg.setAttribute("fill", "none");

    const fg = document.createElementNS(NS, "circle");
    fg.setAttribute("cx", String(cx));
    fg.setAttribute("cy", String(cy));
    fg.setAttribute("r", String(radius));
    fg.setAttribute("stroke-width", String(stroke));
    fg.setAttribute("class", "ring-fg");
    fg.setAttribute("fill", "none");
    fg.setAttribute("stroke-linecap", "round");
    fg.setAttribute("stroke-dasharray", String(circumference));
    fg.setAttribute("stroke-dashoffset", String(circumference));
    fg.setAttribute("transform", `rotate(-90 ${cx} ${cy})`);

    svg.appendChild(bg);
    svg.appendChild(fg);
    wrap.appendChild(svg);

    const centerBox = document.createElement("div");
    centerBox.className = "ring-center";
    const timeEl = document.createElement("div");
    timeEl.className = "ring-time";
    timeEl.textContent = "--:--";
    const labelEl = document.createElement("div");
    labelEl.className = "ring-label";
    labelEl.textContent = "空闲";
    const totalEl = document.createElement("div");
    totalEl.className = "ring-total";
    totalEl.textContent = "";
    centerBox.appendChild(timeEl);
    centerBox.appendChild(labelEl);
    centerBox.appendChild(totalEl);
    wrap.appendChild(centerBox);

    /**
     * 刷新进度环。
     * @param {{elapsedSeconds:number,totalSeconds:number,stateLabel:string,mode?:"progress"|"rest"}} s
     */
    function update(s) {
        const total = Math.max(1, Number(s.totalSeconds) || 0);
        const done = Math.min(total, Math.max(0, Number(s.elapsedSeconds) || 0));
        const ratio = done / total;
        fg.setAttribute("stroke-dashoffset", String(circumference * (1 - ratio)));
        const remaining = Math.max(0, total - done);
        timeEl.textContent = formatTime(remaining);
        labelEl.textContent = s.stateLabel || "";
        totalEl.textContent = `/ ${formatTime(total)}`;
        wrap.dataset.mode = s.mode || "progress";
    }

    return { el: wrap, update };
}
