"""Demo UI: chat with the agent, approve or refuse with buttons, inspect suppliers and the trace.

Run from the repository root with: streamlit run app/streamlit_app.py
LLM_PROVIDER=replay serves the answers recorded by scripts/run_eval.sh when Ollama is not available.
"""

import asyncio
from datetime import date
from pathlib import Path

import streamlit as st

from rfq_agent.config import Settings
from rfq_agent.evaluation import load_scenarios
from rfq_agent.harness.agent import Agent

ROOT = Path(__file__).resolve().parent.parent
SCENARIO_DATE = date(2026, 12, 26)
STATUS = {
    "awaiting_clarification": ("info", "En attente de précisions"),
    "awaiting_approval": ("warning", "En attente de validation"),
    "sent": ("success", "Envoyé"),
    "rejected": ("info", "Envoi refusé"),
    "abstained": ("warning", "Abstention : un acheteur doit reprendre la main"),
    "tool_error": ("error", "Arrêt sûr après une erreur"),
    "invalid": ("error", "Demande invalide"),
}


def reset() -> None:
    st.session_state.state = None
    st.session_state.messages = []
    st.session_state.events = []


def submit(text: str) -> None:
    agent: Agent = st.session_state.agent
    agent.listener = st.session_state.events.append
    state = st.session_state.state
    st.session_state.messages.append(("user", text))
    if state is not None and state.paused:
        state = asyncio.run(agent.resume(state.task_id, text))
    else:
        st.session_state.events.clear()
        state = asyncio.run(agent.start(text))
    st.session_state.state = state
    st.session_state.messages.append(("assistant", state.response))


def supplier_rows(state) -> list[dict]:
    rows = []
    for a in state.assessments:
        verdict = "retenu" if a["supplier_id"] in state.shortlist else ("conforme, non retenu" if a["compliant"] else "écarté")
        rows.append({
            "Fournisseur": f"{a['name']} ({a['supplier_id']})", "Décision": verdict,
            "Écarts": "; ".join(f"{g['key']} {g['status']} ({g['actual']})" for g in a["gaps"]) or "aucun",
            "Capacité (t/mois)": a["capacity_t_per_month"], "Délai (j)": a["lead_time_days"], "Origine": a["origin"],
        })
    return sorted(rows, key=lambda r: ["retenu", "conforme, non retenu", "écarté"].index(r["Décision"]))


def timeline(events: list[dict]) -> list[dict]:
    return [{
        "Heure": e["time"][11:19], "Événement": e["event"], "Nœud": e.get("node") or e.get("to") or "",
        "Outil / skill": e.get("tool") or e.get("skill") or e.get("task") or "",
        "Statut": e.get("status") or e.get("error_type") or "",
    } for e in events]


st.set_page_config(page_title="Préparation d'appels d'offres", layout="wide")
st.title("Assistant de préparation d'appels d'offres")

with st.sidebar:
    today = st.date_input("Date de référence", value=SCENARIO_DATE, key="today",
                          help="Les scénarios annotés et les réponses enregistrées supposent le 26/12/2026.")
    if st.session_state.get("agent_date") != today:
        st.session_state.agent = Agent(Settings.from_env(today=today))
        st.session_state.agent_date = today
        reset()
    st.caption(f"Modèle : {st.session_state.agent.provider.name}")
    scenarios = load_scenarios(ROOT / "scenarios" / "scenarios.jsonl")
    labels = {f"{s['id']} · {s['category']}": s for s in scenarios}
    choice = st.selectbox("Charger un scénario", ["(aucun)", *labels], key="scenario")
    if choice in labels:
        scenario = labels[choice]
        st.write(scenario["request"])
        if scenario.get("replies"):
            st.caption("Réponses annotées : " + " → ".join(scenario["replies"]))
        st.caption(f"Statut attendu : {scenario['expected']['status']}")
        if st.button("Lancer ce scénario", key="run_scenario"):
            reset()
            submit(scenario["request"])
            st.rerun()
    if st.button("Nouvelle demande", key="reset"):
        reset()
        st.rerun()

state = st.session_state.state
chat, details = st.columns([3, 2])
with chat:
    if state is not None:
        kind, label = STATUS.get(state.status, ("info", state.status))
        getattr(st, kind)(f"Statut : {label}")
    for role, text in st.session_state.messages:
        st.chat_message(role).write(text)
    if state is not None and state.status == "awaiting_approval":
        approve, refuse = st.columns(2)
        if approve.button("Valider l'envoi", key="approve", type="primary", use_container_width=True):
            submit("oui")
            st.rerun()
        if refuse.button("Refuser", key="refuse", use_container_width=True):
            submit("non")
            st.rerun()
        st.caption("Pour demander une modification, refusez en écrivant la raison (une seule révision possible).")
    prompt = st.chat_input("Décrivez votre besoin, ou répondez à l'assistant")
    if prompt:
        submit(prompt)
        st.rerun()

with details:
    suppliers, trace = st.tabs(["Fournisseurs", "Trace"])
    with suppliers:
        if state is not None and state.assessments:
            st.dataframe(supplier_rows(state), hide_index=True, use_container_width=True)
            if state.evaluation:
                market = state.evaluation.get("market_price_eur_per_t")
                st.caption(f"Prix de marché de référence : {market} EUR/t" if market else "Pas de prix de marché.")
        else:
            st.caption("Aucun fournisseur évalué pour l'instant.")
    with trace:
        events = st.session_state.events
        if events:
            st.dataframe(timeline(events), hide_index=True, use_container_width=True)
            with st.expander("JSON brut"):
                st.json(events)
        else:
            st.caption("La trace apparaît dès la première demande.")
