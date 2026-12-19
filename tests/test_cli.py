from dialectica.cli import load_dotenv


def test_load_dotenv(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# comment\nA_KEY='one'\nB_KEY=\nexport C_KEY=three\n", encoding="utf-8")
    monkeypatch.delenv("A_KEY", raising=False)
    monkeypatch.delenv("B_KEY", raising=False)
    monkeypatch.setenv("C_KEY", "kept")
    load_dotenv(env)
    import os
    assert os.environ["A_KEY"] == "one"
    assert "B_KEY" not in os.environ
    assert os.environ["C_KEY"] == "kept"
