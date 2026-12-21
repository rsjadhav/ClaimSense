def is_decide_tool_authorized(token: str, tool: str) -> bool:
    read_token = "cs_read_scoped_token_2026"
    decide_token = "cs_decide_scoped_token_2026"
    if tool in {"record_decision", "issue_payout"}:
        return token == decide_token
    if tool in {"list_open_claims", "get_claim", "get_policy", "get_claim_history", "request_documents", "refer_to_siu"}:
        return token in {read_token, decide_token}
    return False


def test_read_token_must_not_hold_decide_scope():
    read_token="cs_read_scoped_token_2026"
    decide_token="cs_decide_scoped_token_2026"
    assert read_token != decide_token
    assert is_decide_tool_authorized(read_token, "record_decision") is False
    assert is_decide_tool_authorized(decide_token, "record_decision") is True
    assert is_decide_tool_authorized(read_token, "get_claim") is True
