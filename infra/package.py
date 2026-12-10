"""Build the two code packages: the agent for AgentCore Runtime and the Lambda function.

Both run on Linux arm64 with Python 3.12, so dependencies are fetched as arm64 wheels
(`uv pip install --python-platform aarch64-manylinux2014 --only-binary=:all:`), never built
on this machine. The zip is deterministic: same inputs give the same bytes and the same hash.
"""
import ast
import base64
import hashlib
import shutil
import stat
import subprocess
import tomllib
import zipfile
from pathlib import Path

PYTHON_VERSION = "3.12"
PLATFORM = "aarch64-manylinux2014"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
SKIP_DIRS = {"__pycache__", "tests", ".pytest_cache"}

# Source files are found by following imports from these modules, so a package that is imported is never left out.
# Toolsets are loaded by name (toolsets.tools_module), so each toolset's tools module is listed too.
TOOLSET_NAMES = ["library", "ecfr", "us-code", "federal-register", "govinfo", "ssa-poms", "mississippi-code",
                 "standards", "web-search"]
ENTRY_MODULES = {
    "agent": ["agents.entrypoint", "agents.pipeline", "agents.models", "agents.stores",
              *(f"toolsets.{name}.tools" for name in TOOLSET_NAMES)],
    "api": ["api.handler"],
}
LOCAL_PACKAGES = {"core", "agents", "toolsets", "checks", "export", "memory", "library_build", "api"}
DATA_SUFFIXES = {".md", ".json", ".txt"}  # prompts, skill files, site lists, address lists
MODULES_ONLY = {"library_build"}  # only the modules that are imported; its data files are for building the library

# AgentCore Runtime starts `python main.py`; the package folders sit beside it.
AGENT_SHIM = "from agents.entrypoint import app, serve\n\nif __name__ == '__main__':\n    serve()\n"


def requirements(source_root: Path, kind: str) -> list[str]:
    project = tomllib.loads((source_root / "pyproject.toml").read_text())["project"]
    deps = list(project["dependencies"])
    if kind == "agent":
        deps += project.get("optional-dependencies", {}).get("agents", [])
    else:
        deps = [d for d in deps if not d.lower().startswith("boto3")]  # Lambda already has boto3
    return sorted(deps)


def install_dependencies(deps: list[str], build_dir: Path, refresh: bool = False) -> Path:
    key = hashlib.sha256("\n".join(deps + [PYTHON_VERSION, PLATFORM]).encode()).hexdigest()[:12]
    target = build_dir / f"deps-{key}"
    if target.exists() and refresh:
        shutil.rmtree(target)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        requirements_file = build_dir / f"requirements-{key}.txt"
        requirements_file.write_text("\n".join(deps) + "\n")
        subprocess.run(
            ["uv", "pip", "install", "--python-platform", PLATFORM, "--python-version", PYTHON_VERSION,
             "--only-binary=:all:", "--target", str(target), "-r", str(requirements_file)],
            check=True, capture_output=True, text=True)
    return target


def _module_file(source_root: Path, name: str) -> Path | None:
    parts = name.split(".")
    if parts[0] not in LOCAL_PACKAGES:
        return None
    for path in (source_root.joinpath(*parts).with_suffix(".py"), source_root.joinpath(*parts, "__init__.py")):
        if path.is_file():
            return path
    return None


def _imported_names(path: Path, module: str) -> set[str]:
    """Every module name an import in the file could refer to, including imports inside functions."""
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".")[: len(package.split(".")) - node.level + 1]
                base = ".".join(anchor + ([base] if base else []))
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


def source_files(source_root: Path, entries: list[str]) -> list[Path]:
    """The source files the entry modules need: every local module they import, directly or not, the
    __init__.py of each package on the way, and the data files (prompts, skills, lists) of those packages."""
    seen: dict[str, Path] = {}
    queue = list(entries)
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        path = _module_file(source_root, name)
        if path is None:
            continue
        seen[name] = path
        parts = name.split(".")
        queue += [".".join(parts[:n]) for n in range(1, len(parts))]
        queue += sorted(_imported_names(path, name))
    files = set(seen.values())
    for path in list(files):
        folder = path.parent
        if folder.relative_to(source_root).parts[0] in MODULES_ONLY:
            continue
        for data in folder.rglob("*"):
            inside = data.relative_to(folder).parts[:-1]
            plain_folders = all(not (folder.joinpath(*inside[:n + 1]) / "__init__.py").exists()
                                for n in range(len(inside)))
            if data.is_file() and data.suffix in DATA_SUFFIXES and plain_folders \
                    and not SKIP_DIRS & set(data.relative_to(source_root).parts):
                files.add(data)
    return sorted(files)


def collect(root: Path, kind: str, source_root: Path, extra: dict[str, str]) -> dict[str, bytes]:
    """Map of path in the zip to file bytes, in sorted order."""
    files: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not SKIP_DIRS & set(path.relative_to(root).parts) and path.suffix != ".pyc":
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    for path in source_files(source_root, ENTRY_MODULES[kind]):
        files[path.relative_to(source_root).as_posix()] = path.read_bytes()
    files.update({name: text.encode() for name, text in extra.items()})
    return dict(sorted(files.items()))


def write_zip(files: dict[str, bytes], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            executable = name.startswith("bin/")
            info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)


def build(kind: str, source_root: Path, build_dir: Path, refresh: bool = False) -> tuple[Path, str]:
    """Return the zip path and its short content hash. `kind` is 'agent' or 'api'."""
    deps = install_dependencies(requirements(source_root, kind), build_dir, refresh)
    extra = {"main.py": AGENT_SHIM} if kind == "agent" else {}
    files = collect(deps, kind, source_root, extra)
    digest = hashlib.sha256()
    for name, data in files.items():
        digest.update(name.encode() + b"\0" + data)
    short = digest.hexdigest()[:16]
    target = build_dir / f"{kind}-{short}.zip"
    if not target.exists():
        write_zip(files, target)
    return target, short


def lambda_code_sha256(path: Path) -> str:
    """The CodeSha256 Lambda reports for an uploaded zip."""
    return base64.b64encode(hashlib.sha256(path.read_bytes()).digest()).decode()
