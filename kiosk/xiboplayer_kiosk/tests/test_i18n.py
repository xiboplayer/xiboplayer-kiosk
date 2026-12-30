"""Every text of the assistant is translated into Catalan and Spanish."""

import ast
import gettext
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from xiboplayer_kiosk import i18n

PACKAGE = Path(i18n.__file__).parent
PO = PACKAGE.parent / "po"
LANGUAGES = ("ca", "es")


def texts_in_the_code():
    """(text, plural or None, file) of each call to _, N_ and ngettext."""
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("_", "N_", "ngettext"):
                if path == PACKAGE / "i18n.py":
                    continue
                wanted = node.args[: 2 if node.func.id == "ngettext" else 1]
                texts = [arg.value if isinstance(arg, ast.Constant) else None for arg in wanted]
                if node.func.id == "_" and isinstance(node.args[0], ast.Name | ast.Attribute | ast.Subscript):
                    continue  # marked with N_ where it is written
                assert all(isinstance(t, str) and t for t in texts), f"{path.name}:{node.lineno} is not a plain text"
                found.append((texts[0], texts[1] if len(texts) > 1 else None, f"{path.name}:{node.lineno}"))
    return found


class Missing(gettext.NullTranslations):
    """Stands behind a translation and says what it does not have."""

    def gettext(self, message):
        raise KeyError(message)

    def ngettext(self, msgid1, msgid2, n):
        raise KeyError(msgid1)


@pytest.fixture(scope="module")
def locale_dir(tmp_path_factory):
    assert shutil.which("msgfmt"), "msgfmt (package gettext) is needed for these tests"
    directory = tmp_path_factory.mktemp("locale")
    for name in LANGUAGES:
        target = directory / name / "LC_MESSAGES" / f"{i18n.DOMAIN}.mo"
        target.parent.mkdir(parents=True)
        # msgfmt leaves out what is not translated, or marked as uncertain.
        subprocess.run(["msgfmt", "--check", "-o", target, PO / f"{name}.po"], check=True)
    return directory


def fields(text):
    return sorted(re.findall(r"\{\w*\}", text))


def test_there_are_texts():
    assert len(texts_in_the_code()) > 5


@pytest.mark.parametrize("name", LANGUAGES)
def test_every_text_is_translated(locale_dir, name):
    texts = gettext.translation(i18n.DOMAIN, locale_dir, languages=[name])
    texts.add_fallback(Missing())
    missing = []
    for text, plural, where in texts_in_the_code():
        try:
            shown = [texts.gettext(text)] if plural is None else [texts.ngettext(text, plural, n) for n in (1, 2, 5)]
        except KeyError:
            missing.append(f"{where}: {text}")
            continue
        for number, translation in enumerate(shown):
            source = plural if plural and number else text
            assert translation.strip(), f"empty translation of {text!r}"
            assert fields(translation) == fields(source), f"{name}: the fields of {text!r} differ"
            assert translation.endswith(("…", "...")) == source.endswith(("…", "..."))
    assert not missing, f"not translated into {name}:\n" + "\n".join(missing)


@pytest.mark.parametrize("name", [*LANGUAGES, "template"])
def test_the_files_have_no_old_texts(name):
    path = PO / (f"{name}.po" if name != "template" else f"{i18n.DOMAIN}.pot")
    content = path.read_text()
    assert "#~" not in content and "#, fuzzy" not in content.partition('msgid ""')[2]
    listed = {ast.literal_eval("(" + block + ")")
              for block in re.findall(r'^msgid ((?:"(?:[^"\\]|\\.)*"\s*)+)', content, re.M)} - {""}
    assert listed == {text for text, _plural, _where in texts_in_the_code()}


@pytest.mark.parametrize("environment, setting, expected", [
    ({"LANG": "ca_ES.UTF-8"}, "es_ES.UTF-8", "ca_ES.UTF-8"),
    ({}, "es_ES.UTF-8", "es_ES.UTF-8"),
    ({"LANG": "C.UTF-8"}, "ca_ES.UTF-8", "ca_ES.UTF-8"),
    ({"LANG": "ca_ES.UTF-8", "LC_ALL": "es_ES.UTF-8"}, "en_GB.UTF-8", "es_ES.UTF-8"),
])
def test_the_language_is_the_one_of_the_kiosk(monkeypatch, environment, setting, expected):
    monkeypatch.setattr(i18n.status, "locale_status", lambda: setting)
    assert i18n.language(environment) == expected


@pytest.mark.parametrize("lang, languages, text, tag", [
    ("ca_ES.UTF-8", "", "Afegeix contingut", "ca"),
    ("es_MX.UTF-8", "", "Añadir contenido", "es"),
    ("en_GB.UTF-8", "", "Add content", "en"),
    ("en_GB.UTF-8", "fr:ca", "Afegeix contingut", "ca"),
    ("ca_ES.UTF-8", "en_GB:en", "Add content", "en"),
    ("fr_FR.UTF-8", "", "Add content", "en"),
])
def test_setup(monkeypatch, locale_dir, lang, languages, text, tag):
    for name in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", lang)
    monkeypatch.setenv("LANGUAGE", languages)
    monkeypatch.setattr(i18n, "_texts", i18n._texts)
    monkeypatch.setattr(i18n.locale, "setlocale", lambda *_: "")
    i18n.setup(locale_dir)
    assert i18n._("Add content") == text
    assert i18n.tag() == tag, "the CMS answers in the language of the window"
