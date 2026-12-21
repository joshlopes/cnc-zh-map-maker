"""The texts of the window: the two languages agree, and the GUI holds no text of its own."""

from __future__ import annotations

import ast
import re
import string
import sys
from pathlib import Path

import pytest

from cnc_zh_map_maker import generator, i18n

GUI_SOURCE = Path(i18n.__file__).with_name("gui.py")
ENGLISH = i18n.TEXTS["en"]

# Keys with the same text in every language, on purpose: the name of the
# program and words that are the same in Portuguese.
SAME_ON_PURPOSE = {"app.name", "row.layout", "value.layout.auto", "legend.tech"}
# The GUI makes these keys from a value: f"value.{group}.{value}".
MADE_KEYS = ("value.", "issue.", "tab.", "describe.example.", "repair.", "error.")
# Brazilian words that European Portuguese does not use for these things.
BRAZILIAN = {"arquivo", "arquivos", "tela", "salvar", "você", "usuário", "aplicativo", "deletar"}


@pytest.fixture(autouse=True)
def english():
    """The language is one value for the whole program: each test starts in English."""
    i18n.set_language("en")
    yield
    i18n.set_language("en")


def places(text: str) -> set:
    """The names of the places for values in a text: {"name"} for "Created '{name}'"."""
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


# ── The tables ─────────────────────────────────────────────────────────────

def test_every_language_has_a_table_and_a_name():
    assert set(i18n.TEXTS) == set(i18n.LANGUAGES) == {"en", "pt"}
    assert i18n.LANGUAGES == {"en": "English", "pt": "Português"}


@pytest.mark.parametrize("language", sorted(i18n.TEXTS))
def test_each_language_has_the_same_keys(language):
    table = i18n.TEXTS[language]
    assert sorted(set(ENGLISH) - set(table)) == [], "keys with no text in this language"
    assert sorted(set(table) - set(ENGLISH)) == [], "keys that English does not have"


@pytest.mark.parametrize("language", sorted(i18n.TEXTS))
def test_no_text_is_empty(language):
    for key, text in i18n.TEXTS[language].items():
        assert isinstance(text, str) and text.strip(), key
        assert text == text.strip(), f"{key} starts or ends with a space"


@pytest.mark.parametrize("language", sorted(i18n.TEXTS))
def test_the_places_for_values_are_the_same_as_in_english(language):
    for key, text in i18n.TEXTS[language].items():
        assert places(text) == places(ENGLISH[key]), key
        assert not any(name == "" or name.isdigit() for name in places(text)), f"{key}: a place needs a name"


@pytest.mark.parametrize("language", sorted(i18n.TEXTS))
def test_the_marks_stay(language):
    # The info panel gives a colour to a line that starts with a check mark or a cross.
    for key, text in ENGLISH.items():
        if text[0] in "✓✗●":
            assert i18n.TEXTS[language][key][0] == text[0], key


def test_portuguese_is_translated():
    portuguese = i18n.TEXTS["pt"]
    same = {key for key, text in ENGLISH.items() if portuguese[key] == text}
    assert same == SAME_ON_PURPOSE


def test_portuguese_is_european_portuguese():
    for key, text in i18n.TEXTS["pt"].items():
        words = set(re.findall(r"[a-zà-ÿ]+", text.lower()))
        assert not words & BRAZILIAN, key
    portuguese = i18n.TEXTS["pt"]
    assert portuguese["button.generate"] == "Gerar mapa"
    assert portuguese["quick.opponents"] == "Adversários"
    assert portuguese["button.save"] == "Guardar"
    assert portuguese["preview.title"] == "Pré-visualização"
    assert portuguese["tab.quick"] == "Rápido"


def test_every_choice_of_the_generator_has_a_label():
    # A new value of an option needs a text here. Without one, the window shows the English value.
    choices = {
        "theme": generator.THEMES, "time": generator.TIMES,
        # The size buttons also have "random" (Quick tab) and "custom" (a side in cells).
        "size": ("random",) + generator.SIZES + ("custom",),
        "layout": generator.LAYOUTS, "ground": generator.GROUNDS, "middle": generator.MIDDLES,
        "edge": generator.EDGES, "trees": generator.TREE_AMOUNTS,
    }
    needed = {f"value.{group}.{value}" for group, values in choices.items() for value in values}
    needed |= {
        f"value.switch.{key}" for key, value in generator.MapOptions().to_dict().items() if isinstance(value, bool)
    }
    labels = {key for key in ENGLISH if key.startswith("value.")}
    assert sorted(needed - labels) == [], "choices with no label"
    assert sorted(labels - needed) == [], "labels for choices that the generator does not have"


def test_an_example_of_the_describe_tab_gives_the_same_map_in_each_language():
    # The keyword reader knows English and Portuguese words. A person who
    # clicks an example gets the same choices in the two languages.
    examples = ["describe.default"] + sorted(key for key in ENGLISH if key.startswith("describe.example."))
    assert len(examples) == 5
    for key in examples:
        wanted = dict(generator.options_from_text(ENGLISH[key]).to_dict(), name="")
        assert wanted != dict(generator.MapOptions().to_dict(), name=""), f"{key}: the reader found no keyword"
        for language, table in i18n.TEXTS.items():
            found = dict(generator.options_from_text(table[key]).to_dict(), name="")   # the name is the first words
            assert found == wanted, f"{key} in {language}"


def test_each_issue_text_belongs_to_a_code_of_the_validator():
    # A text for a code that the validator does not give is never shown.
    source = Path(i18n.__file__).with_name("validate.py").read_text(encoding="utf-8")
    codes = [key[len("issue."):] for key in ENGLISH if key.startswith("issue.")]
    assert len(codes) > 10
    for code in codes:
        assert f'"{code}"' in source, code


def test_each_error_of_the_ai_mode_has_a_text():
    # The window shows the text for the code of the error. English is the text of the error itself.
    from cnc_zh_map_maker.ai_generator import ERROR_TEXTS, MapGenerationError

    codes = {key[len("error."):] for key in ENGLISH if key.startswith("error.")}
    assert codes == set(ERROR_TEXTS) | {"unknown"}
    for code, english in ERROR_TEXTS.items():
        assert ENGLISH[f"error.{code}"] == english, code
        values = {name: 7 for name in places(english)}
        assert str(MapGenerationError(code, **values)) == english.format(**values)


# ── t() ────────────────────────────────────────────────────────────────────

def test_t_gives_the_text_of_the_current_language():
    assert i18n.get_language() == "en"
    assert i18n.t("button.generate") == "Generate Map"
    assert i18n.set_language("pt") == "pt"
    assert i18n.get_language() == "pt"
    assert i18n.t("button.generate") == "Gerar mapa"


def test_t_puts_the_values_in():
    assert i18n.t("status.created", name="Hill 2P") == "Created 'Hill 2P'"
    i18n.set_language("pt")
    assert i18n.t("status.created", name="Hill 2P") == "Mapa 'Hill 2P' criado"
    assert i18n.t("info.players", players=4, width=250, height=250) == "4 jogadores, 250 x 250 células"


def test_t_is_safe():
    assert i18n.t("no.such.key") == "no.such.key"
    assert i18n.t("no.such.key", name="x") == "no.such.key"
    # A value that is missing leaves the text as it is; a value too many does no harm.
    assert i18n.t("status.created") == "Created '{name}'"
    assert i18n.t("status.created", other="x") == "Created '{name}'"
    assert i18n.t("status.ready", name="x") == "Ready"
    assert i18n.t("{broken", name="x") == "{broken"


def test_t_falls_back_to_english(monkeypatch):
    shorter = dict(i18n.TEXTS["pt"])
    del shorter["button.generate"]
    monkeypatch.setitem(i18n.TEXTS, "pt", shorter)
    i18n.set_language("pt")
    assert i18n.t("button.generate") == "Generate Map"
    assert i18n.t("button.save") == "Guardar"


@pytest.mark.parametrize("code", ["xx", "", "PT", None, 5, ["pt"]])
def test_an_unknown_language_gives_english(code):
    i18n.set_language("pt")
    assert i18n.set_language(code) == "en"
    assert i18n.t("button.generate") == "Generate Map"


def test_has_text():
    assert i18n.has_text("value.theme.snow")
    assert not i18n.has_text("value.theme.moon")


# ── The language of the system ─────────────────────────────────────────────

@pytest.mark.parametrize("name", ["pt_PT", "pt_BR", "pt_PT.UTF-8", "pt-PT", "pt", "PT_pt", "Portuguese_Portugal.1252"])
def test_a_portuguese_system_starts_in_portuguese(monkeypatch, name):
    monkeypatch.setattr(i18n, "_os_locale", lambda: name)
    assert i18n.default_language() == "pt"


@pytest.mark.parametrize(
    "name", ["en_US", "en_GB.UTF-8", "es_ES", "fr_FR.UTF-8", "English_United States.1252", "C", "", None],
)
def test_another_system_starts_in_english(monkeypatch, name):
    monkeypatch.setattr(i18n, "_os_locale", lambda: name)
    assert i18n.default_language() == "en"


def test_the_default_language_does_not_raise(monkeypatch):
    def broken():
        raise OSError("no locale today")

    monkeypatch.setattr(i18n, "_os_locale", broken)
    assert i18n.default_language() == "en"


def test_the_default_language_is_a_language():
    assert i18n.default_language() in i18n.LANGUAGES


@pytest.mark.skipif(sys.platform == "win32", reason="Windows gives the language of its menus, not of the environment")
def test_the_system_language_comes_from_the_environment(monkeypatch):
    for variable in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LANG", "pt_PT.UTF-8")
    assert i18n._os_locale() == "pt_PT.UTF-8"
    assert i18n.default_language() == "pt"
    monkeypatch.setenv("LC_ALL", "C")              # "C" says nothing about the language
    assert i18n.default_language() == "pt"
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")    # LC_ALL comes before LANG
    assert i18n.default_language() == "en"


@pytest.mark.parametrize("language_id, name, language", [
    (0x0816, "pt_PT", "pt"),       # Portuguese (Portugal)
    (0x0416, "pt_BR", "pt"),       # Portuguese (Brazil)
    (0x7C16, "pt", "pt"),          # a Portuguese that Python has no name for
    (0x0409, "en_US", "en"),       # English (United States)
    (0x040C, "fr_FR", "en"),       # French: the window has no French
])
def test_windows_gives_the_language_of_its_menus(monkeypatch, language_id, name, language):
    import ctypes
    import types

    kernel32 = types.SimpleNamespace(GetUserDefaultUILanguage=lambda: language_id)
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(kernel32=kernel32), raising=False)
    monkeypatch.setattr(i18n, "sys", types.SimpleNamespace(platform="win32"))
    assert i18n._os_locale() == name
    assert i18n.default_language() == language


def test_windows_with_no_answer_uses_the_environment(monkeypatch):
    import ctypes
    import types

    def broken():
        raise OSError("no such call")

    kernel32 = types.SimpleNamespace(GetUserDefaultUILanguage=broken)
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(kernel32=kernel32), raising=False)
    monkeypatch.setattr(i18n, "sys", types.SimpleNamespace(platform="win32"))
    for variable in ("LC_ALL", "LC_MESSAGES", "LANGUAGE"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LANG", "pt_PT.UTF-8")
    assert i18n.default_language() == "pt"


# ── The GUI holds no text of its own ───────────────────────────────────────

def gui_tree() -> ast.Module:
    return ast.parse(GUI_SOURCE.read_text(encoding="utf-8"))


def docstrings(tree: ast.Module) -> set:
    """The ids of the string nodes that are docstrings."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


def strings(node: ast.AST, into_calls: bool = True) -> list:
    """The string constants below a node. Without ``into_calls``, what is inside a call is left out.

    A call is the way to a text of i18n: ``t("status.ready")``. A constant
    outside a call is a text that the code holds itself.
    """
    found = []

    def walk(current: ast.AST) -> None:
        if isinstance(current, ast.Constant):
            if isinstance(current.value, str):
                found.append(current)
        elif isinstance(current, ast.FormattedValue):
            walk(current.value)                 # not the format: f"{count:02d}"
        elif not (isinstance(current, ast.Call) and not into_calls):
            for child in ast.iter_child_nodes(current):
                walk(child)

    walk(node)
    return found


def has_letters(text: str) -> bool:
    return any(character.isalpha() for character in text)


KEY_SHAPE = re.compile(r"[a-z_]+(\.[a-z0-9_-]+)+")
KEY_START = re.compile(r"[a-z_]+(\.[a-z0-9_-]+)*\.")
NAMESPACES = {key.split(".")[0] for key in ENGLISH}


def keys_in_the_gui() -> tuple:
    """The keys that gui.py names in full, and the starts of the keys that it makes."""
    full, starts, parts = set(), set(), set()
    tree = gui_tree()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts.update(id(part) for part in node.values)
            first = node.values[0] if node.values else None
            if isinstance(first, ast.Constant) and KEY_START.fullmatch(str(first.value)):
                if first.value.split(".")[0] in NAMESPACES:
                    starts.add(first.value)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in parts:
            if KEY_SHAPE.fullmatch(node.value) and node.value.split(".")[0] in NAMESPACES:
                full.add(node.value)
    return full, starts


def constant_keys(node: ast.AST) -> list:
    """The keys in the place of a key: one constant, or one for each side of ``a if x else b``.

    None in the list: the key comes from a variable or is made from a value.
    """
    if isinstance(node, ast.Constant):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return constant_keys(node.body) + constant_keys(node.orelse)
    assert isinstance(node, (ast.Name, ast.JoinedStr)), ast.dump(node)
    return [None]


def test_every_key_of_the_gui_has_a_text():
    full, starts = keys_in_the_gui()
    assert len(full) > 80                      # the scan finds the keys
    assert sorted(full - set(ENGLISH)) == []
    for start in starts:
        assert any(key.startswith(start) for key in ENGLISH), start
    assert sorted(starts) == sorted(MADE_KEYS)


def test_every_call_of_t_in_the_gui_names_a_key_and_gives_its_values():
    calls = 0
    for node in ast.walk(gui_tree()):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name not in ("t", "_set_status"):
            continue
        calls += 1
        given = {keyword.arg for keyword in node.keywords} - {"color"}
        for key in constant_keys(node.args[0]):
            if key is not None:
                assert key in ENGLISH, f"line {node.lineno}: {key}"
                assert given == places(ENGLISH[key]), f"line {node.lineno}: the values do not fit the text of {key}"
    assert calls > 40                          # the scan finds the calls


def test_every_text_has_a_use_in_the_gui():
    full, _ = keys_in_the_gui()
    unused = {key for key in ENGLISH if key not in full and not key.startswith(MADE_KEYS)}
    assert sorted(unused) == []


# Methods of the window that take a key, and the place of the key in their arguments.
KEY_ARGUMENT = {"_set_status": 0, "_tr": 1, "_row": 1, "_hint": 1}


def test_the_gui_gives_no_literal_text_to_a_widget():
    """A text for a person must come from t(): look at the places where the GUI gives a text."""
    found = []
    for node in ast.walk(gui_tree()):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        owner = node.func.value if isinstance(node.func, ast.Attribute) else None
        suspects = [
            keyword.value for keyword in node.keywords
            if keyword.arg in ("text", "title", "message", "detail", "label")
        ]
        if isinstance(owner, ast.Name) and owner.id in ("messagebox", "filedialog"):
            suspects += node.args                       # the title and the message of a box
        elif name == "title":
            suspects += node.args                       # the title of the window
        elif name == "insert":
            suspects += node.args[1:2]                  # the text that goes in a text field
        elif name in KEY_ARGUMENT and len(node.args) > KEY_ARGUMENT[name]:
            for key in constant_keys(node.args[KEY_ARGUMENT[name]]):
                if key is not None and key not in ENGLISH:
                    found.append(f"line {node.lineno}: {name} needs a key, not {key!r}")
        for suspect in suspects:
            found += [
                f"line {constant.lineno}: {constant.value!r}"
                for constant in strings(suspect, into_calls=False) if has_letters(constant.value)
            ]
    assert found == []


# A text for a person has words with a space between them. One code string
# has this shape too: the name of the font.
NOT_FOR_A_PERSON = {"Segoe UI"}


def test_the_gui_holds_no_sentence():
    tree = gui_tree()
    skip = docstrings(tree)
    sentence = re.compile(r"[^\W\d_]{2,}\s+[^\W\d_]{2,}")
    found = [
        f"line {node.lineno}: {node.value!r}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
        and sentence.search(node.value) and node.value not in NOT_FOR_A_PERSON
    ]
    assert found == []


def test_the_scan_finds_a_literal_text():
    # The scans above are only useful if they see a text. Give them one.
    tree = ast.parse('label.config(text="Ready")\nmessagebox.showinfo("Done", message)\nx = f"{n} players found"\n')
    call = tree.body[0].value
    assert [node.value for node in strings(call.keywords[0].value, into_calls=False)] == ["Ready"]
    assert [node.value for node in strings(tree.body[2].value, into_calls=False)] == [" players found"]
    assert strings(ast.parse('t("status.ready")').body[0].value, into_calls=False) == []
