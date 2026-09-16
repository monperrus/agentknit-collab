"""Tool behaviour, against a stand-in for the collab session."""

from __future__ import annotations

from agentknit_collab import build_tools
from agentknit_collab._bridge import CollabError


class FakeCollab:
    """The collab file API, in memory."""

    def __init__(self, documents: dict[str, str]):
        self.documents = documents

    def files(self) -> list[str]:
        return sorted(self.documents)

    def read(self, path: str) -> str:
        if path not in self.documents:
            raise CollabError(f"{path} is not part of the collab session")
        return self.documents[path]

    def write(self, path: str, content: str) -> tuple[int, bool]:
        created = path not in self.documents
        self.documents[path] = content
        return len(content.encode()), created

    def replace(self, path: str, old: str, new: str, *, all: bool = False) -> int:
        content = self.read(path)
        count = content.count(old)
        if count == 0:
            raise CollabError("old string not found")
        if count > 1 and not all:
            raise CollabError(f"old string found {count} times, pass all=true or add context")
        self.documents[path] = content.replace(old, new)
        return count


def tools_of(documents):
    collab = FakeCollab(documents)
    return collab, {tool.name: tool.fn for tool in build_tools(collab)}


def test_tool_set_matches_agentknit_names():
    _, tools = tools_of({})
    assert set(tools) == {"read_file", "write_file", "update_file", "list_files"}


def test_read_file_wraps_content_in_a_checksum_envelope():
    _, tools = tools_of({"notes.md": "hello\n"})
    text, meta = tools["read_file"]("notes.md")
    assert text.startswith("<") and text.endswith(">")
    assert "hello\n" in text
    assert meta["ok"] is True


def test_read_file_truncates_long_documents():
    _, tools = tools_of({"big.txt": "".join(f"line {i}\n" for i in range(500))})
    text, _ = tools["read_file"]("big.txt")
    assert 'offset="1" limit="100"' in text
    assert "line 99\n" in text and "line 100\n" not in text


def test_read_file_honours_offset_and_limit():
    _, tools = tools_of({"a.txt": "one\ntwo\nthree\n"})
    text, _ = tools["read_file"]("a.txt", offset=2, limit=1)
    assert "two\n" in text and "one" not in text


def test_read_file_reports_unknown_paths():
    _, tools = tools_of({})
    text, meta = tools["read_file"]("nope.md")
    assert meta["ok"] is False
    assert "not part of the collab session" in text


def test_write_file_goes_through_the_session():
    collab, tools = tools_of({"notes.md": "old\n"})
    text, meta = tools["write_file"]("notes.md", "new\n")
    assert collab.documents["notes.md"] == "new\n"
    assert meta["files"] == ["notes.md"]
    assert "collab session" in text
    assert "wrote" in text


def test_write_file_creates_an_unshared_path():
    collab, tools = tools_of({})
    text, meta = tools["write_file"]("new.md", "hello\n")
    assert collab.documents["new.md"] == "hello\n"
    assert meta["ok"] is True
    assert "created" in text


def test_update_file_replaces_one_occurrence():
    collab, tools = tools_of({"app.py": 'return "hi"\n'})
    _, meta = tools["update_file"]("app.py", '"hi"', '"hello"')
    assert collab.documents["app.py"] == 'return "hello"\n'
    assert meta["ok"] is True


def test_update_file_refuses_an_ambiguous_replacement():
    collab, tools = tools_of({"a.txt": "x\nx\n"})
    text, meta = tools["update_file"]("a.txt", "x", "y")
    assert meta["ok"] is False
    assert "found 2 times" in text
    assert collab.documents["a.txt"] == "x\nx\n"


def test_update_file_can_replace_all_occurrences():
    collab, tools = tools_of({"a.txt": "x\nx\n"})
    _, meta = tools["update_file"]("a.txt", "x", "y", replace_all=True)
    assert collab.documents["a.txt"] == "y\ny\n"
    assert meta["ok"] is True


def test_list_files_filters_on_a_prefix():
    _, tools = tools_of({"src/a.py": "", "src/b.py": "", "README.md": ""})
    text, _ = tools["list_files"]("src")
    assert text.splitlines() == ["src/a.py", "src/b.py"]


def test_list_files_on_an_empty_session():
    _, tools = tools_of({})
    text, meta = tools["list_files"]()
    assert "no files" in text
    assert meta["ok"] is True
