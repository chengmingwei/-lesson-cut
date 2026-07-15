# -*- coding: utf-8 -*-
"""settings.py 与 schema.py 单元测试。

覆盖：
- 默认值加载；
- 缺失文件时自动落盘；
- 磁盘损坏时回退默认值；
- update() 校验；
- 非法值拒绝；
- 变更监听回调。
"""

from __future__ import annotations

import json

import pytest

from app.config import schema as schema_mod
from app.config.settings import SettingsStore
from app.utils.exceptions import ValidationError


def test_default_settings_matches_schema():
    """DEFAULT_SETTINGS 应与 SCHEMA 一一对应。"""
    for key, spec in schema_mod.SETTINGS_SCHEMA.items():
        assert schema_mod.DEFAULT_SETTINGS[key] == spec["default"]


def test_validate_settings_fills_missing():
    """未提供的字段应被默认值填充。"""
    result = schema_mod.validate_settings({"timer.duration_minutes": 30})
    assert result["timer.duration_minutes"] == 30
    assert result["obs.host"] == "127.0.0.1"


def test_validate_settings_out_of_range():
    """超过 max 应抛 ValidationError。"""
    with pytest.raises(ValidationError):
        schema_mod.validate_settings({"timer.duration_minutes": 999})


def test_validate_settings_bad_choice():
    """不在 choices 内应抛 ValidationError。"""
    with pytest.raises(ValidationError):
        schema_mod.validate_settings({"timer.on_timeout": "not_a_choice"})


def test_validate_settings_type_mismatch():
    """类型不匹配应抛 ValidationError。"""
    with pytest.raises(ValidationError):
        schema_mod.validate_settings({"timer.duration_minutes": "abc"})


def test_load_creates_file_when_missing(tmp_app_paths):
    """首次加载, 目标文件不存在时应自动落盘默认值。"""
    store = SettingsStore(tmp_app_paths)
    data = store.load()
    assert tmp_app_paths.settings_file.exists()
    assert data["timer.duration_minutes"] == 15


def test_load_recovers_from_corrupt_file(tmp_app_paths):
    """磁盘上的 JSON 损坏时应回退默认值, 不抛异常。"""
    tmp_app_paths.settings_file.write_text("{ not valid json", encoding="utf-8")
    store = SettingsStore(tmp_app_paths)
    data = store.load()
    assert data["obs.host"] == "127.0.0.1"


def test_update_persists_and_notifies(tmp_app_paths):
    """update 应校验、落盘、并触发 listener。"""
    store = SettingsStore(tmp_app_paths)
    store.load()
    calls: list[tuple] = []
    store.add_listener(lambda before, after: calls.append((before["timer.duration_minutes"],
                                                            after["timer.duration_minutes"])))

    result = store.update({"timer.duration_minutes": 42})
    assert result["timer.duration_minutes"] == 42
    on_disk = json.loads(tmp_app_paths.settings_file.read_text(encoding="utf-8"))
    assert on_disk["timer.duration_minutes"] == 42
    assert calls == [(15, 42)]


def test_update_rejects_bad_value(tmp_app_paths):
    """update 中的非法值应抛 ValidationError, 且不落盘。"""
    store = SettingsStore(tmp_app_paths)
    store.load()
    with pytest.raises(ValidationError):
        store.update({"timer.duration_minutes": 0})
    on_disk = json.loads(tmp_app_paths.settings_file.read_text(encoding="utf-8"))
    assert on_disk["timer.duration_minutes"] == 15  # 未变


def test_reset_to_default(tmp_app_paths):
    """reset_to_default 应把已修改的值回到默认。"""
    store = SettingsStore(tmp_app_paths)
    store.load()
    store.update({"timer.duration_minutes": 60, "obs.port": 4467})
    store.reset_to_default()
    assert store.get("timer.duration_minutes") == 15
    assert store.get("obs.port") == 4455


def test_snapshot_is_isolated(tmp_app_paths):
    """snapshot 返回的字典修改不应影响内部状态。"""
    store = SettingsStore(tmp_app_paths)
    store.load()
    snap = store.snapshot()
    snap["timer.duration_minutes"] = 999
    assert store.get("timer.duration_minutes") == 15


def test_atomic_write_survives_when_target_exists(tmp_app_paths):
    """已存在的旧文件应能被原子替换。"""
    tmp_app_paths.settings_file.write_text(
        json.dumps({"timer.duration_minutes": 20}), encoding="utf-8",
    )
    store = SettingsStore(tmp_app_paths)
    data = store.load()
    assert data["timer.duration_minutes"] == 20
    store.update({"timer.duration_minutes": 25})
    on_disk = json.loads(tmp_app_paths.settings_file.read_text(encoding="utf-8"))
    assert on_disk["timer.duration_minutes"] == 25
