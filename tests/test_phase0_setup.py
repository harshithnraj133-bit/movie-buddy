from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_project_structure_exists():
    for folder in ("data", "docs", "src", "app", "artifacts", "tests"):
        assert (ROOT / folder).is_dir(), f"Missing directory: {folder}"
    assert (ROOT / "data" / "movie_buddy_starter_3000.xlsx").is_file()
    assert (ROOT / "requirements.txt").is_file()
    assert (ROOT / "requirements-dev.txt").is_file()
    assert (ROOT / ".env.example").is_file()
    assert (ROOT / ".gitignore").is_file()


def test_gitignore_hides_env():
    gitignore_lines = [
        line.strip()
        for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    ]
    assert ".env" in gitignore_lines
    assert ".venv/" in gitignore_lines


def test_free_dependencies_installed_and_no_heavy_ml():
    for module_name in (
        "chromadb",
        "fastembed",
        "groq",
        "dotenv",
        "fastapi",
        "uvicorn",
        "jinja2",
        "openpyxl",
    ):
        assert find_spec(module_name) is not None, f"Missing dependency: {module_name}"

    for forbidden in ("torch", "sentence_transformers"):
        assert find_spec(forbidden) is None, f"Forbidden heavy dependency installed: {forbidden}"
