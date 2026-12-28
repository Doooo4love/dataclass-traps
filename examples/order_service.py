"""Order service -- deliberately trap-laden, do not copy.

Every dataclass here looks reasonable in a quick test and bites
later: a mutable default the machinery rejects, a
default_factory handed a list instead of the list type, a frozen
class whose list field makes it unhashable, an InitVar nobody
consumes, a secret printed by the generated repr. Run
dataclass-traps on this file to see each one explained. Several
of these classes cannot even be defined, which is the point:
the scanner reads them without importing them.
"""

from dataclasses import InitVar, dataclass, field
from datetime import datetime
from typing import ClassVar
from uuid import uuid4

DEFAULT_TAGS = ["new"]
SHARED_CACHE = {}


# Mutable defaults: dataclasses rejects these at class creation.
@dataclass
class Cart:
    items: list[str] = []
    quantities: dict[str, int] = field(default={})
    seen: set[str] = set()


# A call default runs once, at class definition time: every
# order gets the import-time timestamp and the same id shape.
@dataclass
class Order:
    created_at: datetime = datetime.now()
    reference: object = uuid4()


# default_factory handed values and shared objects instead of
# fresh-building callables, plus both default kinds at once.
@dataclass
class Shipment:
    labels: list[str] = field(default_factory=[])
    tags: list[str] = field(default_factory=lambda: DEFAULT_TAGS)
    route: list[str] = field(default_factory=lambda city: [city])
    priority: int = field(default=1, default_factory=int)
    history: list[str] = field(default_factory=list())


# A required field after a defaulted one, inherited or not.
@dataclass
class Customer:
    name: str = "anonymous"
    email: str = ""


@dataclass
class VipCustomer(Customer):
    account_manager: str


# init=False with no value anywhere: the attribute does not
# exist until somebody assigns it.
@dataclass
class Invoice:
    total: float = 0.0
    tax: float = field(init=False)


# order without eq, and unsafe_hash on a mutable class.
@dataclass(order=True, eq=False)
class Price:
    amount: float


@dataclass(unsafe_hash=True)
class Session:
    cart: list[str] = field(default_factory=list)


# Frozen, but the list inside is neither frozen nor hashable,
# and __post_init__ assigns straight through the frozen wall.
@dataclass(frozen=True)
class FrozenCart:
    items: list[float] = field(default_factory=list)
    total: float = 0.0

    def __post_init__(self):
        self.total = sum(self.items)

    def clear(self):
        self.items = []


# Hashing an eq=True, non-frozen instance.
@dataclass
class Coupon:
    code: str = ""


coupon = Coupon("SAVE10")
KNOWN_COUPONS = {coupon}


# ClassVar traps: shared mutable state, and field() where no
# field exists.
@dataclass
class Registry:
    entries: ClassVar[list] = []
    capacity: ClassVar[int] = field(default=100)
    name: str = ""


# An InitVar nobody consumes, read back as if it were stored,
# and a __post_init__ whose signature cannot be called.
@dataclass
class ImportJob:
    source: InitVar[str]
    rows: int = 0

    def describe(self):
        return self.source


@dataclass
class ExportJob:
    rows: int = 0

    def __post_init__(self, destination):
        self.rows = len(destination)


# __post_init__ that can never run, and a manual __init__ that
# silently replaces the generated one.
@dataclass(init=False)
class LegacyRecord:
    value: int = 0

    def __post_init__(self):
        self.value = abs(self.value)


@dataclass
class ManualRecord:
    value: int = 0

    def __init__(self, value):
        self.value = value * 2


# field() with no annotation, an unannotated shared list, a
# duplicate field, and a field shadowing a method.
@dataclass
class Report:
    cache = []
    title: str = "untitled"
    title: str = "report"
    render: int = 0
    summary = field(default="")

    def render_report(self):
        return self.title


@dataclass
class Renderer:
    output: str = ""

    def output(self):
        return self.output


# Builtin and name-mangled field names, bare containers, a None
# default on a str, and a literal that contradicts its type.
@dataclass
class Payload:
    type: str = "event"
    __token_value: str = ""
    values: list = field(default_factory=list)
    label: str = None
    retries: int = "three"


# compare/hash/repr surprises and a secret in the repr.
@dataclass
class Account:
    user_id: int = field(default=0, compare=False)
    api_key: str = field(default="", hash=True)
    password: str = ""


@dataclass(frozen=True)
class Token:
    value: str = field(default="", compare=False, hash=True)


# Metadata that is shared or not a mapping, and option typos
# that raise at class creation.
@dataclass
class Measurement:
    weight: float = field(default=0.0,
                          metadata={"aliases": ["w"]})
    height: float = field(default=0.0, metadata="cm")
    depth: float = field(deafult=0.0)


@dataclass(frozn=True)
class Typo:
    value: int = 0


# Slots: a subclass that quietly regains __dict__, and a manual
# __slots__ fighting slots=True.
@dataclass(slots=True)
class Point:
    x: float = 0.0
    y: float = 0.0


@dataclass
class NamedPoint(Point):
    name: str = ""


@dataclass(slots=True)
class ManualSlots:
    __slots__ = ("value",)
    value: int = 0


# Keyword-only declared before positional: __init__ reorders.
@dataclass
class Search:
    query: str = field(kw_only=True)
    limit: int = 10


# A non-dataclass base whose annotated attributes are not
# fields of the subclass.
class Auditable:
    created_by: str = "system"
    revision: int = 1


@dataclass
class Document(Auditable):
    title: str = ""


# Defaults that share an existing object.
@dataclass
class Tagged:
    tags: list[str] = DEFAULT_TAGS
    cache: dict[str, str] = field(default=SHARED_CACHE)


# Ordering over a dict field.
@dataclass(order=True)
class Ranked:
    score: int = 0
    details: dict[str, str] = field(default_factory=dict)


# Positional pattern matching over a class whose kw_only field
# is excluded from __match_args__.
@dataclass
class Event:
    kind: str = ""
    payload: str = field(default="", kw_only=True)


def describe(event):
    match event:
        case Event(kind, payload):
            return kind, payload
    return None
