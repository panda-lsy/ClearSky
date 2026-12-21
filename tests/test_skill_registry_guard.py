from opensky import skills


def test_removal_is_limited_to_unambiguous_registered_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(skills, "skills_dir", lambda: tmp_path)
    md = "---\nname: demo\ndescription: Example\n---\nHello"
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "SKILL.md").write_text(md)
    other = tmp_path / "notes"
    other.mkdir()
    (other / "keep.txt").write_text("keep")
    assert not skills.delete_skill("notes")
    assert not skills.delete_skill("unknown")
    assert not skills.delete_skill("")
    (tmp_path / "demo.md").write_text(md)
    assert not skills.delete_skill("demo")
    (tmp_path / "demo.md").unlink()
    assert skills.delete_skill("demo")
    assert not folder.exists()
    assert (other / "keep.txt").read_text() == "keep"


def test_registered_markdown_and_linked_entry_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(skills, "skills_dir", lambda: tmp_path)
    doc = tmp_path / "example.md"
    doc.write_text("# Example")
    # Mock the platform classifier: CI does not require Windows symlink privileges.
    original = skills._linked
    monkeypatch.setattr(skills, "_linked", lambda path: path == doc or original(path))
    assert not skills.delete_skill("example")
    assert doc.is_file()
    monkeypatch.setattr(skills, "_linked", original)
    assert skills.delete_skill("example")
    assert not doc.exists()
