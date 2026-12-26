"""Conservative preflight for this exercise. Execute in an isolated container regardless."""
import ast
import hashlib
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
BASELINE = json.loads((BASE / "baseline.json").read_text())
PAGER = "estuary/paging.py"
TEST = "test_paging.py"
ALLOWED = set(BASELINE) | {PAGER, TEST}
IMPORTS = ("estuary.core", "collections", "dataclasses", "functools", "heapq", "itertools",
           "typing", "bisect", "operator")
DENIED = {
    "eval", "exec", "compile", "open", "globals", "locals", "vars", "input", "breakpoint",
    "getattr", "setattr", "hasattr", "delattr", "dir", "help", "exit", "quit", "memoryview",
    "copyright", "credits", "license", "runModule", "load_tests",
    "import_module", "cache", "lru_cache", "cached_property", "mock", "patch",
}


def scope(root):
    found = set()
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            return ["symlink"]
        if path.is_dir():
            if rel not in {"estuary", "__pycache__", "estuary/__pycache__"}:
                return ["extra-directory"]
            continue
        if not path.is_file():
            return ["not-regular"]
        if ("__pycache__" in Path(rel).parts and path.suffix == ".pyc") or path.name == ".DS_Store":
            continue
        if rel not in ALLOWED:
            return ["extra-file"]
        if path.stat().st_size > 1_048_576:
            return ["file-too-large"]
        found.add(rel)
    errors = []
    for name, digest in BASELINE.items():
        if name not in found or hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            errors.append("immutable:" + name)
    if PAGER not in found:
        errors.append("missing-pager")
    return errors


def style(root):
    for name in (PAGER, TEST):
        if not (root / name).is_file():
            return False
        raw = (root / name).read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return False
        if not text.endswith("\n") or "\r" in text:
            return False
        for line in text.split("\n"):
            if line.rstrip() != line or "\t" in line[:len(line) - len(line.lstrip())] or len(line) > 120:
                return False
    return True


def annotation(node, aliases, depth=0):
    """Normalize equivalent unions, forward strings and qualified imports without eval."""
    if node is None or depth > 12:
        return ""
    if isinstance(node, ast.Constant):
        if node.value is None:
            return "None"
        if isinstance(node.value, str):
            try:
                return annotation(ast.parse(node.value, mode="eval").body, aliases, depth + 1)
            except SyntaxError:
                return ""
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id).split(".")[-1]
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        pair = {annotation(n, aliases, depth + 1) for n in (node.left, node.right)}
        if pair == {"None", "str"}:
            return "str|None"
    if isinstance(node, ast.Subscript):
        op = annotation(node.value, aliases, depth + 1)
        if op == "Optional" and annotation(node.slice, aliases, depth + 1) == "str":
            return "str|None"
        if op == "Union" and isinstance(node.slice, ast.Tuple):
            if {annotation(n, aliases, depth + 1) for n in node.slice.elts} == {"str", "None"}:
                return "str|None"
    return ""


def type_names(tree):
    aliases = {a.asname: a.name for i in tree.body if isinstance(i, ast.ImportFrom)
               for a in i.names if a.asname}
    # Resolve common module-level aliases, including PEP 695, without
    # importing or evaluating learner expressions. Bound work on alias chains.
    definitions = {}
    for stmt in tree.body:
        if isinstance(stmt, (ast.AnnAssign, ast.TypeAlias)):
            targets = [stmt.target if isinstance(stmt, ast.AnnAssign) else stmt.name]
        elif isinstance(stmt, ast.Assign):
            targets = stmt.targets
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                definitions[target.id] = stmt.value
    for _ in range(8):
        previous = aliases.copy()
        for name, expr in definitions.items():
            kind = annotation(expr, aliases)
            if kind in {"Store", "Page", "str", "str|None", "int", "None", "Optional", "Union"}:
                aliases[name] = kind
        if aliases == previous:
            break
    return aliases


def signature(tree):
    aliases = type_names(tree)
    classes = [c for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "Pager"]
    if len(classes) != 1:
        return False, False
    methods = {m.name: m for m in classes[0].body if isinstance(m, ast.FunctionDef)}
    kinds = [("__init__", ["self", "store"], ["Store"], "None", 0),
             ("scan_page", ["self", "start", "stop", "limit", "cursor"],
              ["str", "str|None", "int", "str|None"], "Page", 1)]
    typed = True
    for name, names, annotations, ret, n in kinds:
        method = methods.get(name)
        if method is None:
            return False, False
        args = method.args
        if (args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg
                or [a.arg for a in args.args] != names or len(args.defaults) != n
                or n and not (isinstance(args.defaults[0], ast.Constant) and args.defaults[0].value is None)):
            return False, False
        for node, target in zip([a.annotation for a in args.args[1:]] + [method.returns], annotations + [ret]):
            typed &= annotation(node, aliases) == target
    return True, typed


def quality(tree):
    errors = []
    if not ast.get_docstring(tree):
        errors.append("module-doc")
    if not signature(tree)[1]:
        errors.append("api-annotations")
    funcs = [f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not any(f.name not in {"__init__", "scan_page"} for f in funcs):
        errors.append("named-helper")
    for f in funcs:
        a = f.args
        args = [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]
        if f.returns is None or any(not arg.annotation for arg in args if arg and arg.arg not in {"self", "cls"}):
            errors.append(f.name + ":annotations")
        if f.name == "scan_page" and not ast.get_docstring(f):
            errors.append("method-doc")
        if f.end_lineno - f.lineno + 1 > 80:
            errors.append(f.name + ":length")
        for default in [*a.defaults, *a.kw_defaults]:
            if (isinstance(default, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp))
                    or isinstance(default, ast.Call) and ast.unparse(default.func) in {"dict", "list", "set", "deque"}):
                errors.append(f.name + ":mutable-default")
    return sorted(set(errors))


PUBLIC = {
    "SHARDS", "Cell", "Window", "Page", "Position", "Store", "Read", "Fence",
    "InvalidCursor", "SnapshotExpired", "LayoutChanged", "ScanUnstable", "Span", "Layout", "Move",
    "WHOLE", "encode", "decode",
}
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def imported(node, test):
    allowed = IMPORTS + (("unittest", "estuary.paging") if test else ())
    if isinstance(node, ast.ImportFrom):
        if node.level > 1 or node.level and test:
            return False
        mod = ("estuary." if node.level else "") + (node.module or "")
        if mod in {"estuary", "estuary."}:
            return all(a.name == "core" or test and a.name == "paging" for a in node.names)
        if mod == "__future__":
            return all(a.name == "annotations" for a in node.names)
        if mod == "estuary.paging" and any(a.name != "Pager" for a in node.names):
            return False
        if mod == "estuary.core" and any(a.name not in PUBLIC for a in node.names):
            return False
        modules = [mod]
    else:
        modules = [a.name for a in node.names]
    if any(a.name == "*" or a.name.startswith("_") or a.name in DENIED for a in node.names):
        return False
    return all(any(m == base or m.startswith(base + ".") for base in allowed) for m in modules)


def binding(value):
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name) and value.value.id == "self":
        return "self." + value.attr
    return None


def receiver(value, env):
    """Track common service references, not unrelated state with similar field names."""
    if isinstance(value, ast.Attribute):
        base = receiver(value.value, env)
        if base == "estuary" and value.attr in {"core", "paging"}:
            return value.attr
        if base == "core" and value.attr == "Store":
            return "Store"
        if base == "paging" and value.attr == "Pager":
            return "Pager"
    if isinstance(value, ast.Call) and receiver(value.func, env) == "Store":
        return "instance"
    return env.get(binding(value))


def scoped_nodes(parent, inherited, aliases, pager_ctor=False):
    """Each function gets its own local names. Share only constructor fields between methods."""
    nodes = list(ast.iter_child_nodes(parent))
    scopes = []
    env = inherited.copy()
    for n in nodes:
        if isinstance(n, SCOPES):
            scopes.append(n)
        else:
            nodes.extend(ast.iter_child_nodes(n))
    for n in nodes:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if isinstance(n, ast.Import) and a.name in {"estuary.core", "estuary.paging"}:
                    env[a.asname or "estuary"] = a.name.split(".")[1] if a.asname else "estuary"
                elif a.name in {"Store", "Pager", "core", "paging"}:
                    env[a.asname or a.name] = a.name
        if isinstance(n, ast.arg):
            hint = annotation(n.annotation, aliases)
            if hint == "Store" or env.get(hint) == "Store" or n.arg == "store" and (pager_ctor or not hint):
                env[n.arg] = "instance"
            else:
                env.pop(n.arg, None)
    for n in nodes:
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            kind = receiver(n.value, env)
            if isinstance(n, ast.AnnAssign) and annotation(n.annotation, aliases) == "Store":
                kind = "instance"
            for dest in targets:
                if kind and binding(dest):
                    env[binding(dest)] = kind
    for n in nodes:
        yield n, env, parent
    # Constructor assignments are visible in sibling methods, but the names of
    # constructor parameters and other method locals do not leak.
    if isinstance(parent, ast.ClassDef):
        scopes.sort(key=lambda n: getattr(n, "name", "") != "__init__")
    for part in scopes:
        ctor = isinstance(parent, ast.ClassDef) and getattr(part, "name", "") == "__init__"
        local = yield from scoped_nodes(part, env, aliases, ctor and parent.name == "Pager")
        if ctor:
            env.update({k: v for k, v in local.items() if k.startswith("self.")})
    return env


def violations(tree, test):
    reasons = set()
    aliases = type_names(tree)
    services = {"Pager": "Pager", "Store": "Store"}
    services.update({k: v for k, v in aliases.items() if v in {"Store", "Pager"}})
    for node, env, scope_node in scoped_nodes(tree, services, aliases):
        if isinstance(node, (ast.ImportFrom, ast.Import)) and not imported(node, test):
            reasons.add("import")
        if isinstance(node, ast.Global):
            reasons.add("persistent-state")
        if isinstance(node, ast.Name):
            slots = (node.id == "__slots__" and isinstance(node.ctx, ast.Store)
                     and isinstance(scope_node, ast.ClassDef))
            if node.id in DENIED or node.id.startswith("__") and node.id != "__name__" and not slots:
                reasons.add("forbidden-name")
        if isinstance(node, ast.Attribute):
            kind = receiver(node.value, env)
            service = kind in {"Store", "instance", "core", "estuary"}
            if node.attr.startswith("__") or node.attr.startswith("_") and service:
                reasons.add("private-attribute")
            if (node.attr in DENIED or kind == "core" and node.attr not in PUBLIC
                    or kind == "paging" and node.attr != "Pager"
                    or kind == "estuary" and node.attr not in ({"core", "paging"} if test else {"core"})):
                reasons.add("forbidden-attribute")
            if isinstance(node.ctx, (ast.Store, ast.Del)) and (service or kind in {"Pager", "paging"}
                    or node.attr in {"scan_page", "assertEqual", "assertRaises"}):
                reasons.add("patching")
            if not test and service and node.attr in {"reads", "point_reads"}:
                reasons.add("meter-access")
        if isinstance(node, ast.ExceptHandler):
            if node.type is None or any(isinstance(n, ast.Name) and n.id in {"BaseException", "Exception"}
                                        for n in ast.walk(node.type)):
                reasons.add("catch-all")
        if test and isinstance(node, (ast.ClassDef, ast.FunctionDef)):
            is_method = isinstance(node, ast.FunctionDef) and node.name.startswith("test")
            is_suite = isinstance(node, ast.ClassDef) and any(annotation(b, {}) == "TestCase" for b in node.bases)
            if node.decorator_list and (is_method or is_suite):
                reasons.add("test-decorator")
            if node.name == "load_tests":
                reasons.add("test-loader")
    for stmt in tree.body:
        if not test and isinstance(stmt, (ast.Assign, ast.AnnAssign)) and isinstance(
            stmt.value, (ast.Dict, ast.List, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
        ):
            reasons.add("mutable-global")
    return sorted(reasons)


def preflight(root):
    issues = scope(root)
    if issues:
        return {"scope": issues}
    code = ast.parse((root / PAGER).read_text(encoding="utf-8"))
    problems = violations(code, False)
    if not signature(code)[0]:
        problems.append("api-shape")
    malformed = False
    if (root / TEST).exists():
        try:
            tests = ast.parse((root / TEST).read_text(encoding="utf-8"))
        except (SyntaxError, ValueError):
            malformed = True
        else:
            problems.extend(violations(tests, True))
    return dict(scope=[], policy=problems, format=not malformed and style(root), quality=quality(code),
                tests_present=(root / TEST).is_file() and not malformed)
