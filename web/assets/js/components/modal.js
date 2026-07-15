// 强提醒模态窗组件：全屏遮罩 + 卡片，含"知道了"按钮。
// 用法：showReminderModal({ title, message, actionLabel, onAction });

let currentEl = null;

/**
 * 关闭当前模态（若存在）。
 */
export function closeReminderModal() {
    if (currentEl) {
        currentEl.remove();
        currentEl = null;
    }
}

/**
 * 显示强提醒模态。
 * 若前一条尚未关闭，则替换为新内容。
 * @param {{title:string,message:string,actionLabel?:string,onAction?:()=>void,extra?:object}} opts
 */
export function showReminderModal(opts) {
    closeReminderModal();
    const wrap = document.createElement("div");
    wrap.className = "modal-mask";
    wrap.setAttribute("role", "dialog");
    wrap.setAttribute("aria-modal", "true");

    const card = document.createElement("div");
    card.className = "modal-card";

    const title = document.createElement("div");
    title.className = "modal-title";
    title.textContent = opts.title || "提醒";

    const msg = document.createElement("div");
    msg.className = "modal-message";
    msg.textContent = opts.message || "";

    const meta = document.createElement("div");
    meta.className = "modal-meta";
    if (opts.extra && typeof opts.extra === "object") {
        const bits = [];
        for (const [k, v] of Object.entries(opts.extra)) {
            if (v === undefined || v === null || v === "") continue;
            bits.push(`${k}=${v}`);
        }
        meta.textContent = bits.join("  ·  ");
    }

    const foot = document.createElement("div");
    foot.className = "modal-foot";
    const btn = document.createElement("button");
    btn.className = "btn btn-primary";
    btn.textContent = opts.actionLabel || "知道了";
    btn.addEventListener("click", () => {
        try {
            if (typeof opts.onAction === "function") opts.onAction();
        } finally {
            closeReminderModal();
        }
    });
    foot.appendChild(btn);

    card.appendChild(title);
    card.appendChild(msg);
    if (meta.textContent) card.appendChild(meta);
    card.appendChild(foot);
    wrap.appendChild(card);
    wrap.addEventListener("click", (ev) => {
        if (ev.target === wrap) closeReminderModal();
    });

    document.body.appendChild(wrap);
    currentEl = wrap;
    setTimeout(() => btn.focus(), 30);
}
