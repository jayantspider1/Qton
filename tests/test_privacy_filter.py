"""The filter for private data. All numbers and keys here are invented or public test numbers."""
import pytest

from kiro.privacy.redact import clean, has_mark, redact, summary

KEY = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow" + "A" * 60 + "\n-----END RSA PRIVATE KEY-----"
PRIVATE = [
    ("4111 1111 1111 1111", "card number"), ("card 5500-0000-0000-0004 ok", "card number"),
    ("my aadhaar is 2345 6789 0124", "Aadhaar number"), ("PAN ABCPE1234F", "PAN number"),
    (KEY, "private key"), ("key sk-" + "ant-api03-" + "x1Y2" * 8, "access key"), ("gh" + "p_" + "a1B2" * 9, "access key"),
    ("AK" + "IA" + "ABCDEFGH12345678", "access key"), ("Authorization: Bearer " + "abc123DEF456" * 3, "access key"),
    ("Password: sunshine", "password"), ("my password is Hunter2!", "password"), ("DB_PASSWORD='s3cret99'", "password"),
    ('{"api_key": "zz99yy88"}', "access key"), ("Your OTP is 482913", "one-time code"), ("verification code: 1234", "one-time code"),
]
NORMAL = [
    "Call me on 98480 22338 or +91 98480 22338", "Order 1234567890123 was sent", "4111 1111 1111 1112", "2345 6789 0125",
    "invoice 2026-12-11 12:30:45 total 1,234,567.89", "password = args.password", "def login(user: str, password: str) -> bool:",
    "password=os.environ['DB']", "Password: required", "the password is wrong", "forgot password?", "pi = 3.14159265358979323846",
    "SELECT password FROM users", "ABCDE1234F", "The code is 12345", "The password is simple", "sk-learn is a library",
    "sha256 828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35", "time 1765432109876", "C:\\Users\\me\\Desktop\\2024.txt",
]


@pytest.mark.parametrize("text,kind", PRIVATE)
def test_private_data_is_hidden(text, kind):
    out, found = redact(text)
    assert found == [kind] and f"[hidden: {kind}]" in out
    assert not any(part in out for part in ("1111 1111", "0000-0000", "6789", "1234F", "MIIEow", "x1Y2", "a1B2", "DEF456", "sunshine",
                                            "Hunter2", "s3cret99", "zz99", "482913"))
    assert redact(out) == (out, [])                 # a second time changes nothing


@pytest.mark.parametrize("text", NORMAL)
def test_normal_text_and_program_code_stays(text):
    assert redact(text) == (text, [])


def test_inside_lists_and_dicts():
    out = clean({"text": "Password: sunshine", "n": 5, "list": ["4111111111111111", {"token": "anything"}]})
    assert out == {"text": "Password: [hidden: password]", "n": 5, "list": ["[hidden: card number]", {"token": "[hidden: password]"}]}
    assert has_mark(out) and not has_mark({"a": ["b", 1]})


def test_summary():
    assert summary(["password", "card number", "card number"]) == "1 password, 2 card numbers"


def test_a_long_text_is_fast():
    import time
    t = time.perf_counter()
    redact("password hint 12 34 56 78 90 eyJ abc.def " * 20000)
    assert time.perf_counter() - t < 2
