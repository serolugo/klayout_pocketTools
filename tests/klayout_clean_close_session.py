"""Startup macro for test_clean_uninstall.py: runs in a KLayout GUI session
(offscreen) with Pocket Tools installed as a Salt package. It records what the
session looks like with the package active, then closes the main window the
way a user does, so KLayout writes its settings file."""

import json

import pya

app = pya.Application.instance()
mw = app.main_window()
state = {}


def record():
    bindings = dict(mw.get_key_bindings())
    state["session"] = dict(
        background=app.get_config("background-color"),
        move=bindings.get("pocket_tools.tools.move"),
        guard=getattr(pya, "_pocket_config_guard", None) is not None,
        searches=len(getattr(getattr(pya, "_pocket_layer_search", None), "controllers", {})),
    )


def close():
    record()
    with open(clean_close_report, "w", encoding="utf-8") as handle:
        json.dump(state, handle)
    mw.close()
    app.exit(0)


# A layout is open, so the layer search drives the Layers panel's filter.
mw.create_layout(1)
timer = pya.QTimer(mw)
timer.singleShot = True
timer.timeout = close
# Autorun macros of the package run before this macro; give them a moment.
timer.start(1500)
pya._pocket_clean_close_test = (timer, close, record)
