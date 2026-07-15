# -*- coding: utf-8 -*-
"""command_assembler：单次渲染指令合并主入口。

按 PRD 4.2.1 "单次渲染合并引擎" 核心要求：把 crop / silence / compose /
watermark / compress 五大子模块的 filter 与编码参数动态拼装成一条
``-filter_complex ... -map ... -c:v ...`` FFmpeg 指令，实现 Single-Pass 输出。

关键决策：
- ``compose`` 存在时：input 顺序为 ``intro -> main -> outro -> [watermark]``；
  否则 ``main -> [watermark]``；
- 主视频/主音频经过 ``crop`` → ``silence`` 处理后再送入 ``compose``；
- ``watermark`` 是最后一级视频链；
- 输出文件写入 ``.tmp`` 临时后缀，由 runner 在成功后 rename。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..utils.exceptions import ValidationError
from ..utils.logger import get_logger
from .compose_builder import build_compose_chains
from .compress_builder import build_encode_args
from .crop_builder import build_crop_chains
from .filter_builder import FilterGraph
from .silence_builder import build_silence_chains
from .spec import RenderSpec
from .watermark_builder import build_watermark_chains

_LOG = get_logger("ffmpeg.assemble")


@dataclass
class AssembledCommand:
    """assemble 输出结果。

    :ivar args:        ffmpeg 命令行参数列表（不含最前面的 ffmpeg 可执行）。
    :ivar filter_expr: 生成的 -filter_complex 表达式（可能为空字符串）。
    :ivar tmp_output:  实际写入的临时文件路径（``.tmp.mp4``）。
    :ivar final_v:     最终视频 map 标签。
    :ivar final_a:     最终音频 map 标签（无音频时为空串）。
    """

    args: list[str]
    filter_expr: str
    tmp_output: str
    final_v: str
    final_a: str


def _tmp_output_path(output_path: str) -> str:
    """生成临时输出文件路径。"""
    p = Path(output_path)
    return str(p.with_name(p.stem + ".tmp" + p.suffix))


def _validate(spec: RenderSpec) -> None:
    """校验 RenderSpec 顶层字段。"""
    if not spec.source_path or not spec.output_path:
        raise ValidationError("source_path / output_path 不能为空")
    if spec.duration <= 0:
        raise ValidationError("素材时长必须 > 0", detail={"duration": spec.duration})
    if spec.width <= 0 or spec.height <= 0:
        raise ValidationError("素材分辨率必须 > 0", detail={
            "w": spec.width, "h": spec.height,
        })


def _plan_inputs(spec: RenderSpec) -> list[str]:
    """决定 -i 顺序与索引，返回按顺序的输入路径列表。

    索引约定：
    - compose 启用：0=intro, 1=main, 2=outro（若 outro 不存在则跳过），
      随后如启用图片水印则再追加一个图片输入。
    - compose 未启用：0=main，随后图片水印。
    """
    inputs: list[str] = []
    if spec.compose_active():
        c = spec.compose
        assert c is not None
        if c.intro_path:
            inputs.append(c.intro_path)
        inputs.append(spec.source_path)
        if c.outro_path:
            inputs.append(c.outro_path)
    else:
        inputs.append(spec.source_path)
    if spec.watermark is not None and spec.watermark.image is not None:
        inputs.append(spec.watermark.image.path)
    return inputs


def _resolve_indices(spec: RenderSpec, inputs: list[str]) -> dict[str, int]:
    """根据 _plan_inputs 结果回填各角色的输入索引。"""
    idx: dict[str, int] = {}
    cursor = 0
    if spec.compose_active():
        c = spec.compose
        assert c is not None
        if c.intro_path:
            idx["intro"] = cursor
            cursor += 1
        idx["main"] = cursor
        cursor += 1
        if c.outro_path:
            idx["outro"] = cursor
            cursor += 1
    else:
        idx["main"] = cursor
        cursor += 1
    if spec.watermark is not None and spec.watermark.image is not None:
        idx["wm_image"] = cursor
        cursor += 1
    assert cursor == len(inputs)
    return idx


def _main_net_duration(spec: RenderSpec) -> float:
    """估算 main 输入经过裁剪 + 静音后的净时长。"""
    duration = spec.duration
    if spec.crop is not None:
        duration -= spec.crop.head_seconds + spec.crop.tail_seconds
    if spec.silence is not None:
        for start, end in spec.silence.ranges:
            duration -= max(0.0, end - start)
    return max(duration, 0.001)


def _build_main_pre_chains(
    spec: RenderSpec, main_idx: int,
) -> tuple[list[str], str, str]:
    """构建 main 输入的 crop + silence filter 链。

    :returns: (chains, main_v_label, main_a_label) 其中 label 是经过预处理后的输出。
    """
    chains: list[str] = []
    cur_v = f"[{main_idx}:v]"
    cur_a = f"[{main_idx}:a]" if spec.has_audio else "[main_a_null]"
    if not spec.has_audio:
        # 无音轨则补 anullsrc（放在 filter_complex 里更简单）
        chains.append(f"anullsrc=channel_layout=stereo:sample_rate=44100{cur_a}")
    if spec.crop is not None and (spec.crop.has_time_trim or spec.crop.region):
        crop_v = "[main_v_c]"
        crop_a = "[main_a_c]" if spec.has_audio else cur_a
        crop_chains = build_crop_chains(
            spec.crop, spec.duration, cur_v, cur_a, crop_v, crop_a, spec.has_audio,
        )
        chains.extend(crop_chains)
        cur_v = crop_v
        if any(chain.startswith(cur_a) or "aselect" in chain for chain in crop_chains):
            cur_a = crop_a
    if spec.silence is not None and spec.silence.ranges:
        sil_v = "[main_v_s]"
        sil_a = "[main_a_s]"
        sil_chains = build_silence_chains(
            spec.silence, cur_v, cur_a, sil_v, sil_a, spec.has_audio,
        )
        chains.extend(sil_chains)
        cur_v = sil_v
        cur_a = sil_a
    return chains, cur_v, cur_a


def _final_labels(spec: RenderSpec) -> tuple[str, str]:
    """确定最终 map 的 v/a 标签。"""
    final_v = "[final_v]"
    final_a = "[final_a]"
    return final_v, final_a


def _needs_alias(spec: RenderSpec) -> bool:
    """是否需要为原始 main 视频/音频加一个 pass-through alias。"""
    no_crop = spec.crop is None or not (spec.crop.has_time_trim or spec.crop.region)
    no_silence = spec.silence is None or not spec.silence.ranges
    return no_crop and no_silence


def _has_real_filters(spec: RenderSpec) -> bool:
    """是否存在任何真实的 filter需求（crop/silence/compose/watermark）。

    仅为纯压缩时返回 False，让 assemble 跳过 filter_complex，
    避免 null/anull pass-through 链与硬件编码器的典型不兼容。
    """
    if spec.crop is not None and (spec.crop.has_time_trim or spec.crop.region):
        return True
    if spec.silence is not None and spec.silence.ranges:
        return True
    if spec.compose_active():
        return True
    if spec.watermark is not None and (
        spec.watermark.image is not None or spec.watermark.text is not None
    ):
        return True
    return False


def _emit_main_alias(
    spec: RenderSpec, main_idx: int, chains: list[str],
) -> tuple[str, str]:
    """若 main 不经过任何前置处理，则用 null/anull 生成 alias 标签便于下游引用。"""
    v = f"[{main_idx}:v]"
    a = f"[{main_idx}:a]" if spec.has_audio else ""
    if _needs_alias(spec):
        v_alias = "[main_v]"
        chains.append(f"{v}null{v_alias}")
        v = v_alias
        if spec.has_audio:
            a_alias = "[main_a]"
            chains.append(f"{a}anull{a_alias}")
            a = a_alias
        else:
            a_alias = "[main_a]"
            chains.append(
                f"anullsrc=channel_layout=stereo:sample_rate=44100{a_alias}"
            )
            a = a_alias
    return v, a


def _pre_process_main(
    spec: RenderSpec, main_idx: int,
) -> tuple[list[str], str, str]:
    """执行 main 预处理（裁剪+静音），并保证 v/a 都有稳定输出标签。"""
    if _needs_alias(spec):
        chains: list[str] = []
        v, a = _emit_main_alias(spec, main_idx, chains)
        return chains, v, a
    return _build_main_pre_chains(spec, main_idx)


def _emit_compose(
    spec: RenderSpec, chains: list[str], idx: dict[str, int],
    main_v: str, main_a: str, final_v: str, final_a: str,
) -> tuple[str, str]:
    """执行合成阶段并回填最终标签；未启用则直接返回 main_v/main_a。"""
    if not spec.compose_active():
        return main_v, main_a
    c = spec.compose
    assert c is not None
    intro_v = f"[{idx['intro']}:v]" if "intro" in idx else ""
    intro_a = f"[{idx['intro']}:a]" if "intro" in idx else ""
    outro_v = f"[{idx['outro']}:v]" if "outro" in idx else ""
    outro_a = f"[{idx['outro']}:a]" if "outro" in idx else ""
    net = _main_net_duration(spec)
    compose_chains = build_compose_chains(
        c, net, main_v, main_a, intro_v, intro_a, outro_v, outro_a,
        final_v, final_a, has_audio=True,
    )
    chains.extend(compose_chains)
    return final_v, final_a


def _emit_watermark(
    spec: RenderSpec, chains: list[str], idx: dict[str, int],
    base_v: str, final_v: str,
) -> str:
    """执行水印阶段。若无水印，返回 base_v 且不追加链。"""
    if spec.watermark is None or (spec.watermark.image is None and spec.watermark.text is None):
        return base_v
    wm_image_v = f"[{idx['wm_image']}:v]" if "wm_image" in idx else ""
    wm_chains = build_watermark_chains(
        spec.watermark, base_v, final_v, wm_image_v, spec.font_file,
    )
    chains.extend(wm_chains)
    return final_v


def _emit_final_alias(
    chains: list[str], cur_v: str, cur_a: str, final_v: str, final_a: str,
) -> tuple[str, str]:
    """若上游 cur 标签不是 final_v/final_a，则再补一个 null 别名，保证 -map 可指向。"""
    if cur_v != final_v:
        chains.append(f"{cur_v}null{final_v}")
    if cur_a != final_a:
        chains.append(f"{cur_a}anull{final_a}")
    return final_v, final_a


def assemble(spec: RenderSpec) -> AssembledCommand:
    """单次渲染指令合并主入口。

    :param spec: RenderSpec 完整配置。
    :returns:    :class:`AssembledCommand`。
    :raises ValidationError: 顶层字段或子模块参数非法。
    """
    _validate(spec)
    inputs = _plan_inputs(spec)
    idx = _resolve_indices(spec, inputs)
    final_v, final_a = _final_labels(spec)
    tmp_out = _tmp_output_path(spec.output_path)
    # 纯压缩场景：跳过 filter_complex，直接用 -map 0:v -map 0:a? 避免 null filter 引发的硬件编码 0 帧问题
    if not _has_real_filters(spec):
        args = _build_args(spec, inputs, "", final_v, final_a, tmp_out)
        _LOG.info("[assemble] inputs=%d, chains=0 (bypass filter_complex), out=%s",
                  len(inputs), tmp_out)
        return AssembledCommand(
            args=args, filter_expr="", tmp_output=tmp_out,
            final_v=final_v, final_a=final_a,
        )
    graph = FilterGraph()
    pre_chains, main_v, main_a = _pre_process_main(spec, idx["main"])
    graph.extend(pre_chains)
    cur_v, cur_a = _emit_compose(spec, list_wrap(graph), idx, main_v, main_a, final_v, final_a)
    cur_v = _emit_watermark(spec, list_wrap(graph), idx, cur_v, final_v)
    cur_v, cur_a = _emit_final_alias(list_wrap(graph), cur_v, cur_a, final_v, final_a)
    filter_expr = graph.build()
    args = _build_args(spec, inputs, filter_expr, final_v, final_a, tmp_out)
    _LOG.info(
        "[assemble] inputs=%d, chains=%d, out=%s",
        len(inputs), len(graph), tmp_out,
    )
    return AssembledCommand(
        args=args, filter_expr=filter_expr, tmp_output=tmp_out,
        final_v=final_v, final_a=final_a,
    )


class _GraphListProxy:
    """让 emit_* 系列函数用 list.extend 就能写入 FilterGraph。"""

    def __init__(self, graph: FilterGraph) -> None:
        self._graph = graph

    def extend(self, items: list[str]) -> None:
        """批量追加。"""
        for it in items:
            self._graph.add(it)

    def append(self, item: str) -> None:
        """单条追加。"""
        self._graph.add(item)


def list_wrap(graph: FilterGraph) -> _GraphListProxy:
    """把 FilterGraph 适配为 list 协议供 emit_* 使用。"""
    return _GraphListProxy(graph)


def _build_args(
    spec: RenderSpec,
    inputs: list[str],
    filter_expr: str,
    final_v: str,
    final_a: str,
    tmp_output: str,
) -> list[str]:
    """生成最终的 ffmpeg 命令参数列表。"""
    args: list[str] = ["-hide_banner", "-y"]
    for in_path in inputs:
        args.extend(["-i", in_path])
    if filter_expr:
        args.extend(["-filter_complex", filter_expr])
        args.extend(["-map", final_v, "-map", final_a])
    else:
        # 极端情况：无任何 filter；仅做转码
        main_idx = 0
        args.extend(["-map", f"{main_idx}:v", "-map", f"{main_idx}:a?"])
    if spec.compress is not None:
        args.extend(build_encode_args(
            spec.compress, _main_net_duration(spec), spec.hw_encoder, spec.hw_enabled,
        ))
    else:
        args.extend([
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", "-async", "1",
        ])
    args.extend(["-progress", "pipe:1", tmp_output])
    return args
