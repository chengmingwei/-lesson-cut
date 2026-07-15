# -*- coding: utf-8 -*-
"""filter_builder：``-filter_complex`` 图节点拼装工具。

不做业务判定，只提供组合与命名的最小 API：

- ``FilterGraph.add(chain)`` 追加一条完整 filter 链（分号分隔的一段）。
- ``FilterGraph.build()``    以 ``;`` 连接为最终字符串。
- 提供 ``LabelAllocator``    统一分配 ``[v1]/[a1]`` 等中间标签，防止碰撞。
"""

from __future__ import annotations

from typing import Iterable


class LabelAllocator:
    """中间标签分配器，命名形如 ``v1/v2/... a1/a2/...``。"""

    def __init__(self) -> None:
        self._v_idx: int = 0
        self._a_idx: int = 0

    def video(self) -> str:
        """分配一个视频中间标签，返回带方括号的完整形式。"""
        self._v_idx += 1
        return f"[v{self._v_idx}]"

    def audio(self) -> str:
        """分配一个音频中间标签，返回带方括号的完整形式。"""
        self._a_idx += 1
        return f"[a{self._a_idx}]"


class FilterGraph:
    """有序 filtergraph 累加器。

    调用方按处理顺序 ``add`` 每一段 filter 链，最后 ``build`` 输出串行拼装串。
    """

    def __init__(self) -> None:
        self._chains: list[str] = []

    def add(self, chain: str) -> None:
        """追加一条 filter 链（内部会自动去空格与去多余分号）。"""
        clean = chain.strip().rstrip(";")
        if clean:
            self._chains.append(clean)

    def extend(self, chains: Iterable[str]) -> None:
        """批量追加多条链。"""
        for item in chains:
            self.add(item)

    def build(self) -> str:
        """输出最终 -filter_complex 表达式。"""
        return ";".join(self._chains)

    def is_empty(self) -> bool:
        """当前是否为空图。"""
        return not self._chains

    def __len__(self) -> int:
        """已累加链条数量，便于单测断言。"""
        return len(self._chains)
