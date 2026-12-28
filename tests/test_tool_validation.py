"""Input checks inside the tools: files, web addresses, programs, email, reminders, sends."""

import os
from datetime import datetime
from zoneinfo import ZoneInfo
import socket
import subprocess
from types import SimpleNamespace

import pytest

from config import DATA_DIR, settings
from core.safe_paths import resolve_allowed
from core.safe_urls import check_public_url
from tools import coding, desktop, gmail, scheduling, social, weather
from tools import whatsapp as wa


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "allowed"
    root.mkdir()
    monkeypatch.setattr(settings, "jarvis_file_roots", str(root))
    return root


# -- files --------------------------------------------------------------------------------------


def test_read_write_patch_inside_the_allowed_folder(workspace):
    assert "Wrote 11" in coding.write_file.invoke({"path": "notes/a.txt", "content": "hello world"})
    assert coding.read_file.invoke({"path": "notes/a.txt"}) == "hello world"
    assert "Patched" in coding.apply_patch.invoke({"path": str(workspace / "notes/a.txt"), "old_text": "world", "new_text": "Asad"})
    assert (workspace / "notes/a.txt").read_text() == "hello Asad"
    assert "not found" in coding.apply_patch.invoke({"path": "notes/a.txt", "old_text": "zzz", "new_text": ""})


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "~/.bashrc", "notes/../../outside.txt", "", "a\x00b"])
def test_paths_outside_are_refused(workspace, path):
    (workspace.parent / "outside.txt").write_text("private")
    assert coding.read_file.invoke({"path": path}).startswith("Error")
    assert coding.write_file.invoke({"path": path, "content": "x"}).startswith("Error")
    assert (workspace.parent / "outside.txt").read_text() == "private"


@pytest.mark.skipif(os.name == "nt", reason="creating links needs extra rights on Windows")
def test_a_link_cannot_lead_outside(workspace):
    (workspace.parent / "outside.txt").write_text("private")
    (workspace / "link").symlink_to(workspace.parent / "outside.txt")
    assert "outside the folders" in coding.read_file.invoke({"path": "link"})


@pytest.mark.parametrize("name", [".env", ".env.local", "id_rsa", "server.pem", "jarvis.db", "jarvis.db-wal", ".git/config", ".ssh/known", "credentials.json"])
def test_credentials_are_off_limits_even_inside(workspace, name):
    target = workspace / name
    target.parent.mkdir(exist_ok=True)
    target.write_text("SECRET")
    assert "won't touch" in coding.read_file.invoke({"path": name})


def test_jarvis_own_data_is_off_limits(monkeypatch):
    monkeypatch.setattr(settings, "jarvis_file_roots", str(DATA_DIR.parent))
    with pytest.raises(ValueError, match="own data folder"):
        resolve_allowed(str(DATA_DIR / "cost_tracker.json"))


def test_default_folder_is_the_workspace():
    assert resolve_allowed("a.txt") == DATA_DIR / "workspace" / "a.txt"


def test_large_and_binary_files(workspace):
    (workspace / "big.txt").write_bytes(b"a" * 1_000_001)
    (workspace / "bin.txt").write_bytes(b"\xff\xfe\x00\x80")
    assert "too large" in coding.read_file.invoke({"path": "big.txt"})
    assert "not a text file" in coding.read_file.invoke({"path": "bin.txt"})
    assert "too much text" in coding.write_file.invoke({"path": "x", "content": "a" * 500_001})


# -- web addresses --------------------------------------------------------------------------------


def dns(monkeypatch, *addresses):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, 1, 6, "", (ip, 443)) for ip in addresses])


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "ftp://x.example", "about:config", "https://", "https://user:pw@x.example/"])
def test_only_plain_web_addresses(url):
    with pytest.raises(ValueError):
        check_public_url(url)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "0.0.0.0", "::1", "fd00::1", "::ffff:127.0.0.1", "100.64.0.1"])
def test_private_addresses_are_refused_by_what_they_resolve_to(monkeypatch, ip):
    dns(monkeypatch, ip)
    with pytest.raises(ValueError, match="private or local"):
        check_public_url("https://innocent-name.example/")


def test_one_private_answer_is_enough_to_refuse(monkeypatch):
    dns(monkeypatch, "93.184.216.34", "127.0.0.1")
    with pytest.raises(ValueError):
        check_public_url("https://x.example/")
    dns(monkeypatch, "93.184.216.34")
    assert check_public_url("https://x.example/a?b=c") == "https://x.example/a?b=c"


# -- programs ----------------------------------------------------------------------------------------


@pytest.fixture
def launched(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda command, **kwargs: started.append((command, kwargs)))
    for name in ("calc", "bash", "my app"):
        program = tmp_path / name
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)
    (tmp_path / "notes").symlink_to(tmp_path / "bash")
    monkeypatch.setenv("PATH", str(tmp_path))
    return started


def open_app(name):
    return desktop.open_application.invoke({"name": name})


def test_programs_start_without_a_shell_or_your_keys(launched, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "leak-me")
    assert open_app("calc") == "Launched: calc" and open_app("my app") == "Launched: my app"
    command, kwargs = launched[0]
    assert len(command) == 1 and not kwargs.get("shell") and "GOOGLE_API_KEY" not in kwargs["env"]


@pytest.mark.parametrize("name", ["calc; rm -rf /", "calc && calc", "calc --flag", "$(calc)", "nothing-here", ""])
def test_command_lines_are_not_programs(launched, name):
    assert open_app(name).startswith("Error") and launched == []


def test_shells_are_refused_also_behind_a_link(launched):
    assert "arbitrary commands" in open_app("bash") and "arbitrary commands" in open_app("notes") and launched == []


def test_allow_list(launched, monkeypatch):
    monkeypatch.setattr(settings, "jarvis_allowed_apps", "bash")
    assert open_app("bash") == "Launched: bash" and "JARVIS_ALLOWED_APPS" in open_app("calc")
    assert subprocess is desktop.subprocess


# -- messages ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("to", ["120363000000@g.us", "status@broadcast", "923001234567,923007654321", "Ahmed", ""])
def test_whatsapp_goes_to_one_person(bridge, to):
    assert "Could not send" in wa.send_whatsapp_message.invoke({"to": to, "message": "hi"}) and bridge.requests == []


def test_whatsapp_hourly_cap(bridge, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_max_sends_per_hour", 2)
    results = [wa.send_whatsapp_message.invoke({"to": "923001234567", "message": f"m{i}"}) for i in range(3)]
    assert len(bridge.requests) == 2 and "limit of 2" in results[2] and all(bridge.signatures_ok)


class FakeGmail:
    def __init__(self):
        self.sent = []

    def __getattr__(self, name):  # users().messages() ...
        return lambda **kwargs: self.sent.append(kwargs) or self if kwargs else self


@pytest.mark.parametrize("to", ["a@b.example, c@d.example", "a@b.example\nBcc: x@y.example", "nobody", "Name <a@b.example>"])
def test_email_goes_to_one_address(monkeypatch, to):
    fake = FakeGmail()
    monkeypatch.setattr(gmail, "_get_service", lambda: fake)
    assert gmail.send_email.invoke({"to": to, "subject": "s", "body": "b"}).startswith("Error") and fake.sent == []


def test_email_subject_cannot_add_headers(monkeypatch):
    fake = FakeGmail()
    monkeypatch.setattr(gmail, "_get_service", lambda: fake)
    assert gmail.send_email.invoke({"to": "a@b.example", "subject": "s\nBcc: x@y.example", "body": "b"}).startswith("Error")
    assert fake.sent == []
    assert gmail.send_email.invoke({"to": "a@b.example", "subject": "s", "body": "b"}) == "Sent to a@b.example: s"
    assert len(fake.sent) == 1


# -- external services failing ---------------------------------------------------------------------------


def test_weather_error_page_that_is_not_json(monkeypatch):
    def not_json():
        raise ValueError

    monkeypatch.setattr(settings, "openweathermap_api_key", "k" * 12)
    monkeypatch.setattr(weather.requests, "get", lambda *a, **k: SimpleNamespace(ok=False, status_code=502, json=not_json, text="<html>"))
    assert weather.get_weather.invoke({"location": "Lahore"}) == "Couldn't get weather for Lahore: HTTP 502"


def test_instagram_stops_if_the_first_step_fails(monkeypatch):
    import requests

    monkeypatch.setattr(settings, "meta_page_access_token", "token-token")
    monkeypatch.setattr(settings, "instagram_business_account_id", "1")
    posts = []

    def failing(url, **kwargs):
        posts.append(url)
        response = requests.Response()
        response.status_code = 400
        return response

    monkeypatch.setattr(social.requests, "post", failing)
    with pytest.raises(requests.HTTPError):
        social.post_to_instagram.invoke({"caption": "c", "image_url": "https://x.example/a.png"})
    assert len(posts) == 1 and posts[0].endswith("/media")


# -- reminders ------------------------------------------------------------------------------------------------


@pytest.fixture
def spoken(tmp_path, monkeypatch):
    """An empty reminder list; what gets announced is collected instead of spoken."""
    heard = []
    monkeypatch.setattr(scheduling, "DB_PATH", tmp_path / "reminders.db")
    monkeypatch.setattr(scheduling, "_announce", heard.append)
    return heard


def at(monkeypatch, text):
    monkeypatch.setattr(scheduling, "_now", lambda: datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("Asia/Karachi")))


def test_a_due_reminder_is_announced_once(spoken, monkeypatch):
    at(monkeypatch, "2026-12-28T09:00:00")
    scheduling.schedule_reminder.invoke({"when": "2026-12-28T10:00:00", "message": "call Ahmed"})
    scheduling.announce_due()
    assert spoken == []
    at(monkeypatch, "2026-12-28T10:00:01")
    scheduling.announce_due()
    scheduling.announce_due()
    assert spoken == ["call Ahmed"] and "No upcoming" in scheduling.list_reminders.invoke({})


def test_after_a_restart_reminders_are_kept_and_missed_ones_reported(spoken, monkeypatch):
    at(monkeypatch, "2026-12-28T09:00:00")
    scheduling.schedule_reminder.invoke({"when": "2026-12-28T10:00:00", "message": "call Ahmed"})
    scheduling.set_alarm.invoke({"hour": 7, "minute": 30, "label": "wake up"})
    monkeypatch.setattr(scheduling, "_process", "after-restart")
    at(monkeypatch, "2026-12-29T09:00:00")
    scheduling.announce_due()
    assert spoken == ["call Ahmed (missed, it was for 28 December, 10:00)"], "a stale daily alarm stays silent"
    assert "2026-12-30 07:30" in scheduling.list_reminders.invoke({})


def test_other_processes_wait_for_the_one_that_set_the_alarm(spoken, monkeypatch):
    at(monkeypatch, "2026-12-28T09:00:00")
    scheduling.set_alarm.invoke({"hour": 10, "minute": 0, "label": "tea"})
    monkeypatch.setattr(scheduling, "_process", "another")
    at(monkeypatch, "2026-12-28T10:00:05")
    scheduling.announce_due()
    assert spoken == []
    at(monkeypatch, "2026-12-28T10:00:20")
    scheduling.announce_due()
    assert spoken == ["tea"] and "2026-12-29 10:00" in scheduling.list_reminders.invoke({})


def test_reminders(spoken, monkeypatch):
    remind = scheduling.schedule_reminder.invoke
    assert "in the past" in remind({"when": "2020-01-01T10:00:00", "message": "x"})
    assert "must look like" in remind({"when": "tomorrow", "message": "x"})
    assert "+05:00" in remind({"when": "2099-01-01T10:00:00", "message": "call"}), "taken as Pakistan time"
    assert "hour must be" in scheduling.set_alarm.invoke({"hour": 25, "minute": 0})
    listed = scheduling.list_reminders.invoke({})
    job_id = listed.removeprefix("- ").split(": next run")[0]
    assert "Cancelled" in scheduling.cancel_reminder.invoke({"job_id": job_id})
    assert "No alarm" in scheduling.cancel_reminder.invoke({"job_id": job_id})
    monkeypatch.setattr(scheduling, "MAX_JOBS", 0)
    assert "already 0" in scheduling.set_alarm.invoke({"hour": 7, "minute": 0})
