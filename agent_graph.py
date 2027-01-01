"""LangGraph agent workflow for Astra.

Pipeline: parse JD -> retrieve resume evidence (ChromaDB) -> classify
proven/weak/missing -> tailor bullets from citations -> if gaps exist,
build a learning plan -> final report. State is explicit and every node
is independently testable; the graph is the hands-on LangGraph proof
point for interviews, not a theory claim.
"""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, StateGraph

from rag_store import RagStore
from tailor import extract_jd_skills, tailor_resume

LEARNING_RESOURCES = {
    "rag": "Build chunking + embeddings + vector DB retrieval with citations (Astra rag_store.py).",
    "vector database": "Use ChromaDB persistent collections with metadata filters.",
    "langchain": "Rebuild one pipeline with LangChain retrievers and prompt templates.",
    "langgraph": "Model the workflow as a StateGraph with conditional edges (Astra agent_graph.py).",
    "docker": "Containerise the API with a Dockerfile + docker-compose healthcheck.",
    "kubernetes": "Learn pods/services/deployments; deploy the Docker image to a local kind cluster.",
    "fastapi": "Typed endpoints with Pydantic validation and error handling (Astra api.py).",
    "aws": "Deploy one container to AWS App Runner / ECS and read CloudWatch logs.",
    "react": "Build a small dashboard consuming the FastAPI endpoints.",
    "mlops": "Add evaluation metrics, logging and CI before claiming production readiness.",
}


class AstraState(TypedDict, total=False):
    jd_text: str
    resume_source: str
    jd_skills: list
    tailoring: dict
    learning_plan: list
    report: dict


def build_graph(store: RagStore):
    def parse_jd(state: AstraState) -> AstraState:
        return {"jd_skills": extract_jd_skills(state["jd_text"])}

    def classify_and_tailor(state: AstraState) -> AstraState:
        result = tailor_resume(
            store, state["jd_text"],
            resume_source=state.get("resume_source", "resume"),
        )
        return {"tailoring": result}

    def route_on_gaps(state: AstraState) -> str:
        return "learning_plan" if state["tailoring"]["missing"] else "report"

    def learning_plan(state: AstraState) -> AstraState:
        plan = []
        for entry in state["tailoring"]["missing"]:
            skill = entry["skill"]
            plan.append({
                "skill": skill,
                "action": LEARNING_RESOURCES.get(
                    skill,
                    f"Build a small hands-on project proving {skill}, "
                    f"then add cited evidence to the resume.",
                ),
            })
        return {"learning_plan": plan}

    def report(state: AstraState) -> AstraState:
        t = state["tailoring"]
        return {"report": {
            "evidence_coverage_pct": t["evidence_coverage_pct"],
            "proven_skills": [e["skill"] for e in t["proven"]],
            "weak_skills": [e["skill"] for e in t["weak"]],
            "missing_skills": [e["skill"] for e in t["missing"]],
            "tailored_bullets": t["tailored_bullets"],
            "interview_prep": t["interview_prep"],
            "learning_plan": state.get("learning_plan", []),
            "honesty_note": t["honesty_note"],
        }}

    graph = StateGraph(AstraState)
    graph.add_node("parse_jd", parse_jd)
    graph.add_node("classify_and_tailor", classify_and_tailor)
    graph.add_node("learning_plan", learning_plan)
    graph.add_node("report", report)
    graph.set_entry_point("parse_jd")
    graph.add_edge("parse_jd", "classify_and_tailor")
    graph.add_conditional_edges(
        "classify_and_tailor", route_on_gaps,
        {"learning_plan": "learning_plan", "report": "report"},
    )
    graph.add_edge("learning_plan", "report")
    graph.add_edge("report", END)
    return graph.compile()


def run_agent(store: RagStore, jd_text: str, resume_source: str = "resume") -> dict:
    app = build_graph(store)
    final = app.invoke({"jd_text": jd_text, "resume_source": resume_source})
    return final["report"]
