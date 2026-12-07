"""Unit tests for core/ml_patch.py: reading Codex's apply_patch text.

Grammar under test is Codex's own (developers.openai.com/codex/hooks, ## apply_patch): the four
directives that name a file, the markers that name none, and body lines that may name paths without
claiming an edit.
"""


class TestPatchCommand:
    """The patch text is read from tool_input.command, with defensive aliases."""

    def test_reads_the_documented_field(self):
        import ml_patch

        payload = {"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** End Patch"}}
        assert "*** Begin Patch" in ml_patch.patch_command(payload)

    def test_no_patch_string_means_nothing_to_parse(self):
        import ml_patch

        assert ml_patch.patch_command({"tool_name": "Read", "tool_input": {"path": "pkg/a.py"}}) is None

    def test_payload_without_tool_input_is_not_a_crash(self):
        import ml_patch

        assert ml_patch.patch_command({"tool_name": "apply_patch"}) is None

    def test_tool_name_does_not_gate_the_parse(self):
        """Codex aliases apply_patch to Edit/Write, so the event gate lives in lint_changed.py.

        ml_patch parses any tool_input that carries patch text; whether the hook lints at all is
        decided by the event matcher. Pinning this keeps the two gates from drifting apart.
        """
        import ml_patch

        assert ml_patch.patch_command({"tool_input": {"command": "*** Update File: pkg/a.py"}}) is not None


class TestHeaderCollection:
    """Only the four directives name a file, and only in header position."""

    def test_add_update_and_move_all_contribute(self):
        import ml_patch

        patch = "\n".join(
            [
                "*** Begin Patch",
                "*** Update File: pkg/a.py",
                "@@ def one():",
                "-    x = 1",
                "+    x = 2",
                "*** End of File",
                "*** Add File: pkg/b.sh",
                "+echo hi",
                "*** Update File: pkg/old.md",
                "*** Move to: pkg/new.md",
                "@@",
                "+new line",
                "*** End Patch",
            ]
        )
        assert ml_patch.patch_paths({"tool_input": {"command": patch}}) == [
            "pkg/a.py",
            "pkg/b.sh",
            "pkg/old.md",
            "pkg/new.md",
        ]

    def test_body_content_never_names_a_candidate(self):
        import ml_patch

        patch = "\n".join(
            [
                "*** Begin Patch",
                "*** Update File: pkg/a.py",
                "@@",
                "++++ pkg/other.py",
                "+*** Add File: pkg/inside.py",
                "+def f():",
                "-*** Delete File: pkg/removed.py",
                " *** Move to: pkg/quoted.md",
                "*** End Patch",
            ]
        )
        assert ml_patch.patch_paths({"tool_input": {"command": patch}}) == ["pkg/a.py"]

    def test_section_headers_do_not_match_a_path(self):
        import ml_patch

        patch = "\n".join(
            [
                "*** Begin Patch",
                "*** Update File: pkg/a.py",
                "@@ pkg/deep/nested.py",
                "@@ fn(int x) const&;",
                "*** End of File",
                "*** End Patch",
            ]
        )
        assert ml_patch.patch_paths({"tool_input": {"command": patch}}) == ["pkg/a.py"]

    def test_repeated_headers_are_collected_once(self):
        import ml_patch

        patch = "*** Update File: pkg/a.py\n*** Update File: pkg/a.py"
        assert ml_patch.patch_paths({"tool_input": {"command": patch}}) == ["pkg/a.py"]

    def test_delete_is_collected_and_the_caller_drops_it(self):
        """ml_patch only reads the grammar; 'gone file' is ml_repo's readable-file rule."""
        import ml_patch

        assert ml_patch.patch_paths({"tool_input": {"command": "*** Delete File: pkg/gone.py"}}) == ["pkg/gone.py"]

    def test_malformed_patch_yields_the_headers_it_has(self):
        """A truncated patch is Codex's problem. The hook must not raise into a session."""
        import ml_patch

        patch = "*** Update File: pkg/a.py\n@@\n+no end marker"
        assert ml_patch.patch_paths({"tool_input": {"command": patch}}) == ["pkg/a.py"]

    def test_whitespace_only_path_is_not_a_candidate(self):
        import ml_patch

        assert ml_patch.patch_paths({"tool_input": {"command": "*** Add File: "}}) == []
