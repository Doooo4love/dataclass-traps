import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dataclass_traps import RULES, main, scan_file, scan_text  # noqa: E402


def codes(source, filename="<stdin>"):
    return [f.code for f in scan_text(source, filename=filename)]


def run_cli(argv, stdin_text=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        if stdin_text is None:
            rc = main(argv)
        else:
            with mock.patch.object(sys, "stdin",
                                   io.StringIO(stdin_text)):
                rc = main(argv)
    return rc, out.getvalue(), err.getvalue()



class SyntaxErrorRule(unittest.TestCase):
    def test_unparseable(self):
        src = 'def broken(:\n'
        self.assertIn('DC001', codes(src))

    def test_parseable_clean(self):
        src = 'x = 1\n'
        self.assertNotIn('DC001', codes(src))

    def test_dataclass_parseable(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC001', codes(src))


class MutableDefault(unittest.TestCase):
    def test_list_literal(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = []\n'
        self.assertIn('DC002', codes(src))

    def test_dict_literal(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: dict[str,int] = {}\n'
        self.assertIn('DC002', codes(src))

    def test_set_call(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: set[int] = set()\n'
        self.assertIn('DC002', codes(src))

    def test_bytearray_call(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: bytearray = bytearray()\n'
        self.assertIn('DC002', codes(src))

    def test_default_factory_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=list)\n'
        self.assertNotIn('DC002', codes(src))

    def test_tuple_default_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: tuple[int,...] = ()\n'
        self.assertNotIn('DC002', codes(src))

    def test_int_default_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC002', codes(src))


class FieldDefaultMutable(unittest.TestCase):
    def test_field_default_list(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default=[])\n'
        self.assertIn('DC003', codes(src))

    def test_field_default_dict_call(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: dict[str,int] = field(default=dict())\n'
        self.assertIn('DC003', codes(src))

    def test_field_factory_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=list)\n'
        self.assertNotIn('DC003', codes(src))

    def test_field_default_int_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=1)\n'
        self.assertNotIn('DC003', codes(src))


class SharedCallDefault(unittest.TestCase):
    def test_datetime_now(self):
        src = 'from dataclasses import dataclass\nfrom datetime import datetime\n@dataclass\nclass C:\n    x: datetime = datetime.now()\n'
        self.assertIn('DC004', codes(src))

    def test_uuid4(self):
        src = 'from dataclasses import dataclass, field\nfrom uuid import UUID, uuid4\n@dataclass\nclass C:\n    x: UUID = field(default=uuid4())\n'
        self.assertIn('DC004', codes(src))

    def test_custom_class_instance(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nclass Box:\n    pass\n@dataclass\nclass C:\n    x: Box = Box()\n'
        self.assertIn('DC004', codes(src))

    def test_factory_callable_ok(self):
        src = 'from dataclasses import dataclass, field\nfrom datetime import datetime\n@dataclass\nclass C:\n    x: datetime = field(default_factory=datetime.now)\n'
        self.assertNotIn('DC004', codes(src))

    def test_decimal_ok(self):
        src = "from dataclasses import dataclass\nfrom decimal import Decimal\n@dataclass\nclass C:\n    x: Decimal = Decimal('1.5')\n"
        self.assertNotIn('DC004', codes(src))

    def test_path_ok(self):
        src = "from dataclasses import dataclass\nfrom pathlib import Path\n@dataclass\nclass C:\n    x: Path = Path('data')\n"
        self.assertNotIn('DC004', codes(src))


class DefaultAndFactory(unittest.TestCase):
    def test_both(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=1, default_factory=int)\n'
        self.assertIn('DC005', codes(src))

    def test_only_factory_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default_factory=int)\n'
        self.assertNotIn('DC005', codes(src))

    def test_only_default_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=1)\n'
        self.assertNotIn('DC005', codes(src))


class FactoryNotCallable(unittest.TestCase):
    def test_factory_list_literal(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=[])\n'
        self.assertIn('DC006', codes(src))

    def test_factory_instance(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nclass Box:\n    pass\n@dataclass\nclass C:\n    x: Box = field(default_factory=Box())\n'
        self.assertIn('DC006', codes(src))

    def test_factory_constant(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default_factory=0)\n'
        self.assertIn('DC006', codes(src))

    def test_factory_type_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=list)\n'
        self.assertNotIn('DC006', codes(src))

    def test_factory_lambda_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=lambda: [])\n'
        self.assertNotIn('DC006', codes(src))


class FactorySharedObject(unittest.TestCase):
    def test_lambda_returns_global(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nSHARED = []\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=lambda: SHARED)\n'
        self.assertIn('DC007', codes(src))

    def test_lambda_returns_attribute(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=lambda: config.cache)\n'
        self.assertIn('DC007', codes(src))

    def test_lambda_fresh_list_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=lambda: [])\n'
        self.assertNotIn('DC007', codes(src))

    def test_lambda_copy_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nSHARED = []\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=lambda: list(SHARED))\n'
        self.assertNotIn('DC007', codes(src))

    def test_factory_list_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=list)\n'
        self.assertNotIn('DC007', codes(src))


class FactoryTakesArguments(unittest.TestCase):
    def test_lambda_required_arg(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=lambda v: [v])\n'
        self.assertIn('DC008', codes(src))

    def test_lambda_kwonly_required(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default_factory=lambda *, v: v)\n'
        self.assertIn('DC008', codes(src))

    def test_lambda_default_arg_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=lambda v=1: [v])\n'
        self.assertNotIn('DC008', codes(src))

    def test_lambda_vararg_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=lambda *a: list(a))\n'
        self.assertNotIn('DC008', codes(src))


class NonDefaultAfterDefault(unittest.TestCase):
    def test_plain(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = 1\n    b: int\n'
        self.assertIn('DC009', codes(src))

    def test_inherited_default(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass B:\n    a: int = 1\n@dataclass\nclass C(B):\n    b: int\n'
        self.assertIn('DC009', codes(src))

    def test_kw_only_false_after_default(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = 1\n    b: int = field(kw_only=False)\n'
        self.assertIn('DC009', codes(src))

    def test_kw_only_true_exempt(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = 1\n    b: int = field(kw_only=True)\n'
        self.assertNotIn('DC009', codes(src))

    def test_required_first_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    b: int\n    a: int = 1\n'
        self.assertNotIn('DC009', codes(src))

    def test_subclass_defaulted_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass B:\n    a: int = 1\n@dataclass\nclass C(B):\n    b: int = 2\n'
        self.assertNotIn('DC009', codes(src))


class InitFalseNoValue(unittest.TestCase):
    def test_no_default_no_post(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(init=False)\n'
        self.assertIn('DC010', codes(src))

    def test_with_default_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(init=False, default=1)\n'
        self.assertNotIn('DC010', codes(src))

    def test_with_factory_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(init=False, default_factory=list)\n'
        self.assertNotIn('DC010', codes(src))

    def test_assigned_in_post_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = 1\n    x: int = field(init=False)\n    def __post_init__(self):\n        self.x = self.a * 2\n'
        self.assertNotIn('DC010', codes(src))

    def test_object_setattr_frozen_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    a: int = 1\n    x: int = field(init=False)\n    def __post_init__(self):\n        object.__setattr__(self, 'x', self.a * 2)\n"
        self.assertNotIn('DC010', codes(src))


class OrderWithoutEq(unittest.TestCase):
    def test_order_eq_false(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True, eq=False)\nclass C:\n    x: int = 1\n'
        self.assertIn('DC011', codes(src))

    def test_order_eq_true_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True, eq=True)\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC011', codes(src))

    def test_order_alone_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True)\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC011', codes(src))

    def test_eq_false_alone_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(eq=False)\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC011', codes(src))


class UnsafeHash(unittest.TestCase):
    def test_unsafe_hash(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(unsafe_hash=True)\nclass C:\n    x: int = 1\n'
        self.assertIn('DC012', codes(src))

    def test_frozen_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC012', codes(src))

    def test_plain_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC012', codes(src))


class FrozenMutableField(unittest.TestCase):
    def test_frozen_list_factory(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: list[int] = field(default_factory=list)\n'
        self.assertIn('DC013', codes(src))

    def test_frozen_dict_annotation(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: dict[str,int]\n'
        self.assertIn('DC013', codes(src))

    def test_frozen_tuple_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: tuple[int,...] = ()\n'
        self.assertNotIn('DC013', codes(src))

    def test_frozen_list_hash_false_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: list[int] = field(default_factory=list, hash=False)\n'
        self.assertNotIn('DC013', codes(src))

    def test_nonfrozen_list_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=list)\n'
        self.assertNotIn('DC013', codes(src))


class UnhashableHashed(unittest.TestCase):
    def test_hash_variable(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\nc = C()\nprint(hash(c))\n'
        self.assertIn('DC014', codes(src))

    def test_set_element(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\nc = C()\ns = {c}\n'
        self.assertIn('DC014', codes(src))

    def test_dict_key(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\nd = {C(): 'a'}\n"
        self.assertIn('DC014', codes(src))

    def test_frozen_hashed_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = 1\nc = C()\nprint(hash(c))\n'
        self.assertNotIn('DC014', codes(src))

    def test_eq_false_hashed_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(eq=False)\nclass C:\n    x: int = 1\nc = C()\nprint(hash(c))\n'
        self.assertNotIn('DC014', codes(src))

    def test_no_hash_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\nc = C()\nprint(c)\n'
        self.assertNotIn('DC014', codes(src))


class FrozenPostInitAssignment(unittest.TestCase):
    def test_assign(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = 1\n    def __post_init__(self):\n        self.x = 2\n'
        self.assertIn('DC015', codes(src))

    def test_aug_assign(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = 1\n    def __post_init__(self):\n        self.x += 1\n'
        self.assertIn('DC015', codes(src))

    def test_object_setattr_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = 1\n    def __post_init__(self):\n        object.__setattr__(self, 'x', 2)\n"
        self.assertNotIn('DC015', codes(src))

    def test_nonfrozen_post_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __post_init__(self):\n        self.x = 2\n'
        self.assertNotIn('DC015', codes(src))


class FrozenMethodAssignment(unittest.TestCase):
    def test_method_assign(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = 1\n    def reset(self):\n        self.x = 0\n'
        self.assertIn('DC016', codes(src))

    def test_method_returns_new_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = 1\n    def reset(self):\n        return C(0)\n'
        self.assertNotIn('DC016', codes(src))

    def test_nonfrozen_method_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def reset(self):\n        self.x = 0\n'
        self.assertNotIn('DC016', codes(src))


class ClassVarMutable(unittest.TestCase):
    def test_classvar_list(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    cache: ClassVar[list[int]] = []\n    x: int = 1\n'
        self.assertIn('DC017', codes(src))

    def test_classvar_dict(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    cache: ClassVar[dict[str,int]] = {}\n'
        self.assertIn('DC017', codes(src))

    def test_classvar_int_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    limit: ClassVar[int] = 10\n'
        self.assertNotIn('DC017', codes(src))

    def test_classvar_tuple_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    names: ClassVar[tuple[str,...]] = ('a',)\n"
        self.assertNotIn('DC017', codes(src))

    def test_regular_factory_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=list)\n'
        self.assertNotIn('DC017', codes(src))


class ClassVarFieldCall(unittest.TestCase):
    def test_classvar_field(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    limit: ClassVar[int] = field(default=10)\n'
        self.assertIn('DC018', codes(src))

    def test_classvar_plain_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    limit: ClassVar[int] = 10\n'
        self.assertNotIn('DC018', codes(src))

    def test_regular_field_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=10)\n'
        self.assertNotIn('DC018', codes(src))


class InitVarNotConsumed(unittest.TestCase):
    def test_no_post_init(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    source: InitVar[str]\n    x: int = 1\n'
        self.assertIn('DC019', codes(src))

    def test_post_too_few(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: InitVar[str]\n    b: InitVar[str]\n    x: int = 1\n    def __post_init__(self, a):\n        self.x = len(a)\n'
        self.assertIn('DC019', codes(src))

    def test_consumed_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    source: InitVar[str]\n    x: int = 1\n    def __post_init__(self, source):\n        self.x = len(source)\n'
        self.assertNotIn('DC019', codes(src))

    def test_vararg_post_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    source: InitVar[str]\n    x: int = 1\n    def __post_init__(self, *args):\n        self.x = len(args[0])\n'
        self.assertNotIn('DC019', codes(src))


class InitVarAccessed(unittest.TestCase):
    def test_read_in_method(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    source: InitVar[str]\n    x: int = 1\n    def __post_init__(self, source):\n        self.x = len(source)\n    def describe(self):\n        return self.source\n'
        self.assertIn('DC020', codes(src))

    def test_read_in_post(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    source: InitVar[str]\n    x: int = 1\n    def __post_init__(self, source):\n        self.x = len(self.source)\n'
        self.assertIn('DC020', codes(src))

    def test_stored_then_read_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    source: InitVar[str]\n    label: str = ''\n    def __post_init__(self, source):\n        self.source = source\n    def describe(self):\n        return self.source\n"
        self.assertNotIn('DC020', codes(src))

    def test_regular_field_read_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    source: str = ''\n    def describe(self):\n        return self.source\n"
        self.assertNotIn('DC020', codes(src))


class PostInitSignature(unittest.TestCase):
    def test_extra_required(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __post_init__(self, extra):\n        pass\n'
        self.assertIn('DC021', codes(src))

    def test_kwonly_required(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __post_init__(self, *, extra):\n        pass\n'
        self.assertIn('DC021', codes(src))

    def test_fewer_than_initvars(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: InitVar[str]\n    b: InitVar[str]\n    def __post_init__(self, a):\n        pass\n'
        self.assertIn('DC021', codes(src))

    def test_matching_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: InitVar[str]\n    x: int = 1\n    def __post_init__(self, a):\n        self.x = len(a)\n'
        self.assertNotIn('DC021', codes(src))

    def test_extra_with_default_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __post_init__(self, extra=None):\n        pass\n'
        self.assertNotIn('DC021', codes(src))

    def test_plain_post_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __post_init__(self):\n        pass\n'
        self.assertNotIn('DC021', codes(src))


class PostInitNeverCalled(unittest.TestCase):
    def test_init_false_post(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(init=False)\nclass C:\n    x: int = 1\n    def __post_init__(self):\n        self.x = 2\n'
        self.assertIn('DC022', codes(src))

    def test_init_false_no_post_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(init=False)\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC022', codes(src))

    def test_normal_post_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __post_init__(self):\n        pass\n'
        self.assertNotIn('DC022', codes(src))


class ManualDunder(unittest.TestCase):
    def test_manual_init(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __init__(self, x):\n        self.x = x\n'
        self.assertIn('DC023', codes(src))

    def test_manual_eq(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __eq__(self, other):\n        return True\n'
        self.assertIn('DC023', codes(src))

    def test_manual_lt_order(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True)\nclass C:\n    x: int = 1\n    def __lt__(self, other):\n        return self.x < other.x\n'
        self.assertIn('DC023', codes(src))

    def test_manual_hash_eq(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    def __hash__(self):\n        return self.x\n'
        self.assertIn('DC023', codes(src))

    def test_manual_init_init_false_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(init=False)\nclass C:\n    x: int = 1\n    def __init__(self, x):\n        self.x = x\n'
        self.assertNotIn('DC023', codes(src))

    def test_manual_eq_eq_false_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(eq=False)\nclass C:\n    x: int = 1\n    def __eq__(self, other):\n        return self is other\n'
        self.assertNotIn('DC023', codes(src))

    def test_generated_only_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC023', codes(src))


class FieldWithoutAnnotation(unittest.TestCase):
    def test_field_no_annotation(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x = field(default=1)\n'
        self.assertIn('DC024', codes(src))

    def test_annotated_field_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=1)\n'
        self.assertNotIn('DC024', codes(src))

    def test_plain_class_attr_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x = 1\n    y: int = 2\n'
        self.assertNotIn('DC024', codes(src))


class UnannotatedMutableClassAttr(unittest.TestCase):
    def test_cache_list(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    cache = []\n    x: int = 1\n'
        self.assertIn('DC025', codes(src))

    def test_handlers_dict(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    handlers = {}\n    x: int = 1\n'
        self.assertIn('DC025', codes(src))

    def test_annotated_factory_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    cache: list[int] = field(default_factory=list)\n'
        self.assertNotIn('DC025', codes(src))

    def test_immutable_class_attr_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    names = ('a', 'b')\n    x: int = 1\n"
        self.assertNotIn('DC025', codes(src))


class DuplicateField(unittest.TestCase):
    def test_duplicate(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    x: int = 2\n'
        self.assertIn('DC026', codes(src))

    def test_distinct_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n    y: int = 2\n'
        self.assertNotIn('DC026', codes(src))

    def test_subclass_redeclare_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass B:\n    x: int = 1\n@dataclass\nclass C(B):\n    x: int = 2\n'
        self.assertNotIn('DC026', codes(src))


class FieldShadowsMethod(unittest.TestCase):
    def test_field_method_same(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    render: int = 0\n    def render(self):\n        return 'x'\n"
        self.assertIn('DC027', codes(src))

    def test_distinct_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    title: str = ''\n    def render(self):\n        return self.title\n"
        self.assertNotIn('DC027', codes(src))


class FieldShadowsBuiltin(unittest.TestCase):
    def test_type_field(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    type: str = 'event'\n"
        self.assertIn('DC028', codes(src))

    def test_id_field(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    id: int = 0\n'
        self.assertIn('DC028', codes(src))

    def test_kind_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    kind: str = 'event'\n"
        self.assertNotIn('DC028', codes(src))


class PrivateMangledField(unittest.TestCase):
    def test_dunder_field(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    __value: int = 1\n'
        self.assertIn('DC029', codes(src))

    def test_single_underscore_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    _value: int = 1\n'
        self.assertNotIn('DC029', codes(src))

    def test_plain_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    value: int = 1\n'
        self.assertNotIn('DC029', codes(src))


class BareContainer(unittest.TestCase):
    def test_bare_list(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list = field(default_factory=list)\n'
        self.assertIn('DC030', codes(src))

    def test_bare_dict(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: dict = field(default_factory=dict)\n'
        self.assertIn('DC030', codes(src))

    def test_bare_typing_list(self):
        src = 'from dataclasses import dataclass, field\nfrom typing import List\n@dataclass\nclass C:\n    x: List = field(default_factory=list)\n'
        self.assertIn('DC030', codes(src))

    def test_parameterized_list_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: list[int] = field(default_factory=list)\n'
        self.assertNotIn('DC030', codes(src))

    def test_parameterized_dict_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: dict[str, int] = field(default_factory=dict)\n'
        self.assertNotIn('DC030', codes(src))


class NoneDefaultNonOptional(unittest.TestCase):
    def test_str_none(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: str = None\n'
        self.assertIn('DC031', codes(src))

    def test_field_default_none(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=None)\n'
        self.assertIn('DC031', codes(src))

    def test_optional_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: Optional[str] = None\n'
        self.assertNotIn('DC031', codes(src))

    def test_union_none_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: str | None = None\n'
        self.assertNotIn('DC031', codes(src))

    def test_any_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: Any = None\n'
        self.assertNotIn('DC031', codes(src))

    def test_str_default_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: str = ''\n"
        self.assertNotIn('DC031', codes(src))


class LiteralTypeMismatch(unittest.TestCase):
    def test_int_str(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 'three'\n"
        self.assertIn('DC032', codes(src))

    def test_str_int(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: str = 1\n'
        self.assertIn('DC032', codes(src))

    def test_bool_int(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: bool = 1\n'
        self.assertIn('DC032', codes(src))

    def test_int_bool(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = True\n'
        self.assertIn('DC032', codes(src))

    def test_int_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC032', codes(src))

    def test_float_int_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: float = 1\n'
        self.assertNotIn('DC032', codes(src))

    def test_str_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: str = 'a'\n"
        self.assertNotIn('DC032', codes(src))


class CompareFalse(unittest.TestCase):
    def test_compare_false(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=0, compare=False)\n'
        self.assertIn('DC033', codes(src))

    def test_compare_default_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = 0\n'
        self.assertNotIn('DC033', codes(src))

    def test_compare_true_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=0, compare=True)\n'
        self.assertNotIn('DC033', codes(src))


class HashCompareInconsistent(unittest.TestCase):
    def test_hash_true_compare_false(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = field(default=0, hash=True, compare=False)\n'
        self.assertIn('DC034', codes(src))

    def test_hash_true_unhashable_class(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(default=0, hash=True)\n'
        self.assertIn('DC034', codes(src))

    def test_hash_true_frozen_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: int = field(default=0, hash=True)\n'
        self.assertNotIn('DC034', codes(src))

    def test_hash_false_frozen_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True)\nclass C:\n    x: list[int] = field(default_factory=list, hash=False)\n'
        self.assertNotIn('DC034', codes(src))


class SensitiveFieldInRepr(unittest.TestCase):
    def test_password(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    password: str = ''\n"
        self.assertIn('DC035', codes(src))

    def test_api_key(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    api_key: str = ''\n"
        self.assertIn('DC035', codes(src))

    def test_password_repr_false_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    password: str = field(default='', repr=False)\n"
        self.assertNotIn('DC035', codes(src))

    def test_username_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    username: str = ''\n"
        self.assertNotIn('DC035', codes(src))

    def test_class_repr_false_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(repr=False)\nclass C:\n    password: str = ''\n"
        self.assertNotIn('DC035', codes(src))


class MetadataMisuse(unittest.TestCase):
    def test_metadata_mutable_value(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: float = field(default=0.0, metadata={'aliases': ['w']})\n"
        self.assertIn('DC036', codes(src))

    def test_metadata_string(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: float = field(default=0.0, metadata='cm')\n"
        self.assertIn('DC036', codes(src))

    def test_metadata_dict_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: float = field(default=0.0, metadata={'unit': 'kg'})\n"
        self.assertNotIn('DC036', codes(src))

    def test_metadata_tuple_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: float = field(default=0.0, metadata={'aliases': ('w',)})\n"
        self.assertNotIn('DC036', codes(src))


class UnknownOption(unittest.TestCase):
    def test_field_typo(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(deafult=1)\n'
        self.assertIn('DC037', codes(src))

    def test_dataclass_typo(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozn=True)\nclass C:\n    x: int = 1\n'
        self.assertIn('DC037', codes(src))

    def test_field_positional(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    x: int = field(1)\n'
        self.assertIn('DC037', codes(src))

    def test_dataclass_positional(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(True)\nclass C:\n    x: int = 1\n'
        self.assertIn('DC037', codes(src))

    def test_valid_options_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(frozen=True, slots=True)\nclass C:\n    x: int = field(default=1, repr=True)\n'
        self.assertNotIn('DC037', codes(src))


class SlotsSubclass(unittest.TestCase):
    def test_dataclass_subclass_no_slots(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(slots=True)\nclass B:\n    x: int = 1\n@dataclass\nclass C(B):\n    y: int = 2\n'
        self.assertIn('DC038', codes(src))

    def test_plain_subclass_no_slots(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(slots=True)\nclass B:\n    x: int = 1\nclass C(B):\n    pass\n'
        self.assertIn('DC038', codes(src))

    def test_subclass_slots_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(slots=True)\nclass B:\n    x: int = 1\n@dataclass(slots=True)\nclass C(B):\n    y: int = 2\n'
        self.assertNotIn('DC038', codes(src))

    def test_plain_subclass_empty_slots_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(slots=True)\nclass B:\n    x: int = 1\nclass C(B):\n    __slots__ = ()\n'
        self.assertNotIn('DC038', codes(src))


class ManualSlots(unittest.TestCase):
    def test_slots_true_manual(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(slots=True)\nclass C:\n    __slots__ = ('x',)\n    x: int = 1\n"
        self.assertIn('DC039', codes(src))

    def test_manual_missing_field(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    __slots__ = ('y',)\n    x: int = 1\n"
        self.assertIn('DC039', codes(src))

    def test_manual_complete_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    __slots__ = ('x',)\n    x: int = 1\n"
        self.assertNotIn('DC039', codes(src))

    def test_slots_true_no_manual_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(slots=True)\nclass C:\n    x: int = 1\n'
        self.assertNotIn('DC039', codes(src))


class KwOnlyInitOrder(unittest.TestCase):
    def test_kw_only_before_positional(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = field(kw_only=True)\n    b: int = 2\n'
        self.assertIn('DC040', codes(src))

    def test_kw_only_last_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    b: int = 2\n    a: int = field(kw_only=True)\n'
        self.assertNotIn('DC040', codes(src))

    def test_class_kw_only_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(kw_only=True)\nclass C:\n    a: int = 1\n    b: int = 2\n'
        self.assertNotIn('DC040', codes(src))


class BaseNotDataclass(unittest.TestCase):
    def test_plain_base_annotated(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nclass B:\n    created_by: str = 'system'\n@dataclass\nclass C(B):\n    x: int = 1\n"
        self.assertIn('DC041', codes(src))

    def test_dataclass_base_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass B:\n    created_by: str = 'system'\n@dataclass\nclass C(B):\n    x: int = 1\n"
        self.assertNotIn('DC041', codes(src))

    def test_plain_base_no_annotations_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nclass B:\n    pass\n@dataclass\nclass C(B):\n    x: int = 1\n'
        self.assertNotIn('DC041', codes(src))

    def test_unknown_base_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C(External):\n    x: int = 1\n'
        self.assertNotIn('DC041', codes(src))


class SharedDefaultObject(unittest.TestCase):
    def test_default_global_list(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nDEFAULT_TAGS = ['new']\n@dataclass\nclass C:\n    tags: list[str] = DEFAULT_TAGS\n"
        self.assertIn('DC042', codes(src))

    def test_field_default_global(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nCONFIG = {}\n@dataclass\nclass C:\n    cache: dict[str,str] = field(default=CONFIG)\n'
        self.assertIn('DC042', codes(src))

    def test_default_named_list(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nshared = []\n@dataclass\nclass C:\n    tags: list[str] = shared\n'
        self.assertIn('DC042', codes(src))

    def test_scalar_constant_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nDEFAULT_COUNT = 3\n@dataclass\nclass C:\n    count: int = DEFAULT_COUNT\n'
        self.assertNotIn('DC042', codes(src))

    def test_factory_copy_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\nDEFAULT_TAGS = ['new']\n@dataclass\nclass C:\n    tags: list[str] = field(default_factory=lambda: list(DEFAULT_TAGS))\n"
        self.assertNotIn('DC042', codes(src))


class OrderUnorderable(unittest.TestCase):
    def test_order_dict(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True)\nclass C:\n    x: int = 0\n    details: dict[str,str] = field(default_factory=dict)\n'
        self.assertIn('DC043', codes(src))

    def test_order_set(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True)\nclass C:\n    tags: set[str] = field(default_factory=set)\n'
        self.assertIn('DC043', codes(src))

    def test_order_complex(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True)\nclass C:\n    x: complex = 0j\n'
        self.assertIn('DC043', codes(src))

    def test_order_scalars_ok(self):
        src = "from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True)\nclass C:\n    x: int = 0\n    name: str = ''\n"
        self.assertNotIn('DC043', codes(src))

    def test_order_dict_compare_false_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass(order=True)\nclass C:\n    x: int = 0\n    details: dict[str,str] = field(default_factory=dict, compare=False)\n'
        self.assertNotIn('DC043', codes(src))

    def test_non_order_dict_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    details: dict[str,str] = field(default_factory=dict)\n'
        self.assertNotIn('DC043', codes(src))


class MatchArgsExcluded(unittest.TestCase):
    def test_match_kw_only(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = 0\n    b: int = field(default=0, kw_only=True)\ndef f(c):\n    match c:\n        case C(a, b):\n            return a, b\n'
        self.assertIn('DC044', codes(src))

    def test_match_init_false(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = 0\n    b: int = field(init=False, default=0)\ndef f(c):\n    match c:\n        case C(a, b):\n            return a, b\n'
        self.assertIn('DC044', codes(src))

    def test_match_plain_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = 0\n    b: int = 0\ndef f(c):\n    match c:\n        case C(a, b):\n            return a, b\n'
        self.assertNotIn('DC044', codes(src))

    def test_match_keyword_ok(self):
        src = 'from dataclasses import dataclass, field, InitVar\nfrom typing import ClassVar, Optional, Any\n@dataclass\nclass C:\n    a: int = 0\n    b: int = field(default=0, kw_only=True)\ndef f(c):\n    match c:\n        case C(a=a, b=b):\n            return a, b\n'
        self.assertNotIn('DC044', codes(src))



class FindingAndRules(unittest.TestCase):
    def test_syntax_error_is_error_with_position(self):
        findings = scan_text("def broken(:\n")
        self.assertEqual("error", findings[0].severity)
        self.assertEqual(1, findings[0].line)
        self.assertGreaterEqual(findings[0].col, 1)
        self.assertEqual("syntax-error", findings[0].rule)

    def test_finding_str_and_dict(self):
        src = ("from dataclasses import dataclass\n"
               "@dataclass\nclass C:\n    x: list = []\n")
        finding = [f for f in scan_text(src)
                   if f.code == "DC002"][0]
        self.assertIn("DC002", str(finding))
        self.assertIn("mutable-default", str(finding))
        as_dict = finding.as_dict()
        self.assertEqual("DC002", as_dict["code"])
        self.assertEqual("error", as_dict["severity"])

    def test_rule_count_and_codes(self):
        self.assertGreaterEqual(len(RULES), 30)
        self.assertEqual(len(RULES), len(set(RULES.values())))

    def test_clean_dataclass_no_findings(self):
        src = ("from dataclasses import dataclass, field\n"
               "@dataclass(frozen=True, slots=True)\n"
               "class Point:\n"
               "    x: float = 0.0\n"
               "    y: float = 0.0\n"
               "    tags: tuple[str, ...] = ()\n")
        self.assertEqual([], codes(src))

    def test_non_dataclass_ignored(self):
        src = "class C:\n    x = []\n    type = 'a'\n"
        self.assertEqual([], codes(src))

    def test_attribute_decorator_recognized(self):
        src = ("import dataclasses\n"
               "@dataclasses.dataclass\n"
               "class C:\n    x: list[int] = []\n")
        self.assertIn("DC002", codes(src))

    def test_string_annotations_classvar_initvar(self):
        src = ("from dataclasses import dataclass, InitVar\n"
               "from typing import ClassVar\n"
               "@dataclass\nclass C:\n"
               "    cache: 'ClassVar[list[int]]' = []\n"
               "    source: 'InitVar[str]' = ''\n")
        found = codes(src)
        self.assertIn("DC017", found)
        self.assertIn("DC019", found)

    def test_scan_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mod.py")
            with open(path, "w") as fh:
                fh.write("from dataclasses import dataclass\n"
                         "@dataclass\nclass C:\n"
                         "    x: list[int] = []\n")
            findings = scan_file(path)
            self.assertIn("DC002", [f.code for f in findings])
            self.assertEqual(path, findings[0].file)


class Cli(unittest.TestCase):
    def _write(self, tmp, name, text):
        path = os.path.join(tmp, name)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def test_clean_file_exit_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "ok.py", "x = 1\n")
            rc, out, _err = run_cli([path])
            self.assertEqual(0, rc)
            self.assertIn("0 error(s)", out)

    def test_warning_exit_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                tmp, "bad.py",
                "from dataclasses import dataclass\n"
                "@dataclass\nclass C:\n"
                "    password: str = ''\n")
            rc, out, _err = run_cli([path])
            self.assertEqual(1, rc)
            self.assertIn("DC035", out)

    def test_info_only_exit_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                tmp, "info.py",
                "from dataclasses import dataclass, field\n"
                "@dataclass\nclass C:\n"
                "    x: list = field(default_factory=list)\n")
            rc, out, _err = run_cli([path])
            self.assertEqual(0, rc)
            self.assertIn("DC030", out)

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                tmp, "bad.py",
                "from dataclasses import dataclass\n"
                "@dataclass\nclass C:\n"
                "    x: list[int] = []\n")
            rc, out, _err = run_cli(["--json", path])
            self.assertEqual(1, rc)
            payload = json.loads(out)
            self.assertEqual(1, payload["files"])
            self.assertGreaterEqual(
                payload["summary"]["error"], 1)
            self.assertIn("DC002",
                          [f["code"] for f in payload["findings"]])

    def test_format_json_output(self):
        rc, out, _err = run_cli(
            ["--format", "json", "-"], stdin_text="x = 1\n")
        self.assertEqual(0, rc)
        self.assertEqual([], json.loads(out)["findings"])

    def test_stdin(self):
        rc, out, _err = run_cli(
            ["-"],
            stdin_text="from dataclasses import dataclass\n"
                       "@dataclass\nclass C:\n"
                       "    x: list[int] = []\n")
        self.assertEqual(1, rc)
        self.assertIn("<stdin>", out)

    def test_directory_recursive(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "pkg"))
            self._write(tmp, os.path.join("pkg", "a.py"),
                        "from dataclasses import dataclass\n"
                        "@dataclass\nclass C:\n"
                        "    x: list[int] = []\n")
            self._write(tmp, "b.py", "x = 1\n")
            rc, out, _err = run_cli([tmp])
            self.assertEqual(1, rc)
            self.assertIn("2 file(s)", out)

    def test_missing_path_exit_two(self):
        rc, _out, err = run_cli(["/nonexistent/nope.py"])
        self.assertEqual(2, rc)
        self.assertIn("no such file", err)

    def test_empty_directory_exit_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, _out, err = run_cli([tmp])
            self.assertEqual(2, rc)
            self.assertIn("no *.py files", err)

    def test_no_paths_is_usage_error(self):
        with self.assertRaises(SystemExit) as ctx:
            run_cli([])
        self.assertEqual(2, ctx.exception.code)

    def test_version(self):
        with self.assertRaises(SystemExit) as ctx:
            run_cli(["--version"])
        self.assertEqual(0, ctx.exception.code)


if __name__ == "__main__":
    unittest.main()
