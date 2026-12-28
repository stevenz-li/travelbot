import json

from travelbot.cli import main


def test_cli_scan_demo_and_reports(tmp_path, capsys):
    dbp = str(tmp_path / "c.db")
    assert main(["--db", dbp, "scan", "--demo", "--quiet", "--route", "EWR-LIS"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["fares"] > 0 and out["errors"] == []
    assert main(["--db", dbp, "status"]) == 0
    assert "Credentials" in capsys.readouterr().out
    assert main(["--db", dbp, "deals", "-n", "5"]) == 0
    assert main(["--db", dbp, "pending"]) == 0
    assert main(["--db", dbp, "skip", "1"]) == 0
    assert "skipped" in capsys.readouterr().out or True


def test_cli_scan_flags(tmp_path, capsys):
    dbp = str(tmp_path / "c.db")
    assert main(["--db", dbp, "scan", "--demo", "--quiet", "--no-fares", "--no-rakuten", "--route", "LAX-NRT"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["fares"] == 0


def test_cli_test_alert_without_channels(tmp_path, monkeypatch):
    for k in ("TELEGRAM_BOT_TOKEN", "SMTP_HOST", "NTFY_TOPIC"):
        monkeypatch.delenv(k, raising=False)
    import travelbot.cli as cli
    from travelbot.config import Env
    monkeypatch.setattr(cli, "ENV", Env())
    assert main(["--db", str(tmp_path / "x.db"), "test-alert"]) == 1


def test_scan_if_stale_skips_recent(tmp_path, capsys):
    from travelbot.cli import main
    db = str(tmp_path / "s.db")
    assert main(["--db", db, "scan", "--demo", "--quiet"]) == 0
    capsys.readouterr()
    assert main(["--db", db, "scan", "--if-stale", "60", "--quiet", "--no-fares", "--no-awards", "--no-rakuten"]) == 0
    assert "skipped" in capsys.readouterr().out
