// 占位视图（阶段 1 尚未实现的 Tab 使用）。
export function makePlaceholder(name, stage) {
    return {
        mount(root) {
            root.innerHTML = `
                <div class="panel">
                    <div class="panel-title">${name}</div>
                    <p style="color:var(--text-secondary);line-height:1.7">
                        该模块将在 <b>${stage}</b> 阶段交付。
                        当前阶段（阶段 1）仅提供项目骨架、OBS 连接、录制启停与硬件矩阵检测。
                    </p>
                </div>
            `;
            return { refresh() {} };
        },
    };
}
