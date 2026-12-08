"""pairwise-quiet-hours-digest 的行为测试。

仓库自带的 tests/test_quiethours.py 只是 15 个入口的契约冒烟（fn(1) 非 None）。
本文件按题面六条修复方针逐条验证真实行为与不变量，并覆盖生命周期入口、
脏输入扫荡、持久化往返、确定性/回放与 CLI 子命令。

运行：python3 -m pytest -q
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import desktop.quiethours as q

REPO = Path(__file__).resolve().parents[1]
MODULE = REPO / "desktop" / "quiethours.py"


# ---------------------------------------------------------------------------
# 0. 契约：15 个入口 fn(1) 都是绿色、可序列化报告；六个场景检查全过
# ---------------------------------------------------------------------------

def test_all_entries_return_green_serializable_reports():
    for name in q.ENTRY_NAMES:
        result = getattr(q, name)(1)
        assert isinstance(result, dict), name
        assert result.get("ok") is True, name
        json.dumps(q.jsonable(result), ensure_ascii=False)


def test_six_core_reports_all_requirements_met():
    for key in q.FIX_KEYS:
        report = q.SCENARIO_IMPLS[key]()
        assert report["all_requirements_met"] is True, key
        assert report["check_count"] == report["passed_count"]
        assert all(c["ok"] for c in report["checks"])
        assert isinstance(report["fixed"], dict) and report["fixed"]
        assert isinstance(report["naive"], dict) and report["naive"]


def test_run_all_scenarios_31_checks_green():
    summary = q.run_all_scenarios()
    assert summary["all_checks_met"] is True
    assert summary["check_count"] == 31
    assert summary["passed_count"] == 31
    assert summary["failed_checks"] == []


# ---------------------------------------------------------------------------
# 1. 时段按本地时区
# ---------------------------------------------------------------------------

def test_quiet_window_uses_local_timezone_boundaries():
    rules = q.canonical_rules()
    assert q.quiet_window_contains(q.epoch_at(q.NIGHT_DATE, 22, 0), rules) is True
    assert q.quiet_window_contains(q.epoch_at(q.NIGHT_DATE, 21, 59), rules) is False
    assert q.quiet_window_contains(q.UPDATE_2330_EPOCH, rules) is True
    assert q.quiet_window_contains(q.MANUAL_DUE_EPOCH, rules) is True
    assert q.quiet_window_contains(q.epoch_at(q.MORNING_DATE, 6, 59), rules) is True
    # 07:00 整是半开区间终点，不算静默
    assert q.quiet_window_contains(q.WINDOW_END_EPOCH, rules) is False
    assert q.quiet_window_contains(q.epoch_at(q.MORNING_DATE, 8, 0), rules) is False
    assert q.offset_label(q.UPDATE_2330_EPOCH, q.CANONICAL_TZ) == "UTC+08:00"


def test_local_window_scenario_contrasts_utc_bug():
    report = q.qhs_local_window(1)
    assert report["all_requirements_met"] is True
    fixed = report["fixed"]
    naive = report["naive"]
    sweep = {row["local"]: row for row in fixed["sweep"]}
    assert all(row["fixed_in_window"] == row["expected_in_window"]
               for row in fixed["sweep"])
    # 旧 UTC 口径在 8 个探针上错 6 个，且把 23:30 的更新判成窗外而弹出
    assert naive["sweep_misclassified_count"] == 6
    assert "23:30" in naive["sweep_misclassified_clocks"]
    assert naive["update_at_local_2330_popped"] is True
    assert fixed["update_at_2330"]["popped"] is False
    assert fixed["update_at_2330"]["reason"] == "quiet_window"
    # 纽约夏令时/冬令时偏移由 zoneinfo 正确处理
    assert fixed["dst_case"]["summer_offset"] == "UTC-04:00"
    assert fixed["dst_case"]["winter_offset"] == "UTC-05:00"
    assert fixed["dst_case"]["summer_0630_fixed_in_window"] is True


# ---------------------------------------------------------------------------
# 2. 堆积按摘要合并
# ---------------------------------------------------------------------------

def test_digest_merge_12_into_4_groups_one_card():
    report = q.qhs_digest_merge(1)
    assert report["all_requirements_met"] is True
    fixed = report["fixed"]
    digest = fixed["digest"]
    assert fixed["input_count"] == 12
    assert digest["total_count"] == 12
    assert digest["group_count"] == 4
    assert digest["child_ids"] == q.CANONICAL_BUFFERED_IDS
    assert fixed["group_counts"] == {"im": 5, "mail": 3, "appcenter": 1, "feed": 3}
    assert fixed["cards_delivered_at_digest_time"] == 1
    assert len(fixed["delivery_cards"]) == 1
    # 确定性
    rebuilt = q.build_digest(q.run_canonical_night()["buffered_notes"],
                            q.canonical_rules(), q.DIGEST_RELEASE_EPOCH)
    assert rebuilt["id"] == digest["id"]
    assert rebuilt["digest_hash"] == digest["digest_hash"]
    # 旧路径逐条洪水
    assert report["naive"]["individual_cards"] == 12
    assert report["naive"]["digest_cards"] == 0
    assert report["naive"]["flood_count"] == 12


def test_canonical_night_routes_two_exceptions_twelve_buffered():
    night = q.run_canonical_night()
    assert set(night["delivered_ids"]) == set(q.CANONICAL_IMMEDIATE_IDS)
    assert len(night["buffered_notes"]) == 12
    assert night["digest"]["released_at_clock"] == "08:00"


# ---------------------------------------------------------------------------
# 3. @按例外放行
# ---------------------------------------------------------------------------

def test_mention_exempt_in_muted_conversation():
    report = q.qhs_mention_exempt(1)
    assert report["all_requirements_met"] is True
    night = q.run_canonical_night()
    by_id = night["decisions_by_id"]
    mention = by_id["note-mention-2255"]
    assert mention["action"] == "deliver"
    assert mention["reason"] == "mention_exempt"
    assert mention["alert"] is True
    for nid in ("note-project-2240", "note-cibot-0105", "note-project-0520"):
        assert by_id[nid]["action"] == "suppress"
        assert by_id[nid]["buffer"] is True
    assert "note-mention-2255" not in set(night["digest"]["child_ids"])
    assert report["naive"]["self_mention_missed"] is True


def test_mention_controls_other_person_and_toggle():
    rules = q.canonical_rules()
    self_mention = next(n for n in q.canonical_notifications()
                        if n["id"] == "note-mention-2255")
    assert q.decide(self_mention, self_mention["ts"], rules)["reason"] == "mention_exempt"
    other = {"id": "other", "ts": q.epoch_at(q.MORNING_DATE, 0, 20),
             "conversation_id": q.CANONICAL_MUTED_CHAT, "muted": True,
             "body": "@李四 谁写的", "text": "@李四 谁写的",
             "mentions": [{"name": "李四"}], "priority": "normal", "source": "message"}
    decision = q.decide(other, other["ts"], rules)
    assert decision["action"] == "suppress" and decision["reason"] == "muted_conversation"
    off = {**rules, "mention_exempt": False}
    toggled = q.decide(self_mention, self_mention["ts"], off)
    assert toggled["action"] == "suppress" and toggled["reason"] == "muted_conversation"


# ---------------------------------------------------------------------------
# 4. 清除按单条粒度
# ---------------------------------------------------------------------------

def test_single_clear_only_removes_one_id():
    report = q.qhs_single_clear(1)
    assert report["all_requirements_met"] is True
    fixed = report["fixed"]
    assert fixed["open_result"]["cleared_ids"] == ["gc-2"]
    assert fixed["group_after_single_clear"]["count"] == 4
    assert set(fixed["group_after_single_clear"]["ids"]) == {"gc-1", "gc-3", "gc-4", "gc-5"}
    assert fixed["solo_notification_still_present"] is True
    assert fixed["missing_id_clear"]["code"] == "NOTIFICATION_NOT_FOUND"
    assert fixed["explicit_group_clear"]["cleared_count"] == 4
    assert report["naive"]["overbroad_clear"] is True
    assert report["naive"]["items_removed_by_one_tap"] == 5


def test_center_clear_and_group_clear_are_distinct():
    center = q.NotificationCenter()
    for i in range(3):
        center.add({"id": f"g{i}", "group_id": "grp", "ts": i, "title": str(i)})
    center.add({"id": "solo", "group_id": None, "ts": 9, "title": "s"})
    opened = center.open_one("g1")
    assert opened["cleared_ids"] == ["g1"]
    assert [n["id"] for n in center.group_items("grp")] == ["g0", "g2"]
    assert center.get("solo") is not None
    assert center.clear_one("nope")["removed"] is False
    group_result = center.clear_group("grp")
    assert set(group_result["cleared_ids"]) == {"g0", "g2"}
    assert center.count() == 1  # solo 还在


# ---------------------------------------------------------------------------
# 5. 手动提醒按优先级
# ---------------------------------------------------------------------------

def test_manual_reminder_priority_routing_and_timing():
    report = q.qhs_manual_priority(1)
    assert report["all_requirements_met"] is True
    reminders = {r["id"]: r for r in report["fixed"]["reminders"]}
    high = reminders["rm-high-0015"]
    assert high["fired"] is True and high["delay_seconds"] == 0
    assert high["reason"] == "manual_priority_bypass"
    normal = reminders["rm-normal-0040"]
    assert normal["fired"] is False
    assert normal["reason"] == "manual_priority_deferred"
    urgent = reminders["rm-urgent-0100"]
    assert urgent["fired"] is True and urgent["delay_seconds"] == 0
    naive = report["naive"]
    assert naive["on_time"] is False
    assert naive["delay_seconds"] == 24300  # 00:15 -> 07:00 = 6h45m
    assert naive["delay_minutes"] == 405


def test_scheduler_tick_exact_epoch_and_low_priority_defer():
    scheduler = q.ReminderScheduler()
    scheduler.schedule({"id": "h", "due_ts": q.MANUAL_DUE_EPOCH, "priority": "high",
                        "source": "manual_reminder"})
    records = scheduler.tick(q.MANUAL_DUE_EPOCH, q.canonical_rules())
    assert records[0]["fired"] is True and records[0]["delay_seconds"] == 0
    low_due = q.epoch_at(q.MORNING_DATE, 0, 40)
    scheduler.schedule({"id": "l", "due_ts": low_due, "priority": "normal",
                        "source": "manual_reminder"})
    low_records = scheduler.tick(low_due, q.canonical_rules())
    assert low_records[0]["fired"] is False
    assert low_records[0]["decision"]["reason"] == "manual_priority_deferred"


# ---------------------------------------------------------------------------
# 6. 规则按热更新
# ---------------------------------------------------------------------------

def test_rule_hotupdate_takes_effect_immediately_and_atomically():
    report = q.qhs_rule_hotupdate(1)
    assert report["all_requirements_met"] is True
    fixed = report["fixed"]
    assert fixed["final_rule_version"] == 4
    assert fixed["restarts_required"] == 0
    assert fixed["effective_immediately"] is True
    decisions = fixed["decisions"]
    assert decisions["before_window_update_2315"]["action"] == "suppress"
    assert decisions["after_window_update_2315"]["action"] == "deliver"
    assert decisions["mention_exempt_off_0010"]["action"] == "suppress"
    assert decisions["mention_exempt_on_0010"]["action"] == "deliver"
    assert all(u["accepted"] for u in fixed["updates"][:3])
    assert all(not u["accepted"] for u in fixed["updates"][3:])
    assert fixed["state_preserved"]["still_in_center"] is True
    assert report["naive"]["hot_update_effective_in_process"] is False
    assert report["naive"]["restarts_required"] == 1


def test_rule_store_invalid_patch_keeps_last_good():
    store = q.RuleStore()
    assert store.version == 1
    ok = store.update({"quiet_start": "23:30"})
    assert ok["accepted"] is True and store.version == 2
    bad = store.update({"quiet_start": "25:99"})
    assert bad["accepted"] is False
    assert any(e["code"] == "INVALID_TIME_FORMAT" for e in bad["errors"])
    assert store.version == 2
    assert store.current()["quiet_start"] == "23:30"
    bad_tz = store.update({"timezone": "Not/AZone"})
    assert bad_tz["accepted"] is False
    assert store.current()["timezone"] == q.CANONICAL_TZ


# ---------------------------------------------------------------------------
# 7. 生命周期入口
# ---------------------------------------------------------------------------

def test_load_bundle_counts_and_serializable():
    bundle = q.load_quiethours(1)
    assert bundle["entry_count"] == 15
    assert bundle["core_entry_count"] == 6
    assert bundle["lifecycle_entry_count"] == 9
    assert bundle["notification_count"] == 14
    assert bundle["buffered_count"] == 12
    assert bundle["immediate_count"] == 2
    assert bundle["canonical_replay_event_count"] == 12
    assert len(bundle["required_event_types"]) == 8
    assert bundle["rules"]["timezone"] == "Asia/Shanghai"
    json.dumps(q.jsonable(bundle), ensure_ascii=False)


def test_build_timeline_eight_steps_and_self_check():
    built = q.build_quiethours(1)
    assert built["timeline_length"] == 8
    assert built["all_steps_ok"] is True
    assert built["component_count"] == 6
    assert built["self_check"]["all_checks_met"] is True
    assert built["self_check"]["check_count"] == 31
    assert built["night_summary"]["digest_cards"] == 1


def test_render_view_model_markers():
    view = q.render_quiethours(1)
    assert view["marker_count"] == 13
    assert len(view["markers"]) == 13
    assert view["all_markers_true"] is True
    assert view["digest_card"]["total_count"] == 12
    assert len(view["digest_card"]["summary_lines"]) == 4
    assert len(view["exceptions"]) == 2
    # 接受 load 产物作为入参（外部探针常见调用方式）
    again = q.render_quiethours(q.load_quiethours())
    assert again["ok"] is True and again["all_markers_true"] is True
    json.dumps(q.jsonable(view), ensure_ascii=False)


def test_validate_eight_bad_configs():
    result = q.validate_quiethours(1)
    assert result["valid_config"] is True
    assert result["bad_config_case_count"] == 8
    assert result["bad_config_rejected"] is True
    assert result["runtime_fallback_all_ok"] is True
    for case in result["bad_config_cases"]:
        assert case["rejected"] is True
        assert case["expected_code"] in case["error_codes"]
        assert case["runtime_fallback_valid"] is True
    assert q.validate_rules(q.canonical_rules())["valid"] is True


def test_metrics_fixed_zero_naive_quantified():
    metrics = q.metrics_quiethours(1)
    assert metrics["fixed"]["all_zero"] is True
    fixed = metrics["metrics"]["defect_counters_fixed"]
    assert all(v == 0 for v in fixed.values())
    naive = metrics["naive_metrics"]["defect_counters_naive"]
    assert naive["digest_individual_flood_cards"] == 12
    assert naive["self_mentions_missed_in_muted_conversation"] == 1
    assert naive["items_removed_per_single_open"] == 5
    assert naive["manual_reminder_delay_seconds"] == 24300
    assert naive["hot_update_takes_effect_after_restart"] == 1


def test_audit_rows_and_stable_hash():
    audit = q.audit_quiethours(1)
    assert audit["row_count"] == 6
    assert audit["all_fixes_verified"] is True
    assert audit["all_stages_ran"] is True
    assert audit["missing_event_types"] == []
    assert len(audit["audit_hash"]) == 64
    for row in audit["rows"]:
        assert row["all_requirements_met"] is True
        assert row["checks_passed"] == row["checks_total"]
        assert row["has_fixed"] and row["has_naive"]
    assert q.audit_quiethours(1)["audit_hash"] == audit["audit_hash"]


def test_fallback_batteries_all_safe():
    fb = q.fallback_quiethours(1)
    assert fb["case_count"] == 4
    assert fb["all_safe"] is True
    assert fb["all_errors_structured"] is True
    by_id = {b["id"]: b for b in fb["batteries"]}
    assert by_id["dirty_inputs"]["safe"] is True
    assert by_id["dirty_inputs"]["case_count"] == 168
    assert by_id["dirty_inputs"]["crashes"] == []
    assert by_id["invalid_timezone"]["safe"] is True
    assert by_id["corrupt_rule_store"]["safe"] is True
    assert by_id["scheduler_clock_failure"]["safe"] is True


def test_determinism_hashes_stable_across_calls():
    d1 = q.determinism_quiethours(1)
    d2 = q.determinism_quiethours(1)
    assert d1["deterministic"] is True
    assert len(set(d1["hashes"])) == 1
    assert len(d1["hash"]) == 64
    assert d1["hash"] == d2["hash"]


def test_replay_canonical_20_checks_and_custom_script():
    replay = q.replay_quiethours(1)
    assert replay["event_count"] == 12
    assert replay["check_count"] == 20
    assert replay["passed_count"] == 20
    assert replay["all_invariants_met"] is True
    assert replay["unhandled_events"] == []
    assert all(g["status"] == "pass" for g in replay["fix_groups"])
    # 事件日志里能核对关键业务结果
    decisions = {e.get("id"): e.get("decision") for e in replay["event_log"]
                 if e["type"] == "notify"}
    assert decisions["rp-update"]["reason"] == "quiet_window"
    assert decisions["rp-mention"]["reason"] == "mention_exempt"
    assert decisions["rp-hot"]["reason"] == "outside_quiet_window"

    custom = [
        {"type": "load_rules"},
        {"type": "notify", "id": "c-update", "at": "23:30", "app_id": "appcenter",
         "app_name": "应用中心", "title": "更新", "priority": "normal", "source": "system"},
        {"type": "notify", "id": "c-mention", "at": "22:55", "app_id": "im",
         "app_name": "消息", "conversation_id": q.CANONICAL_MUTED_CHAT, "muted": True,
         "title": "小李", "body": "@张峰 看一下", "text": "@张峰 看一下",
         "mention_self": True, "priority": "normal"},
        {"type": "notify", "id": "c-msg", "at": "01:05", "app_id": "im",
         "app_name": "消息", "conversation_id": q.CANONICAL_MUTED_CHAT, "muted": True,
         "title": "CI", "body": "构建失败"},
        {"type": "reminder_due", "id": "c-rem", "at": "00:15", "priority": "high",
         "title": "手动"},
        {"type": "clear_one", "id": "c-msg"},
        {"type": "release_digest", "at": "08:00"},
        {"type": "update_rules", "patch": {"quiet_start": "23:30"}},
        {"type": "notify", "id": "c-hot", "at": "23:15", "app_id": "im",
         "app_name": "消息", "conversation_id": "chat-family", "title": "热更后"},
        {"type": "wait", "ms": 20},
    ]
    custom_report = q.replay_event_script(custom)
    assert custom_report["event_count"] == 10
    assert custom_report["all_invariants_met"] is True
    assert custom_report["unhandled_events"] == []
    assert all(g["status"] == "pass" for g in custom_report["fix_groups"])


# ---------------------------------------------------------------------------
# 8. 脏输入扫荡与持久化
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("junk", q.DIRTY_INPUTS)
def test_entries_survive_dirty_inputs(junk):
    for name in q.ENTRY_NAMES:
        if name == "fallback_quiethours":
            continue  # 电池自身在 test_fallback_batteries 中覆盖
        result = getattr(q, name)(junk)
        assert isinstance(result, dict) and result.get("ok") is True
        json.dumps(q.jsonable(result), ensure_ascii=False)


def test_rule_file_atomic_roundtrip_corrupt_and_missing(tmp_path):
    path = tmp_path / "rules" / "quiethours.json"
    saved = q.save_rules_file(path, q.canonical_rules())
    assert saved["atomic"] is True and path.exists()
    loaded = q.load_rules_file(path)
    assert loaded["recovered"] is False
    assert loaded["rules"]["timezone"] == "Asia/Shanghai"
    corrupt = tmp_path / "bad.json"
    corrupt.write_text("{not json", encoding="utf-8")
    bad = q.load_rules_file(corrupt)
    assert bad["restore_failed"] is True
    assert bad["error_code"] == "RULE_DOCUMENT_CORRUPT"
    assert bad["rules"]["quiet_start"] == "22:00"
    missing = q.load_rules_file(tmp_path / "nope.json")
    assert missing.get("missing") is True


# ---------------------------------------------------------------------------
# 9. CLI 子进程
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("command,key,expected", [
    ("check", "all_checks_met", True),
    ("audit", "all_fixes_verified", True),
    ("replay", "all_checks_met", True),
    ("load", "entry_count", 15),
])
def test_cli_subcommands_print_green_json(command, key, expected):
    proc = subprocess.run(
        [sys.executable, str(MODULE), command], cwd=str(REPO),
        capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-500:]
    payload = json.loads(proc.stdout)
    assert payload.get(key) == expected


def test_cli_no_args_defaults_to_check():
    proc = subprocess.run([sys.executable, str(MODULE)], cwd=str(REPO),
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-500:]
    assert json.loads(proc.stdout)["all_checks_met"] is True


def test_cli_unknown_command_exits_2_with_json_error():
    proc = subprocess.run([sys.executable, str(MODULE), "bogus"], cwd=str(REPO),
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 2
    payload = json.loads(proc.stdout)
    assert payload["ok"] is False and payload["error"] == "unknown_command"
