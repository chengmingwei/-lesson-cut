# -*- coding: utf-8 -*-
"""FFmpeg 单次渲染引擎单元测试。

覆盖：
- crop_builder：首尾裁剪、区域裁剪、参数越界；
- silence_builder：stderr 解析、filter 生成；
- compose_builder：xfade offset 动态计算、参数对齐；
- watermark_builder：九宫格位置、drawtext 描边强制、多水印链；
- compress_builder：CRF 档位、目标体积码率公式、硬件/软件编码器切换；
- command_assembler：全开关组合的最终指令结构。
"""

from __future__ import annotations

import pytest

from app.ffmpeg_engine import (
    ComposeSpec, CompressSpec, CropSpec, ImageWatermark, RenderSpec,
    SilenceSpec, TextWatermark, WatermarkSpec,
    assemble, build_compose_chains, build_crop_chains, build_encode_args,
    build_silence_chains, build_watermark_chains, calc_offsets,
    calc_target_bitrate,
)
from app.ffmpeg_engine.silence_builder import _parse_stderr_ranges
from app.utils.exceptions import ValidationError


# ================================================================
# crop_builder
# ================================================================

def test_crop_head_tail_generates_video_and_audio_chains() -> None:
    spec = CropSpec(head_seconds=3, tail_seconds=5)
    chains = build_crop_chains(
        spec, duration=100.0,
        in_v="[0:v]", in_a="[0:a]", out_v="[cv]", out_a="[ca]",
        has_audio=True,
    )
    assert len(chains) == 2
    v_chain = chains[0]
    a_chain = chains[1]
    assert v_chain.startswith("[0:v]")
    assert v_chain.endswith("[cv]")
    assert "select='not(between(t,0,3))'" in v_chain
    assert "select='not(between(t,95,100))'" in v_chain
    assert "setpts=PTS-STARTPTS" in v_chain
    assert "aselect='not(between(t,0,3))'" in a_chain
    assert "asetpts=PTS-STARTPTS" in a_chain


def test_crop_region_only_no_time_trim() -> None:
    spec = CropSpec(region=(0, 0, 1280, 720))
    chains = build_crop_chains(
        spec, duration=60.0,
        in_v="[0:v]", in_a="[0:a]", out_v="[cv]", out_a="[ca]",
        has_audio=True,
    )
    assert len(chains) == 1
    assert "crop=w=1280:h=720:x=0:y=0" in chains[0]


def test_crop_region_plus_time_trim_uses_intermediate_label() -> None:
    spec = CropSpec(head_seconds=2, tail_seconds=2, region=(10, 20, 800, 600))
    chains = build_crop_chains(
        spec, duration=30.0,
        in_v="[0:v]", in_a="[0:a]", out_v="[cv]", out_a="[ca]",
        has_audio=True,
    )
    # 视频链 2 段 + 音频链 1 段
    assert len(chains) == 3
    assert "crop=w=800:h=600:x=10:y=20" in chains[0]
    assert "[cr_v]" in chains[0] and "[cr_v]" in chains[1]


def test_crop_rejects_head_plus_tail_over_duration() -> None:
    spec = CropSpec(head_seconds=10, tail_seconds=15)
    with pytest.raises(ValidationError):
        build_crop_chains(
            spec, duration=20.0, in_v="[0:v]", in_a="[0:a]",
            out_v="[cv]", out_a="[ca]", has_audio=True,
        )


def test_crop_rejects_negative_head() -> None:
    with pytest.raises(ValidationError):
        build_crop_chains(
            CropSpec(head_seconds=-1),
            duration=10.0, in_v="[0:v]", in_a="[0:a]",
            out_v="[cv]", out_a="[ca]", has_audio=True,
        )


# ================================================================
# silence_builder
# ================================================================

def test_silence_parse_stderr_pairs() -> None:
    stderr = (
        "[silencedetect @ 0x00] silence_start: 1.2\n"
        "[silencedetect @ 0x00] silence_end: 4.5 | silence_duration: 3.3\n"
        "[silencedetect @ 0x00] silence_start: 10\n"
        "[silencedetect @ 0x00] silence_end: 13.8 | silence_duration: 3.8\n"
    )
    ranges = _parse_stderr_ranges(stderr)
    assert ranges == [(1.2, 4.5), (10.0, 13.8)]


def test_silence_parse_incomplete_dropped() -> None:
    stderr = "silence_start: 1.0\nsilence_start: 5.0\nsilence_end: 6.0\n"
    ranges = _parse_stderr_ranges(stderr)
    assert ranges == [(1.0, 6.0)]


def test_silence_builder_produces_select_expressions() -> None:
    spec = SilenceSpec(ranges=[(1.2, 4.5), (10.0, 13.8)])
    chains = build_silence_chains(
        spec, in_v="[cv]", in_a="[ca]", out_v="[sv]", out_a="[sa]", has_audio=True,
    )
    assert len(chains) == 2
    joined_expr = "not(between(t,1.2,4.5))*not(between(t,10,13.8))"
    assert joined_expr in chains[0]
    assert "aselect='" in chains[1] and joined_expr in chains[1]


def test_silence_builder_empty_returns_empty() -> None:
    assert build_silence_chains(
        SilenceSpec(), "[cv]", "[ca]", "[sv]", "[sa]", has_audio=True,
    ) == []


# ================================================================
# compose_builder
# ================================================================

def test_compose_calc_offsets_intro_and_outro() -> None:
    spec = ComposeSpec(
        intro_path="intro.mp4", outro_path="outro.mp4",
        transition_seconds=1.0, intro_duration=10.0, outro_duration=5.0,
    )
    intro_off, outro_off = calc_offsets(spec, main_net_duration=55.0)
    # 与 PRD 八.1 示例一致：offset 分别为 intro_dur-transition 与 intro+main-transition
    assert intro_off == 9.0
    assert outro_off == 64.0


def test_compose_calc_offsets_only_intro() -> None:
    spec = ComposeSpec(intro_path="i.mp4", intro_duration=8.0, transition_seconds=1.0)
    intro_off, outro_off = calc_offsets(spec, main_net_duration=30.0)
    assert intro_off == 7.0
    assert outro_off == -1.0


def test_compose_scale_align_chain_contains_required_filters() -> None:
    spec = ComposeSpec(
        intro_path="i.mp4", outro_path="o.mp4",
        intro_duration=10.0, outro_duration=5.0, transition_seconds=1.0,
        target_width=1920, target_height=1080, target_fps=30,
    )
    chains = build_compose_chains(
        spec, main_net_duration=55.0,
        main_v_label="[main_v]", main_a_label="[main_a]",
        intro_v_input="[0:v]", intro_a_input="[0:a]",
        outro_v_input="[2:v]", outro_a_input="[2:a]",
        final_v_label="[final_v]", final_a_label="[final_a]",
        has_audio=True,
    )
    # 至少要有 intro/main/outro 各自的对齐 + 两次 xfade + 音频 concat
    joined = ";".join(chains)
    assert "scale=1920:1080:force_original_aspect_ratio=decrease" in joined
    assert "pad=1920:1080:(ow-iw)/2:(oh-ih)/2" in joined
    assert "setsar=1" in joined
    assert "fps=30" in joined
    assert "xfade=transition=fade:duration=1:offset=9" in joined
    assert "xfade=transition=fade:duration=1:offset=64" in joined
    assert "concat=n=3:v=0:a=1" in joined
    assert "[final_v]" in joined
    assert "[final_a]" in joined


def test_compose_rejects_intro_shorter_than_transition() -> None:
    spec = ComposeSpec(
        intro_path="i.mp4", intro_duration=0.5, transition_seconds=1.0,
    )
    with pytest.raises(ValidationError):
        build_compose_chains(
            spec, main_net_duration=10.0,
            main_v_label="[main_v]", main_a_label="[main_a]",
            intro_v_input="[0:v]", intro_a_input="[0:a]",
            outro_v_input="", outro_a_input="",
            final_v_label="[fv]", final_a_label="[fa]", has_audio=True,
        )


# ================================================================
# watermark_builder
# ================================================================

def test_watermark_image_only_generates_scale_and_overlay() -> None:
    spec = WatermarkSpec(image=ImageWatermark(
        path="logo.png", scale=0.4, opacity=0.7, position="bottom_right",
        margin_x=20, margin_y=20,
    ))
    chains = build_watermark_chains(
        spec, base_v="[v_in]", final_v="[final_v]",
        image_input_v="[3:v]", default_font="",
    )
    assert len(chains) == 2
    assert "scale=iw*0.4:ih*0.4" in chains[0]
    assert "format=rgba" in chains[0]
    assert "colorchannelmixer=aa=0.7" in chains[0]
    assert "overlay=x=W-w-20:y=H-h-20" in chains[1]
    assert chains[1].endswith("[final_v]")


def test_watermark_text_enforces_border() -> None:
    spec = WatermarkSpec(text=TextWatermark(
        text="版权所有", font_size=24, font_color="white",
        position="bottom_left", margin_x=20, margin_y=20,
    ))
    chains = build_watermark_chains(
        spec, base_v="[v_in]", final_v="[final_v]",
        image_input_v="", default_font="C:/Windows/Fonts/msyh.ttc",
    )
    assert len(chains) == 1
    text_chain = chains[0]
    assert "drawtext=" in text_chain
    assert "borderw=2" in text_chain
    assert "bordercolor=black" in text_chain
    # drawtext 中的 ':' 需要转义，避免与参数分隔符冲突
    assert "fontfile='C\\:/Windows/Fonts/msyh.ttc'" in text_chain


def test_watermark_image_plus_text_chained_via_wm_v() -> None:
    spec = WatermarkSpec(
        image=ImageWatermark(path="logo.png"),
        text=TextWatermark(text="LessonCut"),
    )
    chains = build_watermark_chains(
        spec, base_v="[v_in]", final_v="[final_v]",
        image_input_v="[3:v]", default_font="",
    )
    assert len(chains) == 3
    # 中间衔接标签
    joined = ";".join(chains)
    assert "[wm_v]" in joined


def test_watermark_rejects_bad_position() -> None:
    spec = WatermarkSpec(image=ImageWatermark(path="l.png", position="bogus"))
    with pytest.raises(ValidationError):
        build_watermark_chains(spec, "[v]", "[fv]", "[3:v]", "")


# ================================================================
# compress_builder
# ================================================================

def test_compress_target_bitrate_formula() -> None:
    # 200MB / 600s - 128kbps -> ~ 2603 kbps
    v_kbps, maxrate, bufsize = calc_target_bitrate(200.0, 600.0, 128)
    assert v_kbps == 2603
    assert maxrate == round(2603 * 1.2)
    assert bufsize == round(2603 * 2)


def test_compress_target_bitrate_clamped_lower_bound() -> None:
    # 极端小体积，负码率被夹紧到 200
    v_kbps, _, _ = calc_target_bitrate(1.0, 3600.0, 128)
    assert v_kbps == 200


def test_compress_encoder_uses_hw_when_enabled() -> None:
    spec = CompressSpec(mode="crf", crf_level="balanced")
    args = build_encode_args(spec, duration=100.0, hw_encoder="h264_nvenc", hw_enabled=True)
    assert "-c:v" in args
    assert args[args.index("-c:v") + 1] == "h264_nvenc"
    # NVENC 走 -cq 而不是 -crf
    assert "-cq" in args
    # 音频 aac 128k + async 1
    assert "aac" in args and "128k" in args and "-async" in args


def test_compress_fallback_to_libx264_when_hw_disabled() -> None:
    spec = CompressSpec(mode="crf", crf_level="high")
    args = build_encode_args(spec, 100.0, hw_encoder="h264_nvenc", hw_enabled=False)
    assert args[args.index("-c:v") + 1] == "libx264"
    assert "-crf" in args
    assert args[args.index("-crf") + 1] == "20"


def test_compress_target_size_mode_sets_bv_and_maxrate() -> None:
    spec = CompressSpec(mode="target_size", target_size_mb=200, audio_bitrate=128)
    args = build_encode_args(spec, duration=600.0, hw_encoder="h264_nvenc", hw_enabled=True)
    assert "-b:v" in args
    idx = args.index("-b:v") + 1
    assert args[idx].endswith("k")
    assert "-maxrate" in args and "-bufsize" in args
    # NVENC target_size 使用 multipass fullres 近似双 pass
    assert "-multipass" in args


def test_compress_rejects_invalid_target_size() -> None:
    spec = CompressSpec(mode="target_size", target_size_mb=0)
    with pytest.raises(ValidationError):
        build_encode_args(spec, 100.0, "h264_nvenc", True)


# ================================================================
# command_assembler
# ================================================================

def _make_full_spec() -> RenderSpec:
    return RenderSpec(
        source_path="/tmp/main.mp4",
        output_path="/tmp/out.mp4",
        duration=120.0,
        width=1920, height=1080, fps=30.0, has_audio=True,
        crop=CropSpec(head_seconds=3, tail_seconds=3, region=(0, 0, 1920, 1080)),
        silence=SilenceSpec(ranges=[(30.0, 33.0)]),
        compose=ComposeSpec(
            intro_path="/tmp/intro.mp4", outro_path="/tmp/outro.mp4",
            transition_seconds=1.0, intro_duration=10.0, outro_duration=5.0,
            target_width=1920, target_height=1080, target_fps=30,
        ),
        watermark=WatermarkSpec(
            image=ImageWatermark(path="/tmp/logo.png", opacity=0.7, scale=0.4),
            text=TextWatermark(text="版权所有 禁止外传", font_size=24),
        ),
        compress=CompressSpec(mode="target_size", target_size_mb=200, audio_bitrate=128),
        hw_encoder="h264_nvenc", hw_enabled=True,
        font_file="C:/Windows/Fonts/msyh.ttc",
    )


def test_assemble_full_pipeline_structure() -> None:
    spec = _make_full_spec()
    result = assemble(spec)
    args = result.args
    expr = result.filter_expr
    # 输入顺序：intro(0), main(1), outro(2), logo(3)
    input_paths = [args[i + 1] for i, x in enumerate(args) if x == "-i"]
    assert input_paths == [
        spec.compose.intro_path, spec.source_path,
        spec.compose.outro_path, spec.watermark.image.path,
    ]
    # 必须包含 -filter_complex 与 -map
    assert "-filter_complex" in args
    assert args.count("-map") == 2
    # 滤镜表达式应覆盖 crop/silence/compose/watermark 关键片段
    assert "crop=w=1920:h=1080:x=0:y=0" in expr
    assert "select='not(between(t,0,3))'" in expr
    assert "aselect='not(between(t,30,33))'" in expr
    assert "xfade=transition=fade:duration=1:offset=9" in expr
    assert "overlay=x=W-w-20:y=H-h-20" in expr
    assert "drawtext=" in expr and "borderw=2" in expr
    # 硬件编码器
    assert "h264_nvenc" in args
    # 末尾 tmp 输出 & progress pipe
    assert result.tmp_output.endswith(".tmp.mp4")
    assert "-progress" in args and args[-2] == "-progress" or "pipe:1" in args


def test_assemble_no_compose_no_watermark_minimal() -> None:
    spec = RenderSpec(
        source_path="/tmp/main.mp4", output_path="/tmp/out.mp4",
        duration=60.0, width=1280, height=720, fps=30.0, has_audio=True,
        crop=CropSpec(head_seconds=2), compress=CompressSpec(crf_level="balanced"),
        hw_encoder="", hw_enabled=False,
    )
    result = assemble(spec)
    args = result.args
    # 唯一输入
    assert args.count("-i") == 1
    # 走 libx264 兜底
    assert "libx264" in args
    # 音频保留
    assert "aac" in args


def test_assemble_target_size_pipeline_computes_bitrate() -> None:
    spec = RenderSpec(
        source_path="/tmp/main.mp4", output_path="/tmp/out.mp4",
        duration=600.0, width=1920, height=1080, fps=30.0, has_audio=True,
        compress=CompressSpec(mode="target_size", target_size_mb=200, audio_bitrate=128),
        hw_encoder="h264_nvenc", hw_enabled=True,
    )
    result = assemble(spec)
    # 应该出现具体码率 kbps
    joined = " ".join(result.args)
    assert "-b:v" in joined
    assert "k" in joined  # kbps


def test_assemble_rejects_empty_paths() -> None:
    with pytest.raises(ValidationError):
        assemble(RenderSpec(
            source_path="", output_path="/tmp/out.mp4",
            duration=10.0, width=1, height=1, fps=25.0, has_audio=False,
        ))
