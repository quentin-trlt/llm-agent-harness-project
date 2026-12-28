import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("RFQ_ARTIFACTS_DIR", str(tmp_path))
    return AppTest.from_file("../app/streamlit_app.py", default_timeout=30).run()


def test_scenario_runs_to_approval_then_sent(app):
    assert not app.exception
    app.selectbox(key="scenario").select("dev-01 · complete").run()
    app.button(key="run_scenario").click().run()
    assert not app.exception
    assert app.warning[0].value == "Statut : En attente de validation"
    decisions = app.dataframe[0].value["Décision"].tolist()
    assert "retenu" in decisions and "écarté" in decisions
    app.button(key="approve").click().run()
    assert app.success[0].value == "Statut : Envoyé"


def test_refuse_button_rejects(app):
    app.chat_input[0].set_value("40 t de sucre blanc pour Nantes avant le 2027-02-10.").run()
    app.button(key="refuse").click().run()
    assert not app.exception
    assert app.info[0].value == "Statut : Envoi refusé"
