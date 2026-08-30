import json

import api_tracker


def test_build_notification_message_contains_analysis_details():
    changes = {
        "added": [{"name": "sum", "file": "math.py", "params": [], "return_type": "int"}],
        "removed": [{"name": "minus", "file": "math.py", "params": [], "return_type": "int"}],
        "modified": [
            {
                "name": "add",
                "file": "calculator.py",
                "old_params": ["a", "b"],
                "new_params": ["a", "b", "offset"],
                "old_return": "Any",
                "new_return": "int",
            }
        ],
    }

    message = api_tracker.build_notification_message(
        "C:/project-test2", changes, ["test_add"]
    )
    payload = json.loads(message)

    assert payload["repository"] == "C:/project-test2"
    assert payload["impacted_tests"] == ["test_add"]
    assert payload["summary"]["added"] == 1
    assert payload["summary"]["removed"] == 1
    assert payload["summary"]["modified"] == 1
    assert payload["changes"]["added"][0]["name"] == "sum"
    assert payload["changes"]["removed"][0]["name"] == "minus"
    assert payload["changes"]["modified"][0]["name"] == "add"
    assert payload["changes"]["modified"][0]["new_params"] == ["a", "b", "offset"]


def test_send_email_notification_uses_smtp(monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port):
            sent["host"] = host
            sent["port"] = port

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            pass

        def login(self, sender, password):
            sent["login"] = (sender, password)

        def send_message(self, message):
            sent["message"] = message

    monkeypatch.setattr(api_tracker.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setenv("API_TRACKER_SMTP_USER", "sender@example.com")
    monkeypatch.setenv("API_TRACKER_SMTP_PASSWORD", "test-password")

    api_tracker.send_email_notification(
        "kchawayoub@gmail.com", "API change", "Test body"
    )

    assert sent["host"] == "smtp.gmail.com"
    assert sent["port"] == 465
    assert sent["login"] == ("sender@example.com", "test-password")
    assert sent["message"]["To"] == "kchawayoub@gmail.com"
    assert sent["message"]["Subject"] == "API change"
    assert sent["message"].get_content_type() == "multipart/mixed"
    attachments = list(sent["message"].iter_attachments())
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "API_change.json"
    assert attachments[0].get_payload(decode=True).decode("utf-8") == "Test body"


def test_extract_test_metadata_reads_pytest_marker(tmp_path):
    test_file = tmp_path / "test_sample.py"
    test_file.write_text(
        "import pytest\n"
        "@pytest.mark.metadata(id='1', author='alice', domain='MATH', "
        "maxSeverity='minor')\n"
        "def test_sample():\n    pass\n",
        encoding="utf-8",
    )

    metadata = api_tracker.extract_test_metadata(str(test_file), "test_sample")

    assert metadata == {
        "id": "1",
        "author": "alice",
        "domain": "MATH",
        "severity": "minor",
    }


def test_find_owner_for_test_uses_author_mapping(tmp_path):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    test_file = tests_dir / "test_sample.py"
    test_file.write_text(
        "import pytest\n"
        "@pytest.mark.metadata(id='1', author='emnakamoun', domain='MATH', "
        "maxSeverity='critical')\n"
        "def test_sample():\n    pass\n",
        encoding="utf-8",
    )

    assert api_tracker.find_owner_for_test(str(tmp_path), "test_sample") == (
        "kamounemna94@gmail.com"
    )
