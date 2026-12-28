# dataclass-traps

Dataclasses look like plain annotated classes, which is exactly
why they hurt. Somebody wrote `items: list = []`, expecting a
fresh list per instance, and the class would not even define:
dataclasses rejects mutable defaults at class creation. The
version it cannot reject, `box: Box = Box()`, defines fine and
quietly shares one `Box` across every instance. Somebody else
wrote `field(default_factory=[])`, passing a list where a
callable belongs, and construction raised `TypeError` the
first time a user hit that code path. A frozen dataclass with
a `list` field looked immutable and hashable until `hash()`
raised, or somebody appended to the list. Its `__post_init__`
assigned `self.total = ...` and raised `FrozenInstanceError`
on every construction. An `InitVar` that no `__post_init__`
consumed was accepted by `__init__` and thrown away, and
`self.that_initvar` in a method raised `AttributeError`
because InitVars are never stored. A `password` field printed
itself into every log line through the generated `__repr__`.
None of this shows up in the happy-path test. It shows up in
production, in a set lookup that silently misses, or in a
traceback three modules from the class definition.

The quieter versions are everywhere once you look.
`created_at: datetime = datetime.now()` runs once, when the
class is defined, so every row is stamped with the import
time. `field(default_factory=lambda: SHARED)` runs per
instance and hands back the same object every time, which is
a mutable default wearing a factory costume. Adding a
required field to a subclass whose base has defaults raises
`TypeError` about argument ordering, in a class that never
mentioned ordering. `field(init=False)` with no default means
the attribute does not exist until somebody assigns it, so
`repr` itself can raise. A hand-written `__init__` under
`@dataclass` silently replaces the generated one, and
`__post_init__` stops being called. A subclass of a
`slots=True` dataclass that forgets `slots=True` quietly
regains `__dict__`, and typo'd attribute assignments start
succeeding again. `field(compare=False)` makes two instances
that differ in that field compare equal. `case Event(kind,
payload)` binds positional patterns to `__match_args__`, from
which keyword-only fields are excluded, so the names in the
pattern are not necessarily the fields you think.

dataclass-traps parses Python source with the standard library
`ast` module and flags the shapes that produce those bugs,
explaining in plain English what the dataclass machinery
actually does with the code and what to use instead:
`field(default_factory=list)`, `object.__setattr__` inside a
frozen `__post_init__`, `ClassVar` only for state that is
meant to be shared, a `__post_init__` whose parameters match
the InitVars, `field(repr=False)` for secrets. Point it at
files, a directory, or stdin. Standard-library Python 3.9+,
no dependencies, and it never imports or executes the code it
scans, which matters here: several of these traps raise at
class creation time, so importing the file to inspect it would
be the bug, not the check.

It is a focused trap-finder, not a type checker, a linter, or
a substitute for reading the `dataclasses` documentation. It
does not follow imports into other files, so it cannot know
whether a base class in another module is a dataclass, whether
a custom default object is really mutable, or whether a
`default_factory` imported from elsewhere returns a fresh
object. It knows names and literal shapes: a decorator called
`dataclass`, a call called `field`, a `list` annotation, a
base class defined in the same file. The alternative,
resolving the whole environment, would mean importing the
code being scanned. A `field(default_factory=list)`, a frozen
class with tuple fields, an InitVar consumed by
`__post_init__`, a manual `__init__` under `init=False`, and a
`ClassVar` holding an int are all left alone, because all of
those are fine.

It's not on PyPI. Install it from GitHub:

```bash
pip install git+https://github.com/Doooo4love/dataclass-traps
dataclass-traps order_service.py
```

Or clone it and run from the checkout:

```bash
git clone https://github.com/Doooo4love/dataclass-traps
cd dataclass-traps
python3 -m dataclass_traps order_service.py
```

## What it looks like

There's a deliberately trap-laden order service in
`examples/`. Checking it (output trimmed) gives:

```console
$ dataclass-traps examples/order_service.py
...
examples/order_service.py:42:47: error DC006 default-factory-not-callable: default_factory for 'labels' is a value, not a callable: dataclasses calls it with no arguments for each new instance, so construction raises TypeError ('...' object is not callable). Pass the type/function itself -- default_factory=list, not default_factory=[] -- or a lambda returning a fresh value
...
examples/order_service.py:88:9: error DC015 frozen-post-init-assignment: __post_init__ assigns self.total on frozen dataclass FrozenCart: frozen __setattr__ raises FrozenInstanceError, so every construction fails. The sanctioned escape hatch is object.__setattr__(self, 'total', value) inside __post_init__ -- or drop frozen=True if instances are meant to change
...
examples/order_service.py:117:5: warning DC019 initvar-not-consumed: InitVar 'source' is never consumed: ImportJob has no __post_init__, so the value passed to __init__ for 'source' is accepted and then silently discarded -- it is not stored as an attribute. Add __post_init__(self, source) to use it, or make it a regular field if it should be kept
...
dataclass-traps: 1 file(s), 16 error(s), 32 warning(s), 6 info
```

## Usage

```bash
dataclass-traps order_service.py            # one file
dataclass-traps a.py b.py                   # several
dataclass-traps src/                        # a directory: *.py, recursively
dataclass-traps - < order_service.py        # stdin
dataclass-traps --json order_service.py     # machine-readable findings
dataclass-traps --format json order_service.py  # same thing
```

Findings print as `file:line:col: severity CODE rule-id:
explanation`, followed by a one-line summary. Rule codes
(`DC001` and friends) are stable, so a CI baseline can key on
them even if a message is reworded later. Exit codes: 0 if
everything is clean (info findings don't count), 1 if any
warning or error trap was found, 2 for usage problems and
unreadable files. That makes it easy to drop into CI or a
pre-commit hook. A file that does not parse is reported as a
`DC001` finding rather than silently skipped. Directory scans
skip `.git`, `__pycache__`, `venv`/`.venv` and friends.

There is also a small library API if you want findings in
your own tooling:

```python
from dataclass_traps import scan_text, scan_file, RULES

for finding in scan_file("order_service.py"):
    print(finding.code, finding.severity, finding.message)
```

## What it checks

| Code | Rule | Severity | What it catches |
| --- | --- | --- | --- |
| `DC001` | `syntax-error` | error | The file does not parse, so nothing in it was scanned; reported instead of skipped |
| `DC002` | `mutable-default` | error | `items: list = []` (also `{}`/`set()`/`bytearray()`): dataclasses raises `ValueError` at class creation, because that one object would be shared by every instance. Use `field(default_factory=list)` |
| `DC003` | `field-default-mutable` | error | `field(default=[])`: same `ValueError` as DC002 through the `field()` spelling. Use `default_factory` |
| `DC004` | `shared-call-default` | warning | `created_at: datetime = datetime.now()`, `uuid4()`, `Box()`: the call runs once at class definition, so every default instance shares that timestamp/id/object. Use `field(default_factory=...)` with the callable itself. `Decimal`/`Path` and other immutable constructors are exempt |
| `DC005` | `default-and-default-factory` | error | `field(default=1, default_factory=int)` raises `ValueError` at class creation. Keep one |
| `DC006` | `default-factory-not-callable` | error | `field(default_factory=[])` or `default_factory=SomeClass()`: a value where a callable belongs, so construction raises `TypeError`. Pass `default_factory=list`, not `[]` |
| `DC007` | `default-factory-shared-object` | warning | `field(default_factory=lambda: SHARED)`: the factory runs per instance but hands back the same object, so state is still shared. `lambda: []` and `lambda: list(SHARED)` are fine |
| `DC008` | `default-factory-takes-arguments` | error | `field(default_factory=lambda v: [v])`: factories are called with no arguments, so construction raises `TypeError`. Give parameters defaults |
| `DC009` | `non-default-after-default` | error | A field with no default after a defaulted one (including a default inherited from a base dataclass): the generated `__init__` cannot exist and dataclasses raises `TypeError`. `field(kw_only=True)` is exempt |
| `DC010` | `init-false-no-value` | warning | `field(init=False)` with no default and no assignment in `__post_init__`: the attribute does not exist on a fresh instance, so reads, `repr` and `eq` raise `AttributeError` |
| `DC011` | `order-without-eq` | error | `@dataclass(order=True, eq=False)` raises `ValueError` at class creation |
| `DC012` | `unsafe-hash` | warning | `unsafe_hash=True` on a mutable class: mutating a field after the instance enters a set/dict changes its hash and lookups silently miss. Prefer `frozen=True` |
| `DC013` | `frozen-mutable-field` | warning | A `list`/`dict`/`set` field inside a frozen dataclass: contents are still mutable and the generated `__hash__` raises `TypeError` on the unhashable value. `hash=False` marks it deliberate and is exempt |
| `DC014` | `unhashable-dataclass-hashed` | warning | `hash(obj)`, `{obj}` or `{obj: ...}` where the class is `eq=True` and not frozen, so `__hash__` is `None` and it raises `TypeError: unhashable type` |
| `DC015` | `frozen-post-init-assignment` | error | `self.x = ...` inside `__post_init__` of a frozen class raises `FrozenInstanceError` on every construction. Use `object.__setattr__(self, 'x', ...)` |
| `DC016` | `frozen-method-assignment` | warning | `self.x = ...` in any other method of a frozen class: the method can never succeed as written. Return `dataclasses.replace(...)` instead |
| `DC017` | `classvar-mutable-shared` | warning | `cache: ClassVar[list] = []`: one mutable object shared by the class and every instance. Right for a deliberate registry, a bug for per-instance state |
| `DC018` | `classvar-field-call` | warning | `limit: ClassVar[int] = field(default=10)`: ClassVars are not fields, so the `Field` object itself becomes the class attribute and the default never runs |
| `DC019` | `initvar-not-consumed` | warning | An `InitVar` no `__post_init__` consumes (none defined, or too few parameters): the value passed to `__init__` is silently discarded |
| `DC020` | `initvar-accessed-as-attribute` | warning | `self.source` read where `source` is an `InitVar`: InitVars are never stored, so this raises `AttributeError`. Storing it in `__post_init__` is exempt |
| `DC021` | `post-init-signature-mismatch` | error | `__post_init__` parameters do not match the InitVars (extra required, keyword-only required, or too few): the generated `__init__` calls it with exactly the InitVar values, so construction raises `TypeError` |
| `DC022` | `post-init-never-called` | warning | `__post_init__` defined under `@dataclass(init=False)`: only the generated `__init__` calls it, so it is dead code |
| `DC023` | `manual-dunder-overrides-generated` | warning | A hand-written `__init__`/`__repr__`/`__eq__`/`__lt__`/... while the matching dataclass option is on: dataclasses silently ignores the option, the generated method never exists, and a manual `__init__` also means `__post_init__` is never called. Setting the option `False` marks it deliberate |
| `DC024` | `field-without-annotation` | error | `x = field(default=1)` with no annotation raises `TypeError` at class creation, because annotations are how fields are discovered |
| `DC025` | `unannotated-mutable-class-attribute` | warning | `cache = []` with no annotation in a dataclass: not a field, just one class attribute shared by every instance and absent from `__init__`/`repr`/`eq` |
| `DC026` | `duplicate-field` | warning | The same field declared twice: the second declaration silently replaces the first, leaving dead code that looks authoritative |
| `DC027` | `field-shadows-method` | warning | A field with the same name as a method: the field value shadows the method on instances, so `instance.render` is data, not a callable |
| `DC028` | `field-shadows-builtin` | info | A field named `type`/`id`/`list`/... shadows the builtin inside the class and the generated `__init__` signature |
| `DC029` | `private-name-mangled-field` | warning | A field named `__value`: name mangling makes the `__init__` parameter and attribute `_ClassName__value`, so `__value=` keyword construction raises `TypeError` |
| `DC030` | `bare-container-annotation` | info | Bare `list`/`dict`/`set` annotation with no element type. Write `list[int]` (or `list[Any]`) |
| `DC031` | `none-default-non-optional` | warning | `name: str = None`: dataclasses does not check types at runtime, so instances carry `None` where the annotation promises a value. Annotate `Optional[str]` / `str | None` |
| `DC032` | `literal-type-mismatch` | warning | `retries: int = 'three'`: a literal default that contradicts its annotation, stored unchecked on every default instance |
| `DC033` | `compare-false-field` | info | `field(compare=False)`: the field is excluded from `__eq__` and ordering, so instances differing only there compare equal and deduplicate as one. Right for caches, a bug for identity fields |
| `DC034` | `hash-compare-inconsistent` | warning | `field(hash=True, compare=False)` (equal instances can hash differently, breaking sets/dicts), or `hash=True` on an `eq=True` non-frozen class that is unhashable anyway, where the option does nothing |
| `DC035` | `sensitive-field-in-repr` | warning | A `password`/`api_key`/`token`-looking field included in the generated `__repr__`: every log line and traceback leaks it. Use `field(repr=False)` |
| `DC036` | `metadata-misuse` | warning | Mutable values inside `metadata={...}` (shared, not copied, despite the mappingproxy), or metadata that is not a mapping at all |
| `DC037` | `unknown-option` | error | A misspelled or positional option: `field(deafult=1)`, `@dataclass(frozn=True)`, `field(1)`, `@dataclass(True)` all raise `TypeError` at class creation |
| `DC038` | `slots-subclass-without-slots` | warning | A subclass of a `slots=True` dataclass that does not use slots itself: it regains `__dict__`, so typo'd attribute assignments silently succeed again |
| `DC039` | `manual-slots-conflict` | error | A manual `__slots__` combined with `slots=True` (conflict `ValueError`), or one that omits fields the generated `__init__` assigns (`AttributeError` on construction) |
| `DC040` | `kw-only-init-order` | info | A keyword-only field declared before positional fields: the generated `__init__` reorders parameters, so the signature callers see is not the declaration order |
| `DC041` | `base-not-dataclass-fields-ignored` | warning | A dataclass inheriting from a non-dataclass base defined in the same file: the base's annotated attributes are not fields and are missing from `__init__`/`repr`/`eq` |
| `DC042` | `shared-default-object` | warning | `tags: list = DEFAULT_TAGS` or `field(default=CONFIG)`: defaults are not copied, so every instance shares that exact object. Copy it in a factory |
| `DC043` | `order-unorderable-field` | warning | `order=True` with a `dict`/`set`/`complex` field in the comparison tuple: `'<'` raises `TypeError` as soon as earlier fields tie. `compare=False` is exempt |
| `DC044` | `match-args-excluded-field` | info | Positional pattern matching (`case Event(kind, payload)`) on a class with keyword-only or `init=False` fields, which are excluded from `__match_args__`, so positions bind different fields than the pattern suggests |

## What it is not

It is not a type checker, an `attrs`/`pydantic` auditor, or a
style guide. It will not tell you whether a class should be a
dataclass at all, whether `frozen=True` fits your domain,
whether a field should be `Optional`, or whether your
`__post_init__` validation is complete. It finds the places
where a default is shared, a factory is not a factory, a
frozen class is not frozen, an InitVar goes nowhere, an
option silently does nothing, or the generated methods do not
mean what the class body suggests, and explains what each one
costs.

## Limitations

Honest ones, so you know where the edges are:

- Detection is name- and shape-based only. It never imports
  or executes scanned code, has no types and no dataflow, and
  follows no imports into other files. A decorator called
  `dataclass` and a call called `field` are assumed to be the
  ones from `dataclasses`, so a same-named decorator from
  another library (`attrs`-style shims, a local helper) will
  be scanned as if it were. A base class defined in another
  file is unknown: `DC009` (inherited ordering), `DC038`
  (slots subclass) and `DC041` (non-dataclass base) only see
  bases defined in the same file, so the cross-file versions
  of those traps are invisible here.
- Defaults are judged by shape. `DC004` flags `now()` /
  `uuid4()`-style calls and capitalized class instantiation
  as shared defaults, with a curated list of immutable
  constructors (`Decimal`, `Path`, ...) exempt; a capitalized
  factory returning a fresh immutable, or a lowercase factory
  returning a shared mutable, will be judged wrong in one
  direction or the other. `DC042` treats a default that is a
  bare name (`DEFAULT_TAGS`, or any name for a container
  field) as a shared object; if that name is actually an
  immutable constant tuple, the warning is a false alarm
  worth a look, not a guarantee. `DC007` only sees a lambda
  whose body is a plain name/attribute; a factory function
  defined elsewhere that returns a global is invisible.
- Several checks are deliberately narrow to keep false
  positives down. `DC014` only hashes it can see: `hash(x)`,
  set literals and dict keys where `x` was assigned a
  constructor call or annotated with the class in the same
  file; instances hashed inside other functions, or stored in
  a set built elsewhere, are not tracked. `DC013` is
  suppressed by `hash=False`, on the theory that somebody who
  wrote that thought about hashing, even though the contents
  are still mutable. `DC020` treats any `self.x = ...` in
  `__post_init__` as storing the InitVar, without checking
  that the assignment runs before the read. `DC032` only
  compares literal defaults against scalar annotations.
- Info rules (`DC028`, `DC030`, `DC033`, `DC040`, `DC044`)
  are heuristics about surprise, not bugs: a field named
  `type` in an API payload class, a deliberate
  `compare=False` cache field, and a keyword-only field
  declared early for readability are all legitimate, and the
  rules cannot know. They do not affect the exit code.
- Only `*.py` files are picked up when scanning a directory.
  Notebooks and templates have to be extracted first, or piped
  in through stdin. Options passed through variables
  (`@dataclass(**OPTS)`, `field(**kw)`) and dynamically built
  classes (`make_dataclass`) are not analyzed; the literal
  shapes are the ones that bite in review.

## Contributing

Issues and pull requests are welcome. A new rule needs a
positive and a negative test, a stable `DC` code (take the
next free number; codes are never reused), and a message that
explains the actual behavior -- what class creation,
construction, hashing, comparison or pattern matching does
with this code -- plus the fix. Rules that would fire on
ordinary `default_factory` fields, frozen value objects or
deliberate `ClassVar` state will be asked to narrow
themselves by name or shape first; keeping false positives
low is the whole point.

## Development

```bash
python3 -m unittest discover -s tests -v
# or, if you have pytest:
python3 -m pytest tests/
```

MIT licensed.
