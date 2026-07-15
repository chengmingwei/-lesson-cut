// 前端事件总线：Python 侧通过 window.__lc_bus__.emit(event, payload) 推送事件。
// 使用最小实现，支持通配 "*" 订阅。

const listeners = new Map(); // event -> Set<fn>
const wildcards = new Set();

function on(event, handler) {
    if (typeof handler !== "function") {
        return () => {};
    }
    if (event === "*") {
        wildcards.add(handler);
        return () => wildcards.delete(handler);
    }
    if (!listeners.has(event)) {
        listeners.set(event, new Set());
    }
    listeners.get(event).add(handler);
    return () => {
        const set = listeners.get(event);
        if (set) {
            set.delete(handler);
        }
    };
}

function off(event, handler) {
    if (event === "*") {
        wildcards.delete(handler);
        return;
    }
    const set = listeners.get(event);
    if (set) {
        set.delete(handler);
    }
}

function emit(event, payload) {
    const set = listeners.get(event);
    if (set) {
        for (const fn of Array.from(set)) {
            safeCall(fn, event, payload);
        }
    }
    for (const fn of Array.from(wildcards)) {
        safeCall(fn, event, payload);
    }
}

function safeCall(fn, event, payload) {
    try {
        fn(payload, event);
    } catch (err) {
        console.warn("[bus] handler error", event, err);
    }
}

const bus = { on, off, emit };
window.__lc_bus__ = bus;
export default bus;
