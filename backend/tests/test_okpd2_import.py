from app.services.okpd2_import import CODE_RE


def test_okpd2_code_pattern_accepts_group_and_leaf_codes():
    assert CODE_RE.fullmatch("01")
    assert CODE_RE.fullmatch("01.11")
    assert CODE_RE.fullmatch("01.11.1")
    assert CODE_RE.fullmatch("01.11.11.120")
    assert CODE_RE.fullmatch("28.13.14.110")
    assert not CODE_RE.fullmatch("1.11")
    assert not CODE_RE.fullmatch("01.11.11.120.1")
