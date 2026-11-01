"""Unit tests for core/ml_ignore.py: .multilintignore syntax, built-in defaults, and --filter."""

import subprocess
import sys
from pathlib import Path

import ml_ignore
import pytest

ML_IGNORE = Path(__file__).parent.parent.parent / "core" / "ml_ignore.py"


def rules_from(text):
    """Rules parsed from ignore-file text, without the built-in defaults."""
    return [rule for rule in map(ml_ignore.parse_line, text.splitlines()) if rule is not None]


def ignored(root, relative, text):
    """Whether root/relative is ignored by the given ignore-file text alone."""
    return ml_ignore.is_ignored(root / relative, root, rules_from(text))


@pytest.fixture
def root(tmp_path):
    """An empty project root."""
    project = tmp_path / "proj"
    project.mkdir()
    return project


class TestParseLine:
    """One pattern line becomes one Rule, or nothing."""

    @pytest.mark.parametrize("line", ["", "   ", "# comment", "  # indented comment", "!", "/"])
    def test_lines_without_a_pattern_give_no_rule(self, line):
        assert ml_ignore.parse_line(line) is None

    def test_negation_and_trailing_slash_are_flags(self):
        rule = ml_ignore.parse_line("!openspec/")
        assert rule.negated and rule.dir_only and not rule.anchored

    def test_inner_slash_anchors(self):
        assert ml_ignore.parse_line("docs/plans").anchored
        assert not ml_ignore.parse_line("plans/").anchored

    def test_invalid_class_is_skipped_not_raised(self):
        assert ml_ignore.parse_line("[z-a]") is None

    def test_unclosed_bracket_is_literal(self, root):
        assert ignored(root, "a[b.md", "a[b.md")


class TestMatching:
    """gitignore-subset semantics."""

    def test_slashless_pattern_matches_a_component_at_any_depth(self, root):
        assert ignored(root, "plans/x.md", "plans/")
        assert ignored(root, "a/b/plans/c.md", "plans/")
        assert not ignored(root, "docs/plans.md", "plans/")

    def test_slashless_pattern_without_slash_also_matches_files(self, root):
        assert ignored(root, "src/notes.tmp", "*.tmp")
        assert not ignored(root, "src/notes.md", "*.tmp")

    def test_dir_only_does_not_match_a_file_of_that_name(self, root):
        assert not ignored(root, "plans", "plans/")

    def test_anchored_pattern_matches_from_root_only(self, root):
        assert ignored(root, "docs/plans/x.md", "docs/plans/")
        assert ignored(root, "docs/plans/x.md", "/docs/plans/")
        assert not ignored(root, "src/docs/plans/x.md", "docs/plans/")

    def test_star_does_not_cross_slash(self, root):
        assert ignored(root, "src/a.md", "src/*.md")
        assert not ignored(root, "src/deep/a.md", "src/*.md")

    def test_question_mark_and_class(self, root):
        assert ignored(root, "a1.md", "a?.md")
        assert ignored(root, "b.md", "[ab].md")
        assert not ignored(root, "b.md", "[!ab].md")

    @pytest.mark.parametrize("relative", ["plans/x.md", "a/plans/x.md", "a/b/plans/c/d.md"])
    def test_leading_double_star_matches_zero_or_more_directories(self, root, relative):
        assert ignored(root, relative, "**/plans/**")

    def test_trailing_double_star_needs_something_below(self, root):
        assert ignored(root, "build/x/y.py", "build/**")
        assert not ignored(root, "build.py", "build/**")

    def test_middle_double_star(self, root):
        assert ignored(root, "a/b.md", "a/**/b.md")
        assert ignored(root, "a/x/y/b.md", "a/**/b.md")
        assert not ignored(root, "c/a/b.md", "a/**/b.md")

    def test_last_matching_rule_wins(self, root):
        assert not ignored(root, "plans/x.md", "plans/\n!plans/")
        assert ignored(root, "plans/x.md", "!plans/\nplans/")
        assert not ignored(root, "plans/keep.md", "plans/\n!plans/keep.md")

    def test_root_itself_and_paths_outside_it_are_not_matched_by_relative_rules(self, root, tmp_path):
        outside = tmp_path / "other" / "plans" / "x.md"
        assert not ml_ignore.is_ignored(outside, root, rules_from("plans/"))
        assert not ml_ignore.is_ignored(root, root, rules_from("proj"))

    def test_tilde_matches_the_host_home_whatever_the_root(self, root, tmp_path, monkeypatch):
        home = tmp_path / "home"
        monkeypatch.setenv("ML_HOST_HOME", str(home))
        rules = rules_from("~/.config/opencode/")
        config = home / ".config" / "opencode" / "opencode.json"
        assert ml_ignore.is_ignored(config, config.parent, rules)
        assert ml_ignore.is_ignored(config, root, rules)
        assert not ml_ignore.is_ignored(home / ".config" / "other.json", root, rules)

    def test_relative_ml_host_home_is_ignored(self, monkeypatch):
        monkeypatch.setenv("ML_HOST_HOME", "relative/home")
        assert ml_ignore.host_home() == Path.home()


class TestLoadPatterns:
    """Built-in defaults first, then the project's .multilintignore."""

    @pytest.mark.parametrize(
        "relative",
        [
            "plans/x.md",
            "a/b/plans/c.md",
            ".claude/settings.json",
            ".opencode/agent.md",
            ".aider.conf.yml",
            "openspec/specs/a.md",
            "sdd/a.md",
            "tdd/a.md",
            "odd/tasks/x.md",
        ],
    )
    def test_defaults_ignore_agent_and_spec_paths(self, root, relative):
        assert ml_ignore.is_ignored(root / relative, root, ml_ignore.load_patterns(root))

    @pytest.mark.parametrize("relative", ["src/app.py", "README.md", "docs/plans.md", "tests/test_sdd.py"])
    def test_defaults_keep_ordinary_files(self, root, relative):
        assert not ml_ignore.is_ignored(root / relative, root, ml_ignore.load_patterns(root))

    def test_defaults_ignore_the_opencode_config_directory(self, root, tmp_path, monkeypatch):
        home = tmp_path / "home"
        monkeypatch.setenv("ML_HOST_HOME", str(home))
        config = home / ".config" / "opencode" / "opencode.json"
        assert ml_ignore.is_ignored(config, config.parent, ml_ignore.load_patterns(config.parent))

    def test_project_file_adds_and_re_includes(self, root):
        (root / ".multilintignore").write_text("generated/\n!openspec/\n", encoding="utf-8")
        rules = ml_ignore.load_patterns(root)
        assert ml_ignore.is_ignored(root / "generated" / "a.py", root, rules)
        assert not ml_ignore.is_ignored(root / "openspec" / "specs" / "a.md", root, rules)
        assert ml_ignore.is_ignored(root / "plans" / "x.md", root, rules)

    def test_unreadable_project_file_contributes_nothing(self, root):
        (root / ".multilintignore").write_bytes(b"\xff\xfe\x00bad")
        assert ml_ignore.load_patterns(root) == ml_ignore.load_patterns(root.parent)


class TestFilterCli:
    """python3 ml_ignore.py --filter ROOT, as lint.sh runs it."""

    def run(self, root, paths, *args):
        return subprocess.run(
            [sys.executable, "-I", str(ML_IGNORE), *(args or ("--filter", str(root)))],
            input="".join(f"{path}\n" for path in paths),
            capture_output=True,
            text=True,
            cwd=root,
            check=False,
        )

    def test_prints_kept_paths_unchanged_and_in_order(self, root):
        paths = ["./src/b.py", "./plans/x.md", "./README.md", str(root / "openspec" / "a.md")]
        result = self.run(root, paths)
        assert result.returncode == 0
        assert result.stdout.splitlines() == ["./src/b.py", "./README.md"]

    def test_usage_error_exits_non_zero(self, root):
        result = self.run(root, [], "--bogus")
        assert result.returncode == 2
        assert "usage" in result.stderr
