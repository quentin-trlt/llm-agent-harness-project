import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    provider: str
    model: str
    ollama_base_url: str
    ollama_num_ctx: int
    data_dir: Path
    artifacts_dir: Path
    replay_dir: Path
    today: date
    max_node_visits: int
    max_tool_calls: int
    max_shortlist: int
    max_clarification_rounds: int

    @property
    def trace_path(self) -> Path:
        return self.artifacts_dir / "traces.jsonl"

    @property
    def db_path(self) -> Path:
        return self.artifacts_dir / "state.sqlite"

    @classmethod
    def from_env(cls, **overrides: object) -> "Settings":
        provider = os.getenv("LLM_PROVIDER", "mock").strip().lower()
        if provider not in {"mock", "ollama", "replay"}:
            raise ValueError("LLM_PROVIDER must be mock, ollama or replay")
        values: dict[str, object] = {
            "provider": provider,
            "model": os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct") if provider == "ollama" else provider,
            "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/"),
            "ollama_num_ctx": int(os.getenv("OLLAMA_NUM_CTX", "16384")),
            "data_dir": Path(os.getenv("RFQ_DATA_DIR", "data")).resolve(),
            "artifacts_dir": Path(os.getenv("RFQ_ARTIFACTS_DIR", "artifacts")).resolve(),
            "replay_dir": Path(os.getenv("RFQ_REPLAY_DIR", "artifacts/replay")).resolve(),
            "today": date.fromisoformat(os.getenv("RFQ_TODAY", date.today().isoformat())),
            "max_node_visits": int(os.getenv("RFQ_MAX_NODE_VISITS", "12")),
            "max_tool_calls": int(os.getenv("RFQ_MAX_TOOL_CALLS", "12")),
            "max_shortlist": int(os.getenv("RFQ_MAX_SHORTLIST", "4")),
            "max_clarification_rounds": int(os.getenv("RFQ_MAX_CLARIFICATIONS", "2")),
        }
        values.update(overrides)
        return cls(**values)
