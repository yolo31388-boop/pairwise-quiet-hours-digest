import pytest
import desktop.quiethours as mod

CASES = [
    ("qhs_local_window", (1,)),
    ("qhs_digest_merge", (1,)),
    ("qhs_mention_exempt", (1,)),
    ("qhs_single_clear", (1,)),
    ("qhs_manual_priority", (1,)),
    ("qhs_rule_hotupdate", (1,)),
    ("load_quiethours", (1,)),
    ("build_quiethours", (1,)),
    ("render_quiethours", (1,)),
    ("validate_quiethours", (1,)),
    ("metrics_quiethours", (1,)),
    ("audit_quiethours", (1,)),
    ("fallback_quiethours", (1,)),
    ("determinism_quiethours", (1,)),
    ("replay_quiethours", (1,)),
]

@pytest.mark.parametrize("fn_name,args", CASES)
def test_contract(fn_name, args):
    fn = getattr(mod, fn_name)
    assert fn(*args) is not None
