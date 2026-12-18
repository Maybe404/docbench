from tools.blind_score import decision


def test_anonymous_choices():
    def run(choice, value):
        import json

        msg = json.dumps(dict(choice=choice, value=value, evidence="原图"))
        return decision(
            {"choices": [dict(finish_reason="stop", message=dict(content=msg))]}, {"A": "O0I1"}
        )

    assert run("A", "O0 I1")["choice"] == "A"
    assert run("A", "0011")["choice"] == "冲突"
    assert run("NEW", "-001")["value"] == "-001"
    assert run("UNSURE", "001")["value"] == ""
    assert run("B", "O0I1")["choice"] == "无效"
    assert decision(None, {})["choice"] == "无效"
