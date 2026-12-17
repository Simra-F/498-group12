"""Public symbols of a repository, for any of the supported languages, and repo-wide renames.

The language of a file is decided by its extension, so one repository can mix languages and every caller stays
language-agnostic: extract(files) -> {name: path}. Only the public, top-level interface is tracked (what other
code and the agents depend on, and what drifts when contributors refactor):

  JavaScript / TypeScript  top-level function / const / let / var / class
  Python                   top-level def / class / NAME = ... (column 0)
  Java                     public classes/interfaces/enums/records, public methods, public static final constants
  C / C++                  declarations in headers (.h / .hpp): functions, extern / constexpr constants, types

Files under test directories are ignored. Regex extractors are enough for the controlled sandboxes in repos/;
a tree-sitter or universal-ctags extractor can replace `_extract_file` for arbitrary codebases.
"""
from __future__ import annotations
import re

JS_TOP = re.compile(r"^(?:export\s+)?(?:async\s+)?(?:function\s*\*?\s*([A-Za-z_$][\w$]*)|(?:const|let|var|class)\s+([A-Za-z_$][\w$]*))", re.M)
PY_TOP = re.compile(r"^(?:async\s+def|def|class)\s+([A-Za-z_]\w*)|^([A-Za-z_]\w*)\s*(?::[^=\n]+)?=(?!=)", re.M)
JAVA_TYPE = re.compile(r"^\s*public\s+(?:final\s+|abstract\s+|sealed\s+)*(?:class|interface|enum|record)\s+(\w+)", re.M)
JAVA_CONST = re.compile(r"^\s*public\s+static\s+final\s+[\w<>\[\],.? ]+?\s+([A-Z][A-Z0-9_]*)\s*=", re.M)
JAVA_METHOD = re.compile(r"^\s*public\s+(?:static\s+)?(?:final\s+)?(?:synchronized\s+)?(?:<[^>]+>\s+)?[\w<>\[\],.?]+(?:\s*<[^>]*>)?(?:\[\])?\s+(\w+)\s*\(", re.M)
CPP_FUNC = re.compile(r"^\s*(?:inline\s+|static\s+|extern\s+)*(?:const\s+)?[\w:]+(?:<[^;()]*>)?(?:\s*[*&]+\s*|\s+)(\w+)\s*\([^;{]*\)\s*(?:const\s*)?(?:noexcept\s*)?;", re.M)
CPP_CONST = re.compile(r"^\s*(?:extern\s+(?:const\s+)?|(?:inline\s+)?constexpr\s+)[\w:<>,\s*&]+?\b(\w+)\s*(?:=|;|\[)", re.M)
CPP_TYPE = re.compile(r"^\s*(?:struct|class|enum(?:\s+class)?)\s+(\w+)\s*[{:]|^\s*using\s+(\w+)\s*=", re.M)

LANG_OF = {".js": "javascript", ".mjs": "javascript", ".ts": "typescript", ".py": "python", ".java": "java",
           ".h": "cpp", ".hpp": "cpp", ".hh": "cpp"}
SOURCE_EXT = (".js", ".mjs", ".ts", ".py", ".java", ".h", ".hpp", ".hh", ".c", ".cc", ".cpp", ".cxx")
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|_test\.\w+$|\.test\.[jt]s$|Test\.java$")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{2,30}$")
RESERVED = set("""break case catch class const continue debugger default delete do else export extends finally for function
if import in instanceof let new return super switch this throw try typeof var void while with yield async await null true
false undefined document window localStorage module require console def lambda pass raise from global nonlocal assert
del elif except is not and or None True False self print abstract boolean byte char double enum final float goto
implements int interface long native package private protected public short static strictfp synchronized throws
transient volatile auto bool constexpr explicit extern friend inline mutable namespace noexcept operator register
signed sizeof struct template typedef typename union unsigned using virtual wchar_t main std string vector map""".split())


def language(path: str):
    for ext, lang in LANG_OF.items():
        if path.endswith(ext):
            return lang
    return None


def _extract_file(path: str, text: str) -> dict:
    """{name: kind} for one source file. kind: function | constant | type."""
    lang, out = language(path), {}
    if lang in ("javascript", "typescript"):
        for m in JS_TOP.finditer(text):
            out[m.group(1) or m.group(2)] = "function"
    elif lang == "python":
        for m in PY_TOP.finditer(text):
            name = m.group(1) or m.group(2)
            if not name.startswith("__"):
                out[name] = "constant" if m.group(2) else ("type" if re.match(rf"^class\s+{name}", m.group(0)) else "function")
    elif lang == "java":
        types = set(JAVA_TYPE.findall(text))
        out.update({n: "type" for n in types})
        out.update({n: "constant" for n in JAVA_CONST.findall(text)})
        out.update({n: "function" for n in JAVA_METHOD.findall(text) if n not in types and n not in out})
    elif lang == "cpp":
        out.update({n: "function" for n in CPP_FUNC.findall(text)})
        out.update({n: "constant" for n in CPP_CONST.findall(text) if n not in out})
        for a, b in CPP_TYPE.findall(text):
            out[a or b] = "type"
    return {n: k for n, k in out.items() if n and n not in RESERVED}


def extract_kinds(files: dict) -> dict:
    """{symbol: (path, kind)} for the public symbols of every source file outside test directories."""
    out = {}
    for path, text in files.items():
        if text and language(path) and not TEST_PATH.search(path):
            for name, kind in _extract_file(path, text).items():
                out[name] = (path, kind)
    return out


def extract(files: dict) -> dict:
    """{symbol: path}."""
    return {n: p for n, (p, _) in extract_kinds(files).items()}


def renameable(files: dict) -> set:
    """Symbols a contributor may rename without moving files: functions and constants, not types (a public Java
    class must live in a file of the same name) and not entry points."""
    return {n for n, (_, kind) in extract_kinds(files).items() if kind != "type" and n != "main"}


def rename(files: dict, old: str, new: str) -> dict:
    """{path: new_content} for every file that mentions `old` as a whole word."""
    pat = re.compile(rf"(?<![\w$]){re.escape(old)}(?![\w$])")
    return {p: pat.sub(new, t) for p, t in files.items() if t and pat.search(t)}


def mentions(name: str, text: str) -> bool:
    return re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text) is not None


def valid_new_name(name, taken) -> bool:
    return bool(isinstance(name, str) and IDENT.match(name) and name not in RESERVED and name not in taken)


def identifiers(files: dict) -> set:
    """Every identifier-looking token in the source files (used to avoid rename collisions with locals)."""
    return {t for p, text in files.items() if p.endswith(SOURCE_EXT) for t in re.findall(r"[A-Za-z_$][\w$]*", text or "")}
