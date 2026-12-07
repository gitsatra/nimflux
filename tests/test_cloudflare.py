import base64
import json

import pytest

from nimflux import cloudflare, models


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def test_decode_reads_the_envelope_cloudflare_uses():
    body = json.dumps({"success": True, "result": {"image": base64.b64encode(PNG).decode()}})
    assert cloudflare._decode(body.encode(), "application/json") == PNG


def test_decode_reads_a_data_url():
    body = json.dumps({"result": {"image": "data:image/png;base64," + base64.b64encode(PNG).decode()}})
    assert cloudflare._decode(body.encode(), "application/json") == PNG


def test_decode_passes_through_raw_image_bytes():
    assert cloudflare._decode(PNG, "image/png") == PNG


def test_decode_raises_the_api_message():
    body = json.dumps({"success": False, "errors": [{"message": "out of neurons"}]})
    with pytest.raises(cloudflare.CloudflareError, match="out of neurons"):
        cloudflare._decode(body.encode(), "application/json")


def test_a_rate_limit_is_not_mistaken_for_an_exhausted_day():
    per_minute = json.dumps({"success": False, "errors": [{"code": 971, "message": "rate limited"}]})
    assert not cloudflare._exhausted(per_minute)
    assert not cloudflare._exhausted("")


def test_the_spent_allocation_is_recognised_by_code_or_message():
    by_code = json.dumps({"errors": [{"code": 4006, "message": "AiError"}]})
    by_text = json.dumps({"errors": [{"message":
        "AiError: you have used up your daily free allocation of 10,000 neurons"}]})
    assert cloudflare._exhausted(by_code)
    assert cloudflare._exhausted(by_text)
    assert "00:00 UTC" in cloudflare.EXHAUSTED


def test_multipart_has_one_part_per_field_and_a_closing_boundary():
    body, ctype = cloudflare._multipart({"prompt": "a red apple"})
    assert ctype.startswith("multipart/form-data; boundary=")
    boundary = ctype.split("boundary=", 1)[1]
    assert body.count(("--" + boundary).encode()) == 2
    assert body.rstrip().endswith(("--" + boundary + "--").encode())
    assert b'name="prompt"' in body and b"a red apple" in body


def test_missing_credentials_say_how_to_set_them(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for name in cloudflare.ACCOUNT_ENV + cloudflare.TOKEN_ENV:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(cloudflare.CloudflareError, match="CLOUDFLARE_ACCOUNT_ID"):
        cloudflare.find_credentials()


def test_credentials_come_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    assert cloudflare.find_credentials() == ("acc", "tok")


def test_every_cloudflare_model_knows_its_transport():
    for m in models.MODELS.values():
        if m.provider == "cloudflare":
            assert m.transport in ("json", "multipart", "binary")
            assert m.id.startswith("@cf/")
