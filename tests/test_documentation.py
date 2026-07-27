import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "check_documentation.py"
SPEC = importlib.util.spec_from_file_location("check_documentation", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fixture_repository(tmp_path: Path) -> tuple[tuple[tuple[str, str], ...], tuple[str, ...]]:
    pairs = (("README.md", "README.zh-CN.md"),)
    standalone = ("docs/spec.md",)
    write(
        tmp_path / "README.md",
        '''<a id="english"></a>\n# Project\n[Docs](docs/index.md)\n[Web](web/README.md)\n\n<a id="简体中文"></a>\n# 项目\n''',
    )
    write(tmp_path / "README.zh-CN.md", "[请阅读简体中文规范](README.md#简体中文)\n")
    write(
        tmp_path / "docs/index.md",
        '''<a id="english"></a>\n# Documentation\n[Root](../README.md)\n[Tutorial](TUTORIAL.md)\n[Web](../web/README.md)\n[Details](guide.md#repeated-heading-1)\n\n<a id="简体中文"></a>\n# 文档\n''',
    )
    write(tmp_path / "docs/TUTORIAL.md", "# Tutorial\n")
    write(tmp_path / "docs/guide.md", "# Repeated heading\n# Repeated heading\n")
    write(
        tmp_path / "docs/spec.md",
        '<a id="english"></a>\n# Design\n<a id="简体中文"></a>\n# 设计\n',
    )
    write(
        tmp_path / "web/README.md",
        '''# Web\n[Root](../README.md)\n[Docs](../docs/index.md)\n```markdown\n[ignored broken example](missing.md)\n```\n''',
    )
    return pairs, standalone


def test_valid_fixture_passes(tmp_path: Path) -> None:
    pairs, standalone = fixture_repository(tmp_path)
    assert MODULE.validate_repository(tmp_path, pairs=pairs, standalone=standalone) == []


def test_reports_broken_link_and_missing_fragment(tmp_path: Path) -> None:
    pairs, standalone = fixture_repository(tmp_path)
    with (tmp_path / "docs/index.md").open("a", encoding="utf-8") as stream:
        stream.write("[Missing](absent.md)\n[Bad fragment](guide.md#absent)\n")
    errors = MODULE.validate_repository(tmp_path, pairs=pairs, standalone=standalone)
    assert any("broken local link absent.md" in error for error in errors)
    assert any("missing fragment #absent" in error for error in errors)


def test_reports_anchor_order_and_wrong_compatibility_target(tmp_path: Path) -> None:
    pairs, standalone = fixture_repository(tmp_path)
    write(
        tmp_path / "README.md",
        '<a id="简体中文"></a>\n# 项目\n<a id="english"></a>\n# Project\n[Docs](docs/index.md)\n[Web](web/README.md)\n',
    )
    write(tmp_path / "README.zh-CN.md", "[错误目标](docs/index.md#简体中文)\n")
    errors = MODULE.validate_repository(tmp_path, pairs=pairs, standalone=standalone)
    assert any("English section must precede" in error for error in errors)
    assert any("exactly one link to README.md#简体中文" in error for error in errors)


def test_repository_pair_inventory_matches_compatibility_pages() -> None:
    root = Path(__file__).parents[1]
    expected = {compatibility for _, compatibility in MODULE.CANONICAL_COMPATIBILITY_PAIRS}
    actual = {
        path.relative_to(root).as_posix()
        for path in MODULE.markdown_files(root)
        if path.name.endswith(".zh-CN.md")
    }
    assert actual == expected
