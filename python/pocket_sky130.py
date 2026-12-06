"""SKY130 PCell startup instrumentation and diagnostics for KLayout's own Python."""

import importlib
from html import escape
from pathlib import Path
import sys
import sysconfig
import textwrap
import traceback
from xml.etree import ElementTree as ET


LIBRARY_NAME = "skywater130"
TRANSISTORS = {"nfet", "pfet"}
STARTUP_MARKER = "# Pocket Tools: SKY130 startup diagnostics v1"


def instrument_startup(package):
    """Preserve upstream code/metadata, adding a precise error record before its bare except."""
    macro = package / "tech/sky130/pymacros/sky130_pcells.lym"
    if not macro.is_file():
        raise ValueError(f"The SKY130 package does not contain the PCell macro: {macro}")
    source = macro.read_text(encoding="utf-8")
    root = ET.fromstring(source)
    node = root.find("text")
    if node is None or not node.text:
        raise ValueError("The SKY130 macro contains no Python code.")
    if STARTUP_MARKER in node.text:
        return
    if root.findtext("autorun", "false").strip().lower() != "true":
        raise ValueError("The SKY130 macro does not have autorun enabled.")
    original = node.text
    prefix = '''import pya as _pocket_pya
import traceback as _pocket_traceback
_pocket_state = {"macro": __file__, "attempted": True, "success": False}
_pocket_pya._pocket_sky130_startup = _pocket_state
try:
    # Import first so the upstream bare except cannot hide the real exception.
    import gdsfactory
'''
    suffix = '''
    _pocket_library = _pocket_pya.Library.library_by_name("skywater130", "sky130")
    if _pocket_library is None or not {"nfet", "pfet"}.issubset(set(_pocket_library.layout().pcell_names())):
        raise RuntimeError("The macro did not register skywater130 with the nfet and pfet PCells.")
    _pocket_state["success"] = True
except BaseException as _pocket_error:
    _pocket_state["error"] = type(_pocket_error).__name__ + ": " + str(_pocket_error)
    _pocket_state["traceback"] = _pocket_traceback.format_exc()
    print("[SKY130 PCells] " + _pocket_state["error"])
    print(_pocket_state["traceback"])
'''
    code = STARTUP_MARKER + "\n" + prefix + textwrap.indent(original, "    ") + suffix
    start = source.index("<text>") + len("<text>")
    end = source.index("</text>", start)
    # Do not reserialize the document: keep upstream's copyright/license comments.
    macro.write_text(source[:start] + escape(code, quote=False) + source[end:], encoding="utf-8")


def diagnostics(technology, runtime=None, importer=None):
    """Observe the registry; never execute the macro or create PCells during status."""
    technology = Path(technology) if technology is not None else None
    macro = technology.parent / "pymacros/sky130_pcells.lym" if technology else None
    result = dict(technology_installed=bool(technology and technology.is_file()),
                  macro=str(macro) if macro else None, macro_present=False, autorun=False,
                  registered=None, library=LIBRARY_NAME, pcells=[], startup=None,
                  gdsfactory=None, import_error=None, import_traceback=None)
    if macro and macro.is_file():
        result["macro_present"] = True
        try:
            root = ET.parse(macro).getroot()
            result["autorun"] = root.findtext("autorun", "false").strip().lower() == "true"
            result["instrumented"] = STARTUP_MARKER in root.findtext("text", "")
        except (OSError, ET.ParseError) as exc:
            result["macro_error"] = type(exc).__name__ + ": " + str(exc)
    if runtime is None:
        return result

    # Exact upstream name AND transistor declarations. Basic/CIDESI are unrelated.
    library = runtime.Library.library_by_name(LIBRARY_NAME, "sky130")
    result["registered"] = library is not None
    if library is not None:
        result["pcells"] = list(library.layout().pcell_names())
    startup = getattr(runtime, "_pocket_sky130_startup", None)
    if startup and macro and Path(startup.get("macro", "")).resolve() == macro.resolve():
        result["startup"] = dict(startup)
    try:
        module = (importer or importlib.import_module)("gdsfactory")
        result["gdsfactory"] = str(getattr(module, "__version__", "import OK"))
    except Exception as exc:
        result["import_error"] = type(exc).__name__ + ": " + str(exc)
        result["import_traceback"] = traceback.format_exc()
    result["python"] = sys.version.splitlines()[0]
    result["platform"] = sysconfig.get_platform()
    result["prefix"] = sys.prefix
    return result


def status_rows(technology, runtime=None):
    result = diagnostics(technology, runtime)
    rows = [("SKY130 technology", "Installed" if result["technology_installed"] else "Not installed"),
            ("PCell macro", ("Present: " + result["macro"]) if result["macro_present"] else "sky130_pcells.lym is missing"),
            ("PCell autorun", "Enabled" if result["autorun"] else "Disabled")]
    if result.get("macro_error"):
        rows.append(("Macro error", result["macro_error"]))
    if runtime is None:
        rows.append(("SKY130 PCells", "Not checked: run pdk status sky130 inside KLayout"))
        return rows
    if result["registered"]:
        pcells = set(result["pcells"])
        summary = f"Registered: {LIBRARY_NAME} ({len(pcells)} PCells)"
        if not TRANSISTORS.issubset(pcells):
            summary += "; nfet/pfet missing"
    else:
        summary = f"NOT registered: {LIBRARY_NAME}"
    rows.append(("SKY130 PCells", summary))
    startup = result["startup"]
    if startup:
        execution = "Ran successfully" if startup["success"] else "Ran with an error: " + startup.get("error", "unknown")
    else:
        execution = "No run recorded in this session; restart with the instrumented macro"
    rows.extend([
        ("PCell startup", execution),
        ("gdsfactory", "ERROR: " + result["import_error"] if result["import_error"] else result["gdsfactory"]),
        ("KLayout Python", result["python"] + " / " + result["platform"]),
        ("Python environment", result["prefix"]),
    ])
    if result["import_error"]:
        advice = ("Install gdsfactory and its dependencies for the Python and ABI of KLayout; "
                  "installing them only in the system Python does not make them available here. "
                  "Point KLAYOUT_PYTHONPATH to a compatible site-packages and restart.")
        if result["platform"].startswith("mingw"):
            advice += (" This executable uses MinGW: CPython win_amd64 wheels are not equivalent. "
                       "Use dependencies built for MinGW, or a KLayout and Python with compatible ABIs "
                       "(for example, both on Linux/WSL). Do not mix their DLL/PYD files.")
        rows.append(("How to fix", advice))
    elif not result["registered"]:
        rows.append(("How to fix", "Check the sky130_pcells.lym startup error in the macro output. "
                     "If gdsfactory imports but cells/kfactory fails, check the versions/API of the PDK revision. "
                     "Other libraries being present does not register skywater130."))
    rows.append(("Functional test", "Create a layout with the sky130 technology; Libraries > skywater130 > nfet or pfet. "
                 "An instance with valid geometry confirms it works; registering the library is not enough."))
    return rows
