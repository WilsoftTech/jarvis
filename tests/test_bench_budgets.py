import json

from scripts import bench_budgets


def test_missing_action_fails_only_its_budget(monkeypatch):
    def sample(action, audio):
        return json.dumps(
            {
                "streams": {
                    "action": action,
                    "audio": {"p95_ms": audio},
                    "reasoning": {"p95_ms": 1000},
                },
                "resources": {"peak_working_set_mib": 320},
                "model_mib": 1573,
                "interrupt_to_quiet_ms": 40,
                "pending_action_blocked": True,
                "pending_action_cancelled_by_interrupt": True,
                "late_result_dropped": True,
                "children_after_interrupt": 0,
                "actions_after_interrupt": 0,
            }
        )

    class Process:
        def communicate(self, timeout):
            return sample({"p95_ms": 3}, 10) + "\n" + sample({"delivered": 0}, 20), None

    monkeypatch.setattr(bench_budgets, "python", lambda *args: Process())
    measured = dict.fromkeys(bench_budgets.BUDGETS, 0)
    measured.update(bench_budgets.realtime(20, 2))
    assert measured["engine_interrupt_checks_held"]
    assert measured["audio_p95_ms"] == 20
    assert measured["observation_to_action_p95_ms"] is None
    assert bench_budgets.report(measured) == 1
