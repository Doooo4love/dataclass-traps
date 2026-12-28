"""Scan Python for dataclass mistakes that bite silently.

Dataclasses look like plain class annotations, which is exactly
why they hurt. ``items: list = []`` does not give every instance
its own list; the dataclass machinery rejects it at class
creation time, and the custom-mutable version it cannot reject
(``box: Box = Box()``) quietly shares one object across every
instance. ``field(default_factory=[])`` passes a list where a
callable belongs and only fails when somebody constructs the
class. A frozen dataclass with a ``list`` field looks immutable
and hashable until ``hash()`` raises ``TypeError`` or somebody
appends to the list. ``__post_init__`` assigning ``self.x`` on a
frozen class raises ``FrozenInstanceError`` on the first
construction. An ``InitVar`` that no ``__post_init__`` consumes
is accepted by ``__init__`` and then thrown away, and
``self.that_initvar`` in a method raises ``AttributeError``
because InitVars are never stored. A field with ``init=False``
and no default simply does not exist until something assigns
it, so the first read, ``repr`` or comparison can blow up.

dataclass-traps parses Python source with the standard library
``ast`` module and flags the shapes that produce those bugs,
explaining in plain English what the dataclass machinery
actually does with the code and what to use instead:
``field(default_factory=list)``, ``object.__setattr__`` inside a
frozen ``__post_init__``, ``ClassVar`` for shared state that is
meant to be shared, a ``__post_init__`` whose parameters match
the InitVars, and defaults ordered so the generated
``__init__`` can exist at all. It never imports or executes the
code it scans. Standard library only, Python 3.9+.

Detection is name- and shape-based. It knows that a decorator
called ``dataclass`` and a call called ``field`` are almost
certainly the ones from ``dataclasses``, that ``list``/``dict``/
``set`` annotations hold mutable values, and that a base class
defined in the same file either is or is not a dataclass. It
does not resolve imports into other files, so it cannot know
whether a base class in another module is a dataclass, whether
a custom default object is really mutable, or whether a
``default_factory`` imported from elsewhere returns a fresh
object. That trade is deliberate and documented in the README:
the alternative, resolving the whole environment, would mean
importing the code being scanned.
"""

import argparse
import ast
import json
import os
import sys
from typing import NamedTuple

__version__ = "0.1.0"

SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}

# Stable rule codes. The slug is the human-readable name; the code
# never changes once shipped, so CI baselines can key on it.
RULES = {
    "DC001": "syntax-error",
    "DC002": "mutable-default",
    "DC003": "field-default-mutable",
    "DC004": "shared-call-default",
    "DC005": "default-and-default-factory",
    "DC006": "default-factory-not-callable",
    "DC007": "default-factory-shared-object",
    "DC008": "default-factory-takes-arguments",
    "DC009": "non-default-after-default",
    "DC010": "init-false-no-value",
    "DC011": "order-without-eq",
    "DC012": "unsafe-hash",
    "DC013": "frozen-mutable-field",
    "DC014": "unhashable-dataclass-hashed",
    "DC015": "frozen-post-init-assignment",
    "DC016": "frozen-method-assignment",
    "DC017": "classvar-mutable-shared",
    "DC018": "classvar-field-call",
    "DC019": "initvar-not-consumed",
    "DC020": "initvar-accessed-as-attribute",
    "DC021": "post-init-signature-mismatch",
    "DC022": "post-init-never-called",
    "DC023": "manual-dunder-overrides-generated",
    "DC024": "field-without-annotation",
    "DC025": "unannotated-mutable-class-attribute",
    "DC026": "duplicate-field",
    "DC027": "field-shadows-method",
    "DC028": "field-shadows-builtin",
    "DC029": "private-name-mangled-field",
    "DC030": "bare-container-annotation",
    "DC031": "none-default-non-optional",
    "DC032": "literal-type-mismatch",
    "DC033": "compare-false-field",
    "DC034": "hash-compare-inconsistent",
    "DC035": "sensitive-field-in-repr",
    "DC036": "metadata-misuse",
    "DC037": "unknown-option",
    "DC038": "slots-subclass-without-slots",
    "DC039": "manual-slots-conflict",
    "DC040": "kw-only-init-order",
    "DC041": "base-not-dataclass-fields-ignored",
    "DC042": "shared-default-object",
    "DC043": "order-unorderable-field",
    "DC044": "match-args-excluded-field",
}

SEVERITIES = {
    "DC001": "error", "DC002": "error", "DC003": "error",
    "DC004": "warning", "DC005": "error", "DC006": "error",
    "DC007": "warning", "DC008": "error", "DC009": "error",
    "DC010": "warning", "DC011": "error", "DC012": "warning",
    "DC013": "warning", "DC014": "warning", "DC015": "error",
    "DC016": "warning", "DC017": "warning", "DC018": "warning",
    "DC019": "warning", "DC020": "warning", "DC021": "error",
    "DC022": "warning", "DC023": "warning", "DC024": "error",
    "DC025": "warning", "DC026": "warning", "DC027": "warning",
    "DC028": "info", "DC029": "warning", "DC030": "info",
    "DC031": "warning", "DC032": "warning", "DC033": "info",
    "DC034": "warning", "DC035": "warning", "DC036": "warning",
    "DC037": "error", "DC038": "warning", "DC039": "error",
    "DC040": "info", "DC041": "warning", "DC042": "warning",
    "DC043": "warning", "DC044": "info",
}


class Finding(NamedTuple):
    file: str
    line: int
    col: int
    severity: str  # "error", "warning" or "info"
    code: str       # stable code, e.g. "DC002"
    rule: str       # slug, e.g. "mutable-default"
    message: str

    def __str__(self):
        return "%s:%d:%d: %s %s %s: %s" % (
            self.file, self.line, self.col, self.severity,
            self.code, self.rule, self.message)

    def as_dict(self):
        return {"file": self.file, "line": self.line,
                "col": self.col, "severity": self.severity,
                "code": self.code, "rule": self.rule,
                "message": self.message}


# ------------------------------------------------------------------
# Name classification. Detection is name- and shape-based only:
# the tool has no types and follows no imports into other files,
# so it leans on the names dataclass code conventionally uses.
# ------------------------------------------------------------------

DATACLASS_OPTIONS = {
    "init", "repr", "eq", "order", "unsafe_hash", "frozen",
    "match_args", "kw_only", "slots", "weakref_slot",
}
FIELD_OPTIONS = {
    "default", "default_factory", "init", "repr", "hash",
    "compare", "metadata", "kw_only",
}
# Constructors whose result is a fresh mutable container. As a
# plain default the dataclass machinery rejects the unhashable
# ones at class creation; as a default_factory they are exactly
# right, which is why the same names are fine there.
MUTABLE_CONSTRUCTORS = {
    "list", "dict", "set", "bytearray", "OrderedDict", "Counter",
    "defaultdict", "deque",
}
MUTABLE_ANNOTATIONS = {
    "list", "dict", "set", "bytearray", "List", "Dict", "Set",
    "OrderedDict", "Counter", "defaultdict", "deque",
    "MutableSequence", "MutableMapping", "MutableSet",
}
BARE_CONTAINERS = {
    "list", "dict", "set", "tuple", "frozenset", "List", "Dict",
    "Set", "Tuple", "FrozenSet",
}
# Calls whose result is meant to be fresh per instance: a
# timestamp, a random id, "now". As a default they run once, at
# class definition time, and every instance shares the result.
ONCE_ONLY_CALLS = {
    "now", "utcnow", "today", "time", "monotonic", "uuid1",
    "uuid3", "uuid4", "uuid5", "random", "randint", "choice",
    "token_hex", "token_urlsafe", "token_bytes",
}
# Capitalized constructors that are really immutable values, so
# sharing one default instance is harmless.
IMMUTABLE_CONSTRUCTORS = {
    "Decimal", "Fraction", "Path", "PurePath", "PurePosixPath",
    "PureWindowsPath", "date", "datetime", "time", "timedelta",
    "timezone", "UUID", "frozenset", "tuple", "str", "bytes",
    "int", "float", "bool", "complex",
}
BUILTIN_FIELD_NAMES = {
    "type", "id", "list", "dict", "set", "str", "int", "float",
    "bool", "input", "format", "hash", "object", "property",
    "range", "filter", "map", "sum", "min", "max", "len",
    "open", "bytes", "tuple", "super", "vars", "dir",
}
SENSITIVE_HINTS = (
    "password", "passwd", "secret", "token", "api_key", "apikey",
    "private_key", "credential", "auth_key",
)
SCALAR_ANNOTATIONS = {
    "int", "str", "float", "bool", "bytes", "complex",
}
SKIP_DIRS = {".git", "__pycache__", "venv", ".venv", ".tox",
             "node_modules", ".mypy_cache", ".pytest_cache",
             ".eggs", "dist", "build"}


def _dotted(node):
    """Dotted path of a Name/Attribute chain, else None."""
    parts = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def _short_name(node):
    """Last component of a call target / name chain, else None."""
    func = node.func if isinstance(node, ast.Call) else node
    name = _dotted(func)
    if name:
        return name.rsplit(".", 1)[-1]
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _is_field_call(node):
    return isinstance(node, ast.Call) and \
        _short_name(node) == "field"


def _kwargs(call):
    """Keyword arguments of a call as {name: value node}."""
    out = {}
    for kw in call.keywords:
        if kw.arg is not None:
            out[kw.arg] = kw.value
    return out


def _literal_bool(node):
    """True/False for a literal bool node, else None."""
    if isinstance(node, ast.Constant) and \
            isinstance(node.value, bool):
        return node.value
    return None


def _is_none(node):
    return isinstance(node, ast.Constant) and node.value is None


def _annotation_text(node):
    if node is None:
        return ""
    if isinstance(node, ast.Constant) and \
            isinstance(node.value, str):
        return node.value
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _annotation_kind(node):
    """'classvar', 'initvar' or 'field' for an annotation node."""
    text = _annotation_text(node)
    # Strip string quotes / Annotated wrappers textually; the
    # shape checks below only need the head name.
    head = text.strip().strip("'\"")
    for prefix in ("typing.", "t."):
        if head.startswith(prefix):
            head = head[len(prefix):]
    if head.startswith("ClassVar") and \
            (len(head) == 8 or head[8] in "[ "):
        return "classvar"
    if head.startswith("InitVar") and \
            (len(head) == 7 or head[7] in "[ "):
        return "initvar"
    return "field"


def _annotation_base(node):
    """Head type name of an annotation: list[int] -> 'list'.

    Unwraps Optional[...]/Annotated[...] and 'X | None' unions to
    the first non-None member. Returns None when the shape is
    not a plain name/subscript.
    """
    if node is None:
        return None
    if isinstance(node, ast.Constant) and \
            isinstance(node.value, str):
        # String annotation: re-parse it as an expression.
        try:
            node = ast.parse(node.value, mode="eval").body
        except SyntaxError:
            return None
    if isinstance(node, ast.BinOp) and \
            isinstance(node.op, ast.BitOr):
        for side in (node.left, node.right):
            if _is_none(side):
                continue
            base = _annotation_base(side)
            if base:
                return base
        return None
    if isinstance(node, ast.Subscript):
        head = _short_name(node.value)
        if head in ("Optional", "Annotated", "Final"):
            inner = node.slice
            if isinstance(inner, ast.Tuple) and inner.elts:
                inner = inner.elts[0]
            return _annotation_base(inner)
        if head == "Union":
            inner = node.slice
            elts = inner.elts if isinstance(inner, ast.Tuple) \
                else [inner]
            for elt in elts:
                if _is_none(elt):
                    continue
                base = _annotation_base(elt)
                if base:
                    return base
            return None
        return head
    return _short_name(node)


def _is_mutable_value(node):
    """A literal / constructor call making a fresh mutable."""
    if isinstance(node, (ast.List, ast.Dict, ast.Set,
                         ast.ListComp, ast.DictComp,
                         ast.SetComp)):
        return True
    if isinstance(node, ast.Call):
        return _short_name(node) in MUTABLE_CONSTRUCTORS
    return False


def _is_shared_call_default(node):
    """A call default that runs once and is then shared.

    Covers the classic ``datetime.now()`` / ``uuid.uuid4()``
    shapes and capitalized class instantiation (``Box()``),
    which the dataclass mutable-default check cannot reject
    when the class is hashable. Known immutable constructors
    (``Decimal('1')``, ``Path('x')``) are exempt.
    """
    if not isinstance(node, ast.Call):
        return False
    short = _short_name(node)
    if short is None or short in MUTABLE_CONSTRUCTORS:
        return False
    if short in ONCE_ONLY_CALLS:
        return True
    if short in IMMUTABLE_CONSTRUCTORS:
        return False
    return short[:1].isupper()


class _Field(object):
    """One annotated attribute of a dataclass."""

    def __init__(self, node, name, kind, value, options):
        self.node = node            # AnnAssign
        self.name = name
        self.kind = kind            # field / classvar / initvar
        self.annotation = node.annotation
        self.value = value          # assigned value or None
        self.options = options      # field() kwargs or {}
        self.is_field_call = _is_field_call(value) \
            if value is not None else False

    def option_bool(self, key, default=None):
        if key in self.options:
            value = _literal_bool(self.options[key])
            if value is not None:
                return value
        return default

    @property
    def has_default(self):
        if self.is_field_call:
            return "default" in self.options or \
                "default_factory" in self.options
        return self.value is not None

    @property
    def init(self):
        return self.option_bool("init", True)

    def kw_only(self, class_kw_only):
        value = self.option_bool("kw_only", None)
        if value is not None:
            return value
        return bool(class_kw_only)


class _ClassInfo(object):
    """One class definition and what the scanner knows of it."""

    def __init__(self, node):
        self.node = node
        self.name = node.name
        self.is_dataclass = False
        self.options = {}       # dataclass() kwargs
        self.decorator = None   # the dataclass decorator node
        self.fields = []        # _Field, declaration order
        self.methods = {}       # name -> FunctionDef
        self.bases = []         # base class short names
        self.manual_slots = None  # __slots__ value node

    def option_bool(self, key, default=None):
        if key in self.options:
            value = _literal_bool(self.options[key])
            if value is not None:
                return value
        return default

    @property
    def frozen(self):
        return self.option_bool("frozen", False)

    @property
    def eq(self):
        return self.option_bool("eq", True)

    @property
    def order(self):
        return self.option_bool("order", False)

    @property
    def slots(self):
        return self.option_bool("slots", False)

    def real_fields(self):
        return [f for f in self.fields if f.kind == "field"]

    def initvars(self):
        return [f for f in self.fields if f.kind == "initvar"]


def _self_assignments(func):
    """Attribute names assigned via ``self.x = ...`` in a method,
    plus names set through ``object.__setattr__(self, 'x', ...)``.
    Returns (plain, via_object_setattr)."""
    plain = []       # (name, node)
    via_object = set()
    for node in ast.walk(func):
        if isinstance(node, (ast.Assign, ast.AnnAssign,
                             ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) \
                else [node.target]
            for target in targets:
                if isinstance(target, ast.Attribute) and \
                        isinstance(target.value, ast.Name) and \
                        target.value.id == "self":
                    plain.append((target.attr, node))
        elif isinstance(node, ast.Call) and \
                _short_name(node) == "__setattr__" and \
                len(node.args) >= 2 and \
                isinstance(node.args[1], ast.Constant) and \
                isinstance(node.args[1].value, str):
            via_object.add(node.args[1].value)
    return plain, via_object


class _Scanner(object):
    def __init__(self, text, filename):
        self.text = text
        self.filename = filename
        self.findings = []
        self.classes = {}       # name -> _ClassInfo (last wins)
        self.class_list = []

    def add(self, node, code, message):
        line = getattr(node, "lineno", 1) or 1
        col = (getattr(node, "col_offset", 0) or 0) + 1
        self.findings.append(Finding(
            self.filename, line, col, SEVERITIES[code], code,
            RULES[code], message))

    def run(self):
        try:
            tree = ast.parse(self.text, filename=self.filename)
        except SyntaxError as exc:
            line = exc.lineno or 1
            col = exc.offset or 1
            self.findings.append(Finding(
                self.filename, line, col, "error", "DC001",
                RULES["DC001"],
                "this file does not parse (%s), so nothing in "
                "it was scanned; fix the syntax error first -- "
                "a dataclass that cannot be parsed also cannot "
                "be imported, so every importer is already "
                "broken" % (exc.msg or "syntax error")))
            return self._sorted()
        self._collect_classes(tree)
        for info in self.class_list:
            if info.is_dataclass:
                self._check_dataclass(info)
            self._check_slots_subclass(info)
        self._check_hashed_unhashable(tree)
        self._check_match_args(tree)
        return self._sorted()

    def _sorted(self):
        return sorted(self.findings,
                      key=lambda f: (f.line, f.col, f.code))

    # ----------------------------------------------------------
    # Collecting classes, fields, methods
    # ----------------------------------------------------------
    def _collect_classes(self, tree):
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            info = _ClassInfo(node)
            for base in node.bases:
                short = _short_name(base)
                if short:
                    info.bases.append(short)
            for deco in node.decorator_list:
                target = deco.func if isinstance(deco, ast.Call) \
                    else deco
                if _short_name(target) == "dataclass":
                    info.is_dataclass = True
                    info.decorator = deco
                    if isinstance(deco, ast.Call):
                        info.options = _kwargs(deco)
            for stmt in node.body:
                if isinstance(stmt, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    info.methods[stmt.name] = stmt
                elif isinstance(stmt, ast.AnnAssign) and \
                        isinstance(stmt.target, ast.Name):
                    name = stmt.target.id
                    kind = _annotation_kind(stmt.annotation)
                    options = _kwargs(stmt.value) \
                        if _is_field_call(stmt.value) else {}
                    info.fields.append(_Field(
                        stmt, name, kind, stmt.value, options))
                elif isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and \
                                target.id == "__slots__":
                            info.manual_slots = stmt.value
            self.classes[info.name] = info
            self.class_list.append(info)

    # ----------------------------------------------------------
    # Per-dataclass checks
    # ----------------------------------------------------------
    def _check_dataclass(self, info):
        self._check_options(info)
        self._check_class_options(info)
        self._check_fields(info)
        self._check_ordering(info)
        self._check_post_init(info)
        self._check_manual_dunders(info)
        self._check_manual_slots(info)
        self._check_base_fields(info)

    def _check_options(self, info):
        deco = info.decorator
        if isinstance(deco, ast.Call):
            if deco.args:
                self.add(
                    deco, "DC037",
                    "@dataclass takes its options as keywords; a "
                    "positional argument is treated as the class "
                    "being decorated, so @dataclass(True) tries "
                    "to turn True into a dataclass and raises "
                    "instead of setting an option. Write "
                    "@dataclass(frozen=True) and friends with "
                    "keyword arguments")
            for kw in deco.keywords:
                if kw.arg is not None and \
                        kw.arg not in DATACLASS_OPTIONS:
                    self.add(
                        kw.value, "DC037",
                        "dataclass() got an unexpected keyword "
                        "argument '%s': this raises TypeError at "
                        "class creation, so the module fails to "
                        "import. The options are init, repr, eq, "
                        "order, unsafe_hash, frozen, match_args, "
                        "kw_only, slots and weakref_slot -- check "
                        "the spelling" % kw.arg)
        for field in info.fields:
            if not field.is_field_call:
                continue
            call = field.value
            if call.args:
                self.add(
                    call, "DC037",
                    "field() takes no positional arguments, so "
                    "this raises TypeError at class creation. "
                    "Pass default=..., default_factory=... and "
                    "the other options as keywords")
            for kw in call.keywords:
                if kw.arg is not None and \
                        kw.arg not in FIELD_OPTIONS:
                    self.add(
                        kw.value, "DC037",
                        "field() got an unexpected keyword "
                        "argument '%s': this raises TypeError at "
                        "class creation, so the module fails to "
                        "import, and the option you meant (a "
                        "default, most likely) never applies. "
                        "The options are default, "
                        "default_factory, init, repr, hash, "
                        "compare, metadata and kw_only -- check "
                        "the spelling" % kw.arg)
        # field() with no annotation at all, anywhere in the
        # class body: dataclasses raises for this shape.
        for stmt in info.node.body:
            if isinstance(stmt, ast.Assign) and \
                    _is_field_call(stmt.value):
                names = [t.id for t in stmt.targets
                         if isinstance(t, ast.Name)]
                self.add(
                    stmt, "DC024",
                    "'%s' is assigned field(...) with no type "
                    "annotation: dataclasses raises TypeError "
                    "('%s' is a field but has no type "
                    "annotation) at class creation, because "
                    "annotations are how it discovers fields. "
                    "Annotate it ('%s: list = field(...)'), or "
                    "drop the field() call if it was meant to "
                    "be a plain class attribute"
                    % (names[0] if names else "x",
                       names[0] if names else "x",
                       names[0] if names else "x"))

    def _check_class_options(self, info):
        if info.order and not info.eq:
            self.add(
                info.decorator or info.node, "DC011",
                "@dataclass(order=True, eq=False) raises "
                "ValueError ('eq must be true if order is "
                "true') at class creation: ordering methods "
                "are generated from the same field tuple as "
                "__eq__, so eq cannot be switched off under "
                "them. Drop eq=False, or drop order=True and "
                "write the comparisons by hand")
        if info.option_bool("unsafe_hash", False):
            self.add(
                info.decorator or info.node, "DC012",
                "unsafe_hash=True forces a __hash__ based on "
                "the field tuple even though instances are "
                "mutable: mutating a field after the instance "
                "is in a set or dict key changes its hash, so "
                "lookups silently miss and the set can hold "
                "duplicates. It also raises at hash time if "
                "any field value is unhashable. Prefer "
                "frozen=True for hashable value objects, or "
                "eq=False if identity hashing is what you "
                "actually want")
        # Unannotated mutable class attributes are shared state,
        # not fields.
        for stmt in info.node.body:
            if isinstance(stmt, ast.Assign) and \
                    _is_mutable_value(stmt.value):
                for target in stmt.targets:
                    if isinstance(target, ast.Name) and \
                            target.id not in ("__slots__",
                                              "__all__"):
                        self.add(
                            stmt, "DC025",
                            "'%s' is assigned a mutable value "
                            "with no annotation, so it is not a "
                            "dataclass field at all: it is one "
                            "class attribute shared by every "
                            "instance, it never appears in "
                            "__init__/repr/eq, and mutating it "
                            "through one instance changes it "
                            "for all of them. Annotate it as a "
                            "field with field(default_factory="
                            "...) for per-instance state, or as "
                            "ClassVar[...] if shared state is "
                            "deliberate" % target.id)

    def _check_fields(self, info):
        seen = {}
        class_kw_only = info.option_bool("kw_only", False)
        post = info.methods.get("__post_init__")
        post_assigned = set()
        if post is not None:
            plain, via_object = _self_assignments(post)
            post_assigned = {name for name, _ in plain} | via_object
        for field in info.fields:
            if field.kind == "classvar":
                self._check_classvar(info, field)
                continue
            if field.name in seen:
                self.add(
                    field.node, "DC026",
                    "field '%s' is declared twice in %s: the "
                    "second declaration silently replaces the "
                    "first (its type, default and position in "
                    "__init__), so the first line is dead code "
                    "that still looks authoritative in review. "
                    "Delete one of them"
                    % (field.name, info.name))
            seen[field.name] = field
            self._check_field_defaults(info, field)
            self._check_field_shape(info, field, class_kw_only,
                                    post_assigned)
        # kw-only fields declared before positional ones: the
        # generated __init__ reorders them after the positional
        # parameters, which surprises readers and callers.
        init_fields = [f for f in info.fields
                       if f.kind in ("field", "initvar") and f.init]
        for i, field in enumerate(init_fields):
            if field.kw_only(class_kw_only) and any(
                    not later.kw_only(class_kw_only)
                    for later in init_fields[i + 1:]):
                self.add(
                    field.node, "DC040",
                    "'%s' is keyword-only but declared before "
                    "positional fields: the generated __init__ "
                    "moves keyword-only parameters after all "
                    "positional ones, so the parameter order "
                    "callers see (and inspect.signature shows) "
                    "is not the declaration order here. That is "
                    "legal and sometimes intended -- it is also "
                    "how a positional argument ends up bound to "
                    "the wrong field after a refactor. Declare "
                    "keyword-only fields last, or make the "
                    "whole class kw_only=True" % field.name)

    def _check_classvar(self, info, field):
        if field.is_field_call:
            self.add(
                field.node, "DC018",
                "'%s' is a ClassVar assigned field(...): "
                "ClassVars are not dataclass fields, so the "
                "field() object itself becomes the class "
                "attribute and its default/default_factory "
                "never runs -- '%s' is a Field instance, not "
                "the value you wrote. Assign the plain value "
                "for shared class state, or drop ClassVar to "
                "make it a real per-instance field"
                % (field.name, field.name))
        elif field.value is not None and \
                _is_mutable_value(field.value):
            self.add(
                field.node, "DC017",
                "'%s' is a ClassVar holding a mutable value: "
                "there is exactly one of it, shared by the "
                "class and every instance, so appending "
                "through one instance (or the class) is "
                "visible everywhere and survives between "
                "tests. That is right for a deliberate "
                "registry/cache and a bug for per-instance "
                "state -- for the latter drop ClassVar and "
                "use field(default_factory=...)" % field.name)

    def _check_field_defaults(self, info, field):
        value = field.value
        if field.is_field_call:
            opts = field.options
            if "default" in opts and "default_factory" in opts:
                self.add(
                    value, "DC005",
                    "field '%s' specifies both default and "
                    "default_factory: field() raises ValueError "
                    "('cannot specify both default and "
                    "default_factory') at class creation. Keep "
                    "the factory for mutable/fresh values, the "
                    "plain default for immutable ones"
                    % field.name)
            default = opts.get("default")
            if default is not None:
                if _is_mutable_value(default):
                    self.add(
                        default, "DC003",
                        "field(default=...) with a mutable "
                        "value for '%s': dataclasses raises "
                        "ValueError ('mutable default ... is "
                        "not allowed: use default_factory') at "
                        "class creation, because that one "
                        "object would otherwise be shared by "
                        "every instance. Use "
                        "field(default_factory=list) / dict / "
                        "set so each instance gets a fresh one"
                        % field.name)
                elif _is_shared_call_default(default):
                    self.add(
                        default, "DC004",
                        "field(default=...) for '%s' is a call "
                        "that runs once, when the class is "
                        "defined: every instance that relies on "
                        "the default shares that one result (one "
                        "timestamp, one id, one object), and it "
                        "goes stale for the life of the "
                        "process. Use field(default_factory="
                        "...) with the callable itself so it "
                        "runs per instance" % field.name)
                elif isinstance(default, ast.Name):
                    self._check_shared_name(info, field, default)
            factory = opts.get("default_factory")
            if factory is not None:
                self._check_factory(info, field, factory)
            metadata = opts.get("metadata")
            if metadata is not None:
                self._check_metadata(field, metadata)
        elif value is not None and field.kind == "field":
            if _is_mutable_value(value):
                self.add(
                    value, "DC002",
                    "mutable default for field '%s': dataclasses "
                    "raises ValueError ('mutable default ... "
                    "is not allowed: use default_factory') at "
                    "class creation, because that one list/"
                    "dict/set would otherwise be shared by "
                    "every instance and mutations would leak "
                    "between them. Use field(default_factory="
                    "list) / dict / set so each instance gets "
                    "a fresh one" % field.name)
            elif _is_shared_call_default(value):
                self.add(
                    value, "DC004",
                    "the default for '%s' is a call that runs "
                    "once, when the class is defined: every "
                    "instance that relies on it shares that one "
                    "result (one timestamp, one id, one "
                    "object), and it goes stale for the life of "
                    "the process -- the classic 'all rows "
                    "created at import time' bug. Use "
                    "field(default_factory=...) with the "
                    "callable itself so it runs per instance"
                    % field.name)
            elif isinstance(value, ast.Name):
                self._check_shared_name(info, field, value)

    def _check_shared_name(self, info, field, name_node):
        base = _annotation_base(field.annotation)
        if base in MUTABLE_ANNOTATIONS or \
                name_node.id.isupper():
            if base in SCALAR_ANNOTATIONS:
                return
            self.add(
                name_node, "DC042",
                "field '%s' defaults to the existing object "
                "'%s': defaults are not copied, so every "
                "instance that relies on it shares that exact "
                "object and mutating it through one instance "
                "(or through '%s' itself) changes all the "
                "others. Use field(default_factory=lambda: "
                "copy.deepcopy(%s)) or a factory that builds "
                "a fresh value, unless the sharing is the "
                "point and documented"
                % (field.name, name_node.id, name_node.id,
                   name_node.id))

    def _check_factory(self, info, field, factory):
        if isinstance(factory, ast.Lambda):
            args = factory.args
            required = len(args.posonlyargs) + len(args.args) \
                - len(args.defaults)
            kw_required = [a for a, d in zip(args.kwonlyargs,
                                             args.kw_defaults)
                           if d is None]
            if required > 0 or kw_required:
                self.add(
                    factory, "DC008",
                    "the default_factory for '%s' is a lambda "
                    "that requires arguments, but dataclasses "
                    "calls the factory with no arguments when "
                    "an instance is created, so construction "
                    "raises TypeError. Give the parameters "
                    "defaults (lambda v=...: ...) or use a "
                    "zero-argument callable" % field.name)
                return
            body = factory.body
            if isinstance(body, (ast.Name, ast.Attribute)):
                shown = _dotted(body) or field.name
                self.add(
                    factory, "DC007",
                    "the default_factory for '%s' returns the "
                    "existing object '%s' every time: the "
                    "factory runs per instance but hands back "
                    "the same object, so instances still share "
                    "mutable state exactly as with a mutable "
                    "default -- default_factory only helps if "
                    "it builds something fresh, like "
                    "default_factory=list or lambda: []. Copy "
                    "it in the lambda if a template object is "
                    "intended" % (field.name, shown))
            return
        if isinstance(factory, (ast.List, ast.Dict, ast.Set,
                                ast.Constant)):
            self.add(
                factory, "DC006",
                "default_factory for '%s' is a value, not a "
                "callable: dataclasses calls it with no "
                "arguments for each new instance, so "
                "construction raises TypeError ('...' object "
                "is not callable). Pass the type/function "
                "itself -- default_factory=list, not "
                "default_factory=[] -- or a lambda returning "
                "a fresh value" % field.name)
        elif isinstance(factory, ast.Call):
            self.add(
                factory, "DC006",
                "default_factory for '%s' is the result of a "
                "call, not a callable: dataclasses will try "
                "to call that result for each new instance, "
                "which raises TypeError unless the result "
                "happens to be callable (and then every "
                "instance still starts from state captured "
                "at class definition time). Pass the callable "
                "itself -- default_factory=%s -- or a lambda"
                % (field.name,
                   _short_name(factory) or "SomeClass"))

    def _check_metadata(self, field, metadata):
        if isinstance(metadata, ast.Dict):
            for val in metadata.values:
                if val is not None and _is_mutable_value(val):
                    self.add(
                        val, "DC036",
                        "field '%s' has a mutable value inside "
                        "its metadata: metadata is wrapped in a "
                        "mappingproxy but the values are not "
                        "copied, so that list/dict is shared by "
                        "the class and anything that reads "
                        "fields()[...].metadata, and mutating "
                        "it rewrites the field's metadata for "
                        "everyone. Store immutable metadata "
                        "(strings, tuples, frozensets) instead"
                        % field.name)
                    return
        elif isinstance(metadata, (ast.Constant, ast.List,
                                   ast.Tuple, ast.Set)):
            self.add(
                metadata, "DC036",
                "field '%s' passes metadata that is not a "
                "mapping: dataclasses wraps whatever it gets "
                "in a mappingproxy without checking, so "
                "metadata['key'] lookups by libraries "
                "(serializers, ORMs, form builders) fail or "
                "behave strangely instead of raising here. "
                "Pass a dict, e.g. metadata={'unit': 'kg'}"
                % field.name)

    def _check_field_shape(self, info, field, class_kw_only,
                           post_assigned):
        name = field.name
        base = _annotation_base(field.annotation)
        # init=False with nothing to give it a value.
        if field.kind == "field" and not field.init and \
                not field.has_default and \
                name not in post_assigned:
            self.add(
                field.node, "DC010",
                "field '%s' has init=False, no default, and is "
                "never assigned in __post_init__: the attribute "
                "simply does not exist on a fresh instance, so "
                "reading it, repr(), eq and hashing raise "
                "AttributeError until some other code assigns "
                "it. Give it a default/default_factory, or "
                "assign it in __post_init__ (with "
                "object.__setattr__ if the class is frozen)"
                % name)
        # Frozen class, mutable field contents.
        if info.frozen and field.kind == "field" and \
                field.option_bool("hash", None) is not False:
            factory = field.options.get("default_factory")
            mutable = base in MUTABLE_ANNOTATIONS or (
                factory is not None and
                _short_name(factory) in MUTABLE_CONSTRUCTORS)
            if mutable:
                self.add(
                    field.node, "DC013",
                    "'%s' holds a mutable value inside a frozen "
                    "dataclass: frozen only blocks attribute "
                    "assignment, so the contents can still be "
                    "mutated in place, and the generated "
                    "__hash__ hashes the field tuple, so "
                    "hash(instance) raises TypeError on the "
                    "unhashable value. Use an immutable type "
                    "(tuple, frozenset, a frozen dataclass), "
                    "or field(..., hash=False, compare=False) "
                    "if the mutability is deliberate and the "
                    "field should stay out of hashing"
                    % name)
        # Order comparisons over unorderable field types.
        if info.order and field.kind == "field" and \
                field.option_bool("compare", True) and \
                base in ("dict", "set", "complex", "Dict",
                         "Set"):
            self.add(
                field.node, "DC043",
                "%s is order=True and field '%s' is a %s: "
                "ordering compares the tuple of fields, and "
                "%s values do not support '<', so sorted() / "
                "'<' raise TypeError as soon as the earlier "
                "fields tie. Exclude it with "
                "field(compare=False), or drop order=True "
                "and sort with an explicit key"
                % (info.name, name, base, base))
        # Bare container annotation.
        if isinstance(field.annotation, (ast.Name, ast.Attribute)) \
                and base in BARE_CONTAINERS:
            self.add(
                field.node, "DC030",
                "'%s' is annotated as bare '%s' with no "
                "element type: readers and type checkers "
                "cannot tell what belongs in it, and the "
                "dataclass machinery will happily store "
                "anything. Write %s[...] with the element "
                "type (or %s[Any] if it really is anything)"
                % (name, base, base, base))
        # None default on a non-Optional annotation, and literal
        # defaults that contradict the annotation.
        default_node = None
        if field.is_field_call:
            default_node = field.options.get("default")
        elif field.value is not None:
            default_node = field.value
        if default_node is not None and field.kind == "field":
            if _is_none(default_node):
                text = _annotation_text(field.annotation)
                if "None" not in text and "Optional" not in text \
                        and base != "Any":
                    self.add(
                        default_node, "DC031",
                        "field '%s' defaults to None but is "
                        "annotated '%s': dataclasses does not "
                        "check types at runtime, so instances "
                        "routinely carry None where the "
                        "annotation promises a value, and the "
                        "failure surfaces later as an "
                        "AttributeError/TypeError on NoneType. "
                        "Annotate it Optional[...] / '... | "
                        "None', or give it a real default"
                        % (name, text))
            elif isinstance(default_node, ast.Constant) and \
                    base in SCALAR_ANNOTATIONS:
                value = default_node.value
                mismatch = (
                    (base == "str" and not isinstance(value, str))
                    or (base == "bytes" and
                        not isinstance(value, bytes))
                    or (base == "bool" and
                        not isinstance(value, bool))
                    or (base == "int" and
                        (isinstance(value, bool) or
                         not isinstance(value, int)))
                    or (base == "float" and
                        (isinstance(value, bool) or
                         not isinstance(value, (int, float))))
                    or (base == "complex" and
                        not isinstance(value, (int, float,
                                               complex))))
                if mismatch:
                    self.add(
                        default_node, "DC032",
                        "field '%s' is annotated '%s' but its "
                        "default is %r: dataclasses never checks "
                        "the annotation at runtime, so every "
                        "default-constructed instance carries "
                        "the wrong type until something "
                        "downstream trips on it. Fix the "
                        "default or the annotation"
                        % (name, base, value))
        # compare / hash / repr option surprises.
        if field.kind == "field" and \
                field.option_bool("compare", True) is False:
            self.add(
                field.node, "DC033",
                "field '%s' has compare=False: it is excluded "
                "from __eq__ (and from ordering), so two "
                "instances that differ only in '%s' compare "
                "equal and deduplicate in sets/dicts as if "
                "they were the same value. That is right for "
                "caches and derived data, and a silent bug "
                "for identity-ish fields -- make sure the "
                "exclusion is deliberate" % (name, name))
        if field.kind == "field" and \
                field.option_bool("hash", None) is True:
            if field.option_bool("compare", True) is False:
                self.add(
                    field.node, "DC034",
                    "field '%s' has hash=True but "
                    "compare=False: instances that compare "
                    "equal (because '%s' is ignored by __eq__) "
                    "can hash differently, which breaks the "
                    "invariant sets and dicts rely on -- an "
                    "equal key already present will not be "
                    "found. Align them: hash follows compare "
                    "unless you have a specific reason"
                    % (name, name))
            elif info.eq and not info.frozen and \
                    not info.option_bool("unsafe_hash", False):
                self.add(
                    field.node, "DC034",
                    "field '%s' has hash=True, but %s is "
                    "eq=True and not frozen, so the class "
                    "itself is unhashable (__hash__ is set to "
                    "None) and the field option changes "
                    "nothing: hash(instance) still raises "
                    "TypeError. The hash option only selects "
                    "which fields feed a generated __hash__; "
                    "to get one, use frozen=True (or "
                    "unsafe_hash=True, with its own risks)"
                    % (name, info.name))
        lowered = name.lower()
        if field.kind == "field" and \
                any(hint in lowered for hint in SENSITIVE_HINTS) \
                and field.option_bool("repr", True) and \
                info.option_bool("repr", True):
            self.add(
                field.node, "DC035",
                "field '%s' looks sensitive and is included "
                "in the generated __repr__: every log line, "
                "traceback frame and debug print of an "
                "instance leaks its value. Use "
                "field(repr=False) for secrets (and compare="
                "False is often right too)" % name)
        # Name traps.
        if name in info.methods:
            self.add(
                field.node, "DC027",
                "field '%s' has the same name as a method "
                "defined in %s: the field default / instance "
                "attribute shadows the method, so "
                "instance.%s is the field value, not a "
                "callable, and the method is unreachable "
                "through instances. Rename one of them"
                % (name, info.name, name))
        if name in BUILTIN_FIELD_NAMES:
            self.add(
                field.node, "DC028",
                "field '%s' shadows the builtin of the same "
                "name inside %s: methods that later call %s"
                "(...) get the field value (via self.%s) or "
                "confuse readers about which one a bare %s "
                "means, and the generated __init__ parameter "
                "is named %s too. It works, but a distinct "
                "name (kind, identifier, items) ages better"
                % (name, info.name, name, name, name, name))
        if name.startswith("__") and not name.endswith("__"):
            self.add(
                field.node, "DC029",
                "field '%s' starts with a double underscore, "
                "so name mangling applies: the generated "
                "__init__ parameter and the stored attribute "
                "are actually '_%s%s', repr shows the mangled "
                "name, and keyword construction with '%s=' "
                "raises TypeError. Use a single leading "
                "underscore for a private field"
                % (name, info.name, name, name))

    def _inherited_init_fields(self, info, seen=None):
        """Init fields from dataclass bases defined in this
        file, base-first, with subclass redeclarations keeping
        the base position (as dataclasses does)."""
        if seen is None:
            seen = set()
        if info.name in seen:
            return []
        seen.add(info.name)
        ordered = []
        positions = {}
        for base_name in info.bases:
            base = self.classes.get(base_name)
            if base is None or not base.is_dataclass:
                continue
            for owner, field in \
                    self._inherited_init_fields(base, seen):
                if field.name not in positions:
                    positions[field.name] = len(ordered)
                    ordered.append((owner, field))
        for field in info.fields:
            if field.kind == "classvar" or not field.init:
                continue
            if field.name in positions:
                ordered[positions[field.name]] = (info, field)
            else:
                positions[field.name] = len(ordered)
                ordered.append((info, field))
        return ordered

    def _check_ordering(self, info):
        class_kw_only = info.option_bool("kw_only", False)
        ordered = self._inherited_init_fields(info)
        seen_default = None
        for owner, field in ordered:
            if field.kw_only(class_kw_only):
                # Keyword-only fields are exempt from the
                # ordering rule; they also do not make later
                # positional fields illegal.
                continue
            if field.has_default:
                if seen_default is None:
                    seen_default = field
            elif seen_default is not None and owner is info:
                self.add(
                    field.node, "DC009",
                    "field '%s' has no default but follows "
                    "'%s', which has one: the generated "
                    "__init__ would be a function with a "
                    "non-default argument after a default "
                    "argument, so dataclasses raises TypeError "
                    "at class creation%s. Give '%s' a default/"
                    "default_factory, move it above the "
                    "defaulted fields, or make it keyword-only "
                    "(field(kw_only=True)), which is exempt "
                    "from this rule"
                    % (field.name, seen_default.name,
                       " -- note the defaulted field may come "
                       "from a base class, so adding a required "
                       "field in a subclass is enough to break "
                       "it" if seen_default.name not in
                       [f.name for f in info.fields] else "",
                       field.name))

    def _check_post_init(self, info):
        post = info.methods.get("__post_init__")
        initvars = info.initvars()
        init_generated = info.option_bool("init", True)
        if post is not None and not init_generated:
            self.add(
                post, "DC022",
                "%s defines __post_init__ but is "
                "@dataclass(init=False): __post_init__ is only "
                "called from the generated __init__, which "
                "does not exist here, so this method is dead "
                "code and any validation/derivation in it "
                "never runs. Call it yourself from your "
                "__init__, or drop init=False"
                % info.name)
        if post is not None and init_generated:
            params = list(post.args.posonlyargs) + \
                list(post.args.args)
            # Drop self.
            params = params[1:] if params else []
            defaults = post.args.defaults
            required = len(params) - len(defaults)
            has_vararg = post.args.vararg is not None
            kw_required = [a.arg for a, d in
                           zip(post.args.kwonlyargs,
                               post.args.kw_defaults)
                           if d is None]
            if kw_required or required > len(initvars) or \
                    (not has_vararg and
                     len(params) < len(initvars)):
                self.add(
                    post, "DC021",
                    "__post_init__ in %s does not match its "
                    "InitVars: the generated __init__ calls "
                    "__post_init__ with exactly the %d InitVar "
                    "value(s) as positional arguments, so a "
                    "signature requiring %d positional "
                    "parameter(s)%s raises TypeError on every "
                    "construction. Give __post_init__ one "
                    "parameter per InitVar, in declaration "
                    "order (extra parameters need defaults, "
                    "and keyword-only parameters are never "
                    "passed)"
                    % (info.name, len(initvars), required,
                       " plus keyword-only %s" % ", ".join(
                           kw_required) if kw_required else ""))
            consumed = len(params) if not has_vararg else \
                len(initvars)
            for index, field in enumerate(initvars):
                if index >= consumed:
                    self.add(
                        field.node, "DC019",
                        "InitVar '%s' is never consumed: "
                        "__post_init__ takes fewer parameters "
                        "than there are InitVars, so the value "
                        "passed to __init__ for '%s' is "
                        "silently discarded and never stored. "
                        "Add a parameter for it to "
                        "__post_init__ (in declaration order), "
                        "or make it a regular field if it "
                        "should be kept" % (field.name,
                                            field.name))
        elif initvars and init_generated:
            for field in initvars:
                self.add(
                    field.node, "DC019",
                    "InitVar '%s' is never consumed: %s has no "
                    "__post_init__, so the value passed to "
                    "__init__ for '%s' is accepted and then "
                    "silently discarded -- it is not stored as "
                    "an attribute. Add __post_init__(self, %s) "
                    "to use it, or make it a regular field if "
                    "it should be kept"
                    % (field.name, info.name, field.name,
                       field.name))
        # InitVars read back as attributes.
        if initvars:
            assigned = set()
            if post is not None:
                plain, via_object = _self_assignments(post)
                assigned = {n for n, _ in plain} | via_object
            initvar_names = {f.name for f in initvars}
            reported = set()
            for method in info.methods.values():
                for node in ast.walk(method):
                    if isinstance(node, ast.Attribute) and \
                            isinstance(node.value, ast.Name) and \
                            node.value.id == "self" and \
                            node.attr in initvar_names and \
                            isinstance(node.ctx, ast.Load) and \
                            node.attr not in assigned and \
                            node.attr not in reported:
                        reported.add(node.attr)
                        self.add(
                            node, "DC020",
                            "self.%s is read here, but '%s' is "
                            "an InitVar: InitVars are passed to "
                            "__post_init__ and never stored, so "
                            "this raises AttributeError at "
                            "runtime. Store what you need in "
                            "__post_init__ (self.%s = ... on a "
                            "real field, object.__setattr__ if "
                            "frozen), or make '%s' a regular "
                            "field"
                            % (node.attr, node.attr, node.attr,
                               node.attr))
        # Frozen assignment traps.
        if info.frozen:
            for method_name, method in info.methods.items():
                plain, _via = _self_assignments(method)
                for attr, node in plain:
                    if method_name == "__post_init__":
                        self.add(
                            node, "DC015",
                            "__post_init__ assigns self.%s on "
                            "frozen dataclass %s: frozen "
                            "__setattr__ raises "
                            "FrozenInstanceError, so every "
                            "construction fails. The sanctioned "
                            "escape hatch is object.__setattr__"
                            "(self, '%s', value) inside "
                            "__post_init__ -- or drop frozen=True "
                            "if instances are meant to change"
                            % (attr, info.name, attr))
                    else:
                        self.add(
                            node, "DC016",
                            "%s assigns self.%s, but %s is "
                            "frozen: the assignment raises "
                            "FrozenInstanceError at runtime, so "
                            "this method can never succeed as "
                            "written. Return a new instance "
                            "(dataclasses.replace(self, %s=...)), "
                            "use object.__setattr__ only where "
                            "bypassing frozen is truly intended, "
                            "or drop frozen=True"
                            % (method_name, attr, info.name,
                               attr))

    def _check_manual_dunders(self, info):
        mapping = {
            "__init__": ("init", True),
            "__repr__": ("repr", True),
            "__eq__": ("eq", True),
            "__lt__": ("order", False),
            "__le__": ("order", False),
            "__gt__": ("order", False),
            "__ge__": ("order", False),
        }
        for name, method in info.methods.items():
            if name in mapping:
                option, default = mapping[name]
                if info.option_bool(option, default):
                    self.add(
                        method, "DC023",
                        "%s defines %s by hand while "
                        "@dataclass(%s=True) is in effect: "
                        "dataclasses silently ignores the "
                        "option when the class already defines "
                        "the method, so the generated version "
                        "never exists and field changes will "
                        "not update this method%s. Set %s=False "
                        "to say the manual method is deliberate, "
                        "or delete it and let dataclasses "
                        "generate it"
                        % (info.name, name, option,
                           " -- and __post_init__ will not be "
                           "called either, since only the "
                           "generated __init__ calls it"
                           if name == "__init__" else "",
                           option))
            elif name == "__hash__" and info.eq and \
                    not info.option_bool("unsafe_hash", False):
                self.add(
                    method, "DC023",
                    "%s defines __hash__ by hand while eq=True: "
                    "dataclasses sets __hash__ based on eq/"
                    "frozen/unsafe_hash and will overwrite or "
                    "null it depending on those options, so "
                    "the manual hash may silently not be the "
                    "one used. Use frozen=True for a generated "
                    "value hash, eq=False to keep identity "
                    "semantics (and your __hash__), or "
                    "unsafe_hash=True knowingly" % info.name)

    def _check_manual_slots(self, info):
        if info.manual_slots is None:
            return
        if info.slots:
            self.add(
                info.manual_slots, "DC039",
                "%s combines @dataclass(slots=True) with a "
                "manual __slots__: slots=True builds __slots__ "
                "from the fields, and a manual entry naming a "
                "field raises ValueError ('... in __slots__ "
                "conflicts with class variable'). Delete the "
                "manual __slots__ and let slots=True generate "
                "it" % info.name)
            return
        node = info.manual_slots
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            names = {elt.value for elt in node.elts
                     if isinstance(elt, ast.Constant) and
                     isinstance(elt.value, str)}
            missing = [f.name for f in info.real_fields()
                       if f.name not in names]
            if missing:
                self.add(
                    node, "DC039",
                    "%s defines __slots__ by hand but %s not in "
                    "it: without slots=True the generated "
                    "__init__ still assigns those fields, and "
                    "a slotted class with nowhere to put them "
                    "raises AttributeError ('... attribute is "
                    "read-only') on construction. Use "
                    "@dataclass(slots=True) instead of a "
                    "manual __slots__, or list every field"
                    % (info.name,
                       ", ".join("'%s' is" % m for m in missing)
                       if len(missing) == 1 else
                       ", ".join("'%s'" % m for m in missing) +
                       " are"))

    def _check_base_fields(self, info):
        for base_name in info.bases:
            base = self.classes.get(base_name)
            if base is None or base.is_dataclass:
                continue
            annotated = [f.name for f in base.fields
                         if f.kind == "field"]
            if annotated:
                self.add(
                    info.node, "DC041",
                    "%s is a dataclass but its base %s is not: "
                    "the annotated attributes on %s (%s) are "
                    "not fields of %s, so they are missing "
                    "from the generated __init__, repr and eq "
                    "-- they are just class attributes (or "
                    "absent, if they had no value). Decorate "
                    "%s with @dataclass too if those should be "
                    "fields"
                    % (info.name, base_name, base_name,
                       ", ".join(annotated), info.name,
                       base_name))

    def _check_slots_subclass(self, info):
        for base_name in info.bases:
            base = self.classes.get(base_name)
            if base is None or not base.is_dataclass or \
                    not base.slots:
                continue
            if info.is_dataclass and info.slots:
                continue
            if info.manual_slots is not None:
                continue
            self.add(
                info.node, "DC038",
                "%s inherits from slots dataclass %s but does "
                "not use slots itself: the subclass gets a "
                "__dict__ again, so instances accept arbitrary "
                "new attributes, use more memory, and a typo'd "
                "attribute assignment silently succeeds "
                "instead of raising -- exactly what slots was "
                "meant to prevent. Add slots=True to the "
                "subclass decorator (or __slots__ = () for a "
                "plain subclass)" % (info.name, base_name))

    # ----------------------------------------------------------
    # Whole-file checks: hashing, pattern matching
    # ----------------------------------------------------------
    def _check_hashed_unhashable(self, tree):
        unhashable = {}
        for info in self.class_list:
            if info.is_dataclass and info.eq and \
                    not info.frozen and \
                    not info.option_bool("unsafe_hash", False) \
                    and "__hash__" not in info.methods:
                unhashable[info.name] = info
        if not unhashable:
            return
        # Variables known to hold such an instance: assigned a
        # constructor call, or annotated with the class name.
        var_class = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and \
                    isinstance(node.value, ast.Call):
                short = _short_name(node.value)
                if short in unhashable:
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            var_class[target.id] = short
            elif isinstance(node, ast.AnnAssign) and \
                    isinstance(node.target, ast.Name):
                base = _annotation_base(node.annotation)
                if base in unhashable:
                    var_class[node.target.id] = base

        def class_of(node):
            if isinstance(node, ast.Call):
                short = _short_name(node)
                if short in unhashable:
                    return short
            if isinstance(node, ast.Name):
                return var_class.get(node.id)
            return None

        reported = set()
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Call) and \
                    _short_name(node) == "hash" and node.args:
                targets = [node.args[0]]
            elif isinstance(node, ast.Set):
                targets = list(node.elts)
            elif isinstance(node, ast.Dict):
                targets = [k for k in node.keys if k is not None]
            for target in targets:
                cls = class_of(target)
                if cls and (cls, getattr(node, "lineno", 0)) \
                        not in reported:
                    reported.add((cls, getattr(node, "lineno", 0)))
                    self.add(
                        node, "DC014",
                        "a %s instance is hashed here (hash(), "
                        "a set element or a dict key), but %s is "
                        "eq=True and not frozen, so dataclasses "
                        "sets __hash__ to None and this raises "
                        "TypeError: unhashable type. Make it "
                        "frozen=True for value hashing, eq=False "
                        "for identity hashing, or key on a field "
                        "instead of the instance" % (cls, cls))

    def _check_match_args(self, tree):
        match_class = getattr(ast, "MatchClass", None)
        if match_class is None:
            return
        for node in ast.walk(tree):
            if not isinstance(node, match_class) or \
                    not node.patterns:
                continue
            short = _short_name(node.cls)
            info = self.classes.get(short) if short else None
            if info is None or not info.is_dataclass:
                continue
            class_kw_only = info.option_bool("kw_only", False)
            excluded = [f.name for f in info.real_fields()
                        if not f.init or
                        f.kw_only(class_kw_only)]
            if excluded:
                self.add(
                    node, "DC044",
                    "this pattern matches %s positionally, but "
                    "%s is excluded from __match_args__ "
                    "(keyword-only and init=False fields are), "
                    "so the positional patterns bind the "
                    "remaining fields in order, not necessarily "
                    "the ones the pattern suggests. Match those "
                    "fields by keyword (case %s(%s=...)), or "
                    "check __match_args__ before trusting the "
                    "positions"
                    % (short, ", ".join(excluded), short,
                       excluded[0]))


def scan_text(text, filename="<stdin>"):
    """Scan Python source *text* and return a list of Finding.

    A file that does not parse yields one ``DC001`` finding
    rather than an exception or a silent skip.
    """
    return _Scanner(text, filename).run()


def scan_file(path):
    """Read and scan one file. Raises OSError if unreadable."""
    with open(path, "rb") as fh:
        raw = fh.read()
    return scan_text(raw.decode("utf-8", errors="replace"),
                     filename=path)


def _collect_paths(paths):
    """Expand directories to their *.py files, recursively."""
    files = []
    errors = []
    for path in paths:
        if path == "-":
            files.append(path)
        elif os.path.isdir(path):
            found = []
            for root, dirs, names in os.walk(path):
                dirs[:] = sorted(d for d in dirs
                                 if d not in SKIP_DIRS)
                for name in sorted(names):
                    if name.endswith(".py"):
                        found.append(os.path.join(root, name))
            if not found:
                errors.append("dataclass-traps: no *.py files "
                              "under %s" % path)
            files.extend(found)
        elif os.path.isfile(path):
            files.append(path)
        else:
            errors.append(
                "dataclass-traps: %s: no such file or directory"
                % path)
    return files, errors


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="dataclass-traps",
        description="Scan Python for dataclass mistakes that "
                    "bite silently: mutable and shared "
                    "defaults, default_factory passed a value "
                    "instead of a callable, non-default fields "
                    "after defaulted ones, order without eq, "
                    "frozen classes with mutable fields or "
                    "assigning __post_init__, unconsumed "
                    "InitVars, ClassVar misuse, slots and "
                    "kw_only surprises, and more. Exit code: "
                    "0 clean (info findings don't count), 1 "
                    "warning or error findings, 2 usage "
                    "problems or unreadable files.")
    parser.add_argument("paths", nargs="*", metavar="PATH",
                        help="Python files to scan; a directory "
                             "is scanned recursively for *.py, "
                             "and - reads standard input")
    parser.add_argument("--json", action="store_true",
                        help="machine-readable JSON output")
    parser.add_argument("--format", choices=("text", "json"),
                        default=None, help="output format")
    parser.add_argument("--version", action="version",
                        version="dataclass-traps " + __version__)
    args = parser.parse_args(argv)
    if not args.paths:
        parser.error("give at least one Python file, directory, "
                     "or - for stdin")
    as_json = args.json or args.format == "json"

    files, errors = _collect_paths(args.paths)
    for message in errors:
        print(message, file=sys.stderr)
    unreadable = bool(errors)

    all_findings = []
    scanned = 0
    for path in files:
        try:
            if path == "-":
                found = scan_text(sys.stdin.read(),
                                  filename="<stdin>")
            else:
                found = scan_file(path)
        except OSError as exc:
            print("dataclass-traps: %s: %s"
                  % (path, exc.strerror or exc), file=sys.stderr)
            unreadable = True
            continue
        scanned += 1
        all_findings.extend(found)

    counts = {"error": 0, "warning": 0, "info": 0}
    for finding in all_findings:
        counts[finding.severity] += 1

    if as_json:
        print(json.dumps({
            "files": scanned,
            "findings": [f.as_dict() for f in all_findings],
            "summary": counts,
        }, indent=2, ensure_ascii=True))
    else:
        for finding in all_findings:
            print(finding)
        print("dataclass-traps: %d file(s), %d error(s), %d "
              "warning(s), %d info"
              % (scanned, counts["error"], counts["warning"],
                 counts["info"]))

    if unreadable:
        return 2
    if counts["error"] or counts["warning"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
