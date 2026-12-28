# Notebooks

`evaluation.ipynb` loads the committed results in `artifacts/results/ollama/` (evaluation rows and traces) and
`artifacts/results/model_selection/`, compares the harness and the baseline per metric and per scenario category,
shows cost and latency per model call, and displays a successful trace and a failed one. It needs no model:
install the notebook dependencies with `uv sync --all-extras` (or `pip install -e ".[notebook]"`) and run it from
the repository root or from this folder.
