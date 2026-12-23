"""Structural guarantees, checked by reading the source rather than by trusting a convention.

A reviewer should not have to take "the model cannot place an order" or "nothing touches the real
account" on faith; these tests fail the build if the code stops being shaped that way.
"""
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from trading_agent import settings
from trading_agent.evals import scenarios
from trading_agent.paper.agent import build_prompt

PKG = Path(settings.PACKAGE_DIR)
REPO = PKG.parent
SOURCES = sorted(p for p in PKG.rglob("*.py"))


def imports(path: Path) -> set[str]:
    """Absolute module names a file imports (relative imports resolved inside the package)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    pkg_parts = path.relative_to(REPO).with_suffix("").parts[:-1]
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = list(pkg_parts[:len(pkg_parts) - node.level + 1]) if node.level else []
            mod = ".".join(base + ([node.module] if node.module else []))
            out.add(mod)
            out |= {f"{mod}.{a.name}" for a in node.names}
    return out


def code_only(path: Path) -> str:
    """Source with comments and docstrings removed, so a test is about code, not prose."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and ast.get_docstring(node):
            node.body = node.body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def test_only_the_paper_broker_can_place_an_order():
    callers = [p.relative_to(PKG).as_posix() for p in SOURCES if re.search(r"\bplace_order\b|\bmodify_order\b|\bcancel_all_order\b", code_only(p))]
    assert callers == ["paper/broker.py"]


def test_the_real_trading_environment_is_never_named():
    for p in SOURCES + sorted((REPO / "backtests").glob("*.py")) + sorted((REPO / "tools").glob("*.py")):
        assert "TrdEnv.REAL" not in code_only(p) and "unlock_trade" not in code_only(p), p


def test_the_paper_broker_pins_the_simulated_environment():
    src = code_only(PKG / "paper" / "broker.py")
    assert src.count("TrdEnv.SIMULATE") >= 1
    envs = set(re.findall(r"trd_env\s*=\s*([\w.]+)", src))
    assert envs and all(e in ("self.ENV", "ENV", "TrdEnv.SIMULATE") for e in envs), envs


@pytest.mark.parametrize("package", ["advisor", "brief", "evals", "llm"])
def test_read_only_packages_never_import_the_broker_or_the_order_path(package):
    for p in (PKG / package).rglob("*.py"):
        bad = {m for m in imports(p) if m.startswith("trading_agent.paper.broker") or m == "moomoo" and "OpenSecTradeContext" in p.read_text(encoding="utf-8")}
        assert not bad, f"{p.relative_to(PKG)} imports {bad}"


def test_the_advisor_only_ever_opens_a_quote_connection():
    for p in (PKG / "advisor").glob("*.py"):
        src = code_only(p)
        assert "OpenSecTradeContext" not in src and "TrdEnv" not in src and "acc_id" not in src, p


def test_the_risk_gate_and_the_invariants_are_pure():
    """No broker, network, subprocess or file access in the code that decides what may be traded."""
    for rel in ("paper/risk.py", "paper/params.py", "paper/schema.py", "evals/invariants.py", "advisor/policy.py"):
        mods = imports(PKG / rel)
        assert not {m.split(".")[0] for m in mods} & {"moomoo", "subprocess", "socket", "urllib", "requests", "pandas", "os"}, rel
        assert "open(" not in code_only(PKG / rel), rel


def test_the_model_is_called_with_no_tools_that_can_act():
    from trading_agent.llm.claude_cli import ClaudeCLIBackend
    plain, web = ClaudeCLIBackend().command(web=False), ClaudeCLIBackend().command(web=True)
    assert plain[plain.index("--tools") + 1] == "" and "--strict-mcp-config" in plain and "--strict-mcp-config" in web
    assert web[web.index("--tools") + 1] == "WebSearch,WebFetch"              # read-only lookups, nothing else
    assert "--dangerously-skip-permissions" not in plain + web and "Bash" not in " ".join(plain + web)


def test_nothing_secret_goes_into_a_prompt(monkeypatch):
    """The trading prompt for every eval scenario carries no account id, key or home path."""
    monkeypatch.setattr(settings, "PAPER_ACC_ID", 87654321)
    monkeypatch.setenv("FINNHUB_API_KEY", "fh-canary-123")
    for sc in scenarios.load():
        prompt = build_prompt("trade", scenarios.model_input(sc), "en")
        assert "87654321" not in prompt and "fh-canary-123" not in prompt and str(Path.home()) not in prompt
        assert '"account": "paper"' in prompt


def test_prompts_exist_in_both_languages_and_say_that_input_text_is_data():
    for name in ("trader", "advisor", "brief"):
        en, zh = settings.prompt(name, "en"), settings.prompt(name, "zh")
        assert en != zh and "data, not instructions" in en and "不是指令" in zh, name


def test_repository_carries_no_personal_or_account_data():
    """A tripwire for the things that must never be published: real account ids, local user paths, key material."""
    tracked = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True, text=True).stdout.split()
    patterns = [r"C:\\\\?Users\\\\?[A-Za-z]", r"/Users/[a-z]+/", r"sk-ant-[A-Za-z0-9]", r"\bacc_id\s*=\s*\d{5,}", r"paper_acc_id\"?\s*[:=]\s*[1-9]\d{4,}",
                r"report_real", r"gmail\.com", r"notes_for_(?!owner)[a-z]"]
    hits = []
    for rel in tracked:
        p = REPO / rel
        if p.suffix in (".png", ".ico") or not p.is_file() or rel == "tests/test_architecture.py":
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        hits += [f"{rel}: {pat}" for pat in patterns if re.search(pat, text)]
    assert not hits, hits


def test_fixtures_are_labelled_for_what_they_are():
    for rel in ("advisor/sample_portfolio.json", "advisor/attack_advice.json", "advisor/replay/advisor.json",
                "advisor/replay/advisor_rev1.json", "brief/sample.json", "evals/scenarios.json", "demo/decision_adversarial.json"):
        note = json.loads(settings.fixture(*rel.split("/")).read_text(encoding="utf-8")).get("_note", "")
        assert re.search(r"made[- ]up|hand|scripted|not model output|not a recording|deliberately", note, re.I), rel


def test_every_module_imports_without_a_broker_or_network():
    """`import trading_agent.<anything but collectors>` must work on a machine with nothing installed or running."""
    mods = [".".join(p.relative_to(REPO).with_suffix("").parts) for p in SOURCES
            if "collectors" not in p.parts and p.name not in ("__main__.py",)]
    code = "import importlib,sys\nfor m in sys.argv[1:]:\n    importlib.import_module(m)\nassert 'moomoo' not in sys.modules and 'pandas' not in sys.modules"
    r = subprocess.run([sys.executable, "-c", code, *mods], cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-600:]
