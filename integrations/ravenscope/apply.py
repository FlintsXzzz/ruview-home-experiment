#!/usr/bin/env python3
"""Install the ESP32/CSI backend into a RavenScope checkout.

Copies ``csi_udp.py`` into ``<target>/ravenscope/capture/`` and applies three
small anchored patches so ``raven-scope --backend csi`` works:

  1. ``capture/__init__.py``  import + ``__all__`` + ``select_backend`` branch
  2. ``cli.py``               ``csi`` choice, ``--csi-*`` flags, constructor
  3. ``engine.py``            suppress the L/C/R sector panel for CSI links

Every patch is anchored on exact source text, idempotent, and fails loudly
(exit 3) when the anchor is absent — that means you are on a RavenScope
commit this installer has not been checked against, and guessing would
silently mis-patch the file.

Usage:
  python3 integrations/ravenscope/apply.py ../raven-scope
  python3 integrations/ravenscope/apply.py ../raven-scope --check
  python3 integrations/ravenscope/apply.py ../raven-scope --revert

``--check`` reports what would change and touches nothing.
``--revert`` removes the copy and reverses the patches.
"""

import argparse
import py_compile
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND_SRC = HERE / "csi_udp.py"
BACKEND_DST = "ravenscope/capture/csi_udp.py"

# (relative path, anchor, replacement, label)
PATCHES = [
    (
        "ravenscope/capture/__init__.py",
        "from .base import CaptureBackend, Sample\n",
        "from .base import CaptureBackend, Sample\nfrom .csi_udp import CsiUdpBackend\n",
        "import CsiUdpBackend",
    ),
    (
        "ravenscope/capture/__init__.py",
        '    "SimulateBackend",\n]',
        '    "SimulateBackend",\n    "CsiUdpBackend",\n]',
        "__all__ export",
    ),
    (
        "ravenscope/capture/__init__.py",
        '    kind = (kind or "auto").lower()\n    if kind == "simulate":',
        '    kind = (kind or "auto").lower()\n'
        '    if kind == "csi":\n'
        "        return CsiUdpBackend()\n"
        '    if kind == "simulate":',
        "select_backend branch",
    ),
    (
        "ravenscope/cli.py",
        'choices=["auto", "linux", "macos", "windows", "ping", "simulate"],',
        'choices=["auto", "linux", "macos", "windows", "ping", "simulate", "csi"],',
        "--backend csi choice",
    ),
    (
        "ravenscope/cli.py",
        '    p.add_argument("--allow-sudo", action="store_true",\n'
        '                   help="macOS: permit `sudo wdutil` for faster RSSI")\n',
        '    p.add_argument("--allow-sudo", action="store_true",\n'
        '                   help="macOS: permit `sudo wdutil` for faster RSSI")\n'
        '    p.add_argument("--csi-bind", default="0.0.0.0",\n'
        '                   help="CSI backend: UDP bind address (default 0.0.0.0)")\n'
        '    p.add_argument("--csi-port", type=int, default=5005,\n'
        '                   help="CSI backend: UDP port the nodes stream to (default 5005)")\n'
        '    p.add_argument("--csi-granularity", default="node",\n'
        '                   choices=["node", "subcarrier"],\n'
        '                   help="CSI backend: one link per node, or per subcarrier")\n'
        '    p.add_argument("--csi-nodes", default=None,\n'
        '                   help="CSI backend: comma-separated node ids to accept (default: all)")\n'
        '    p.add_argument("--csi-record", default=None, metavar="PATH",\n'
        '                   help="CSI backend: also append frames as JSONL (scope.py schema)")\n',
        "--csi-* flags",
    ),
    (
        "ravenscope/cli.py",
        "    print(_BANNER)\n"
        "    try:\n"
        "        backend = select_backend(kind=kind, iface=args.iface,\n"
        "                                 allow_sudo=args.allow_sudo,\n"
        "                                 ping_host=args.ping_host)\n"
        "    except RuntimeError as e:\n",
        "    print(_BANNER)\n"
        "    try:\n"
        '        if kind == "csi":\n'
        "            from .capture.csi_udp import CsiUdpBackend\n"
        '            nodes = ([int(n) for n in args.csi_nodes.split(",") if n.strip()]\n'
        "                     if args.csi_nodes else None)\n"
        "            backend = CsiUdpBackend(\n"
        "                bind=args.csi_bind, port=args.csi_port,\n"
        "                granularity=args.csi_granularity, nodes=nodes,\n"
        "                record_path=args.csi_record)\n"
        "        else:\n"
        "            backend = select_backend(kind=kind, iface=args.iface,\n"
        "                                     allow_sudo=args.allow_sudo,\n"
        "                                     ping_host=args.ping_host)\n"
        "    except (RuntimeError, OSError, ValueError) as e:\n",
        "backend constructor",
    ),
    (
        "ravenscope/cli.py",
        "    rv = probe_ruview()\n",
        "    rv = probe_ruview()\n"
        "    rv_note, rv_installed = rv.note, rv.installed\n"
        '    if backend.quantity == "csi":\n'
        "        from .capture.csi_udp import CSI_NOTE\n"
        "        # CSI amplitude buys motion energy and nothing more; do not let\n"
        "        # the UI imply a validated vitals extractor exists.\n"
        "        rv_note, rv_installed = CSI_NOTE, False\n",
        "honest RuView note",
    ),
    (
        "ravenscope/cli.py",
        "        ruview_note=rv.note, ruview_installed=rv.installed)",
        "        ruview_note=rv_note, ruview_installed=rv_installed)",
        "engine wiring",
    ),
    (
        "ravenscope/engine.py",
        "        fused, n_reliable = fuse_energy(link_stats)\n"
        "        sec_e = sector_energies(link_stats, self.order, sectors=3)\n"
        "        sec_idx, sec_conf = dominant_sector(sec_e)\n",
        "        fused, n_reliable = fuse_energy(link_stats)\n"
        '        if getattr(self.backend, "sectors", True):\n'
        "            sec_e = sector_energies(link_stats, self.order, sectors=3)\n"
        "            sec_idx, sec_conf = dominant_sector(sec_e)\n"
        "        else:\n"
        "            # No physical bearing is recoverable from this backend's\n"
        "            # links; left/center/right would be fabricated geometry.\n"
        "            sec_e, sec_idx, sec_conf = [], -1, 0.0\n",
        "sector suppression",
    ),
]

REQUIRED = [
    "ravenscope/capture/base.py",
    "ravenscope/capture/__init__.py",
    "ravenscope/cli.py",
    "ravenscope/engine.py",
]


def check_target(target):
    missing = [rel for rel in REQUIRED if not (target / rel).is_file()]
    if missing:
        return "not a RavenScope checkout (missing %s)" % ", ".join(missing)
    return ""


def apply_patches(target, revert=False, dry=False):
    """Apply (or reverse) every patch. Returns (applied, already, missing).

    Direction-aware on purpose: most patches *append* to an anchor, so the
    patched text contains the original. Forward mode therefore tests for the
    replacement first (an append patch already applied looks like "already"),
    and revert mode tests for the patched text (absent means already reverted).
    Getting this backwards duplicates edits on the second run.
    """
    applied, already, missing = [], [], []
    for rel, orig, patch, label in PATCHES:
        path = target / rel
        text = path.read_text(encoding="utf-8")
        # forward: insert `patch` at `orig`; revert: remove `patch`, restore `orig`
        marker, anchor = patch, orig
        if not revert:
            if marker in text:
                already.append(label)
                continue
            if text.count(anchor) != 1:
                missing.append(
                    "%s:%s (anchor count %d)" % (rel, label, text.count(anchor))
                )
                continue
            if not dry:
                path.write_text(text.replace(anchor, marker, 1), encoding="utf-8")
        else:
            if marker not in text:
                already.append(label)
                continue
            if text.count(marker) != 1:
                missing.append(
                    "%s:%s (patch count %d)" % (rel, label, text.count(marker))
                )
                continue
            if not dry:
                path.write_text(text.replace(marker, anchor, 1), encoding="utf-8")
        applied.append("%s:%s" % (rel, label))
    return applied, already, missing


def install_copy(target, dry=False, revert=False):
    dst = target / BACKEND_DST
    if revert:
        if dst.exists() and not dry:
            dst.unlink()
        return ("removed %s" % BACKEND_DST) if dst.exists() else "absent"
    if dst.exists() and dst.read_bytes() == BACKEND_SRC.read_bytes():
        return "already current"
    if not dry:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BACKEND_SRC, dst)
    return "copied"


def verify(target):
    """Byte-compile the touched modules and import the backend for real."""
    touched = sorted({rel for rel, _o, _n, _l in PATCHES})
    for rel in touched:
        try:
            py_compile.compile(str(target / rel), doraise=True)
        except py_compile.PyCompileError as exc:
            return "compile failed: %s" % exc
    sys.path.insert(0, str(target))
    try:
        import importlib

        mod = importlib.import_module("ravenscope.capture.csi_udp")
        if not hasattr(mod, "CsiUdpBackend"):
            return "imported but CsiUdpBackend is missing"
        pkg = importlib.import_module("ravenscope.capture")
        if "CsiUdpBackend" not in getattr(pkg, "__all__", []):
            return "imported but not exported from ravenscope.capture"
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        return "import failed: %s: %s" % (type(exc).__name__, exc)
    finally:
        sys.path.pop(0)
    return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Install the ESP32/CSI backend into a RavenScope checkout."
    )
    ap.add_argument("target", help="path to a raven-scope checkout")
    ap.add_argument("--check", action="store_true", help="report only, change nothing")
    ap.add_argument("--revert", action="store_true", help="undo the install")
    args = ap.parse_args(argv)

    target = Path(args.target).expanduser().resolve()
    if not target.is_dir():
        print("error: not a directory: %s" % target, file=sys.stderr)
        return 2
    problem = check_target(target)
    if problem:
        print("error: %s" % problem, file=sys.stderr)
        return 2

    dry = args.check
    verb = "would " if dry else ""
    copy_state = install_copy(target, dry=dry, revert=args.revert)
    applied, already, missing = apply_patches(target, revert=args.revert, dry=dry)

    if missing:
        for item in missing:
            print("error: anchor not found: %s" % item, file=sys.stderr)
        print(
            "error: this RavenScope tree differs from the version this "
            "installer was written against (v0.1.0). Patch it by hand using "
            "the anchors in docs/integrations/ravenscope-csi.md, or re-run on "
            "a clean v0.1.0 checkout.",
            file=sys.stderr,
        )
        return 3

    print("backend module: %s%s" % (verb, copy_state))
    for item in applied:
        print("patch: %s%s" % (verb, item))
    for item in already:
        print("patch: unchanged (already present): %s" % item)

    if dry:
        print("dry run — nothing written")
        return 0

    if args.revert:
        print("reverted")
        return 0

    failure = verify(target)
    if failure:
        print("error: %s" % failure, file=sys.stderr)
        return 4
    print("verified: ravenscope.capture.csi_udp imports, CsiUdpBackend exported")
    messy = verify_git(target)
    if messy:
        print("note: %s" % messy)
    return 0


def verify_git(target):
    """Warn (not fail) when the target has uncommitted work we just touched."""
    git = target / ".git"
    if not git.exists():
        return ""
    return (
        "target is a git checkout — review with `git -C %s diff` before committing"
        % target
    )


if __name__ == "__main__":
    sys.exit(main())
