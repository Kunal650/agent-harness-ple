"""Workflow guards: kit build partial-clones the entry repo, which hangs
>300s from a shallow checkout once artifacts/ is large (2026-12-28/29).
Any workflow that builds the entry must check out full history."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_entry_build_workflows_full_depth():
    for name in ("eval-dev.yml", "kit-real.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text()
        assert "fetch-depth: 0" in text, f"{name} must use fetch-depth: 0"


if __name__ == "__main__":
    test_entry_build_workflows_full_depth()
    print("ALL WORKFLOW TESTS PASS")
