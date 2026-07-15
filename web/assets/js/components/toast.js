// 极简 Toast 组件：show(message, level, duration)。

const host = () => document.getElementById("toast-host");
const LEVELS = new Set(["ok", "warn", "error", "info"]);

/**
 * 显示一条 Toast。
 * @param {string} message
 * @param {"ok"|"warn"|"error"|"info"} level
 * @param {number} duration ms
 */
export function toast(message, level = "info", duration = 2600) {
    const box = host();
    if (!box) {
        return;
    }
    const normLevel = LEVELS.has(level) ? level : "info";
    const el = document.createElement("div");
    el.className = "toast";
    el.dataset.level = normLevel;
    el.textContent = String(message ?? "");
    box.appendChild(el);
    window.setTimeout(() => {
        el.style.opacity = "0";
        el.style.transition = "opacity 0.25s";
        window.setTimeout(() => el.remove(), 260);
    }, Math.max(600, duration));
}

export const toastOk = (m, d) => toast(m, "ok", d);
export const toastWarn = (m, d) => toast(m, "warn", d);
export const toastError = (m, d) => toast(m, "error", d);
