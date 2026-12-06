from src import config


def test_settings_prefer_environment_and_fall_back_to_file(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("EXAMPLE_SETTING=file-value\n", encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setenv("EXAMPLE_SETTING", "env-value")
    assert config.get_setting("EXAMPLE_SETTING") == "env-value"

    monkeypatch.setenv("EXAMPLE_SETTING", "")
    assert config.get_setting("EXAMPLE_SETTING") == "file-value"
    monkeypatch.delenv("MISSING_SETTING", raising=False)
    assert config.get_setting("MISSING_SETTING", "default") == "default"
