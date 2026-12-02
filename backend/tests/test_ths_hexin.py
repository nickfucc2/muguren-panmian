from app.ths_hexin import encode_hexin_v, build_fingerprint, make_hexin_v


def test_make_hexin_v_is_url_safe_token():
    token = make_hexin_v(server_time=1_700_000_000)
    assert token
    assert all(ch.isalnum() or ch in "-_" for ch in token)
    assert len(token) > 20


def test_encode_round_width():
    fields = build_fingerprint(server_time=1_700_000_000, user_agent="ua")
    token = encode_hexin_v(fields)
    assert isinstance(token, str) and len(token) > 20
