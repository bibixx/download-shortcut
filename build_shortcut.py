#!/usr/bin/env python3
"""Build and sign "Download Video.shortcut" for a-Shell mini.

    python3 build_shortcut.py

Writes build/unsigned.shortcut, then signs it into dist/ with `shortcuts sign`.
"""

import plistlib
import subprocess
import sys
import uuid
from pathlib import Path

SHORTCUT_VERSION = "1.1"
SHORTCUT_NAME = "Download Video"

ROOT = Path(__file__).resolve().parent
HELPER = ROOT / "swdlt.py"
UNSIGNED = ROOT / "build" / "unsigned.shortcut"
SIGNED = ROOT / "dist" / f"{SHORTCUT_NAME}.shortcut"

ASHELL_BUNDLE = "AsheKube.app.a-Shell-mini"
DOWNLOAD_DIR = "swdlt-downloads"

# yt-dlp-ejs and yt-dlp-apple-webkit-jsi give yt-dlp a JavaScript runtime
# (WebKit) on iOS, which YouTube extraction needs.
PACKAGES = "yt-dlp yt-dlp-ejs yt-dlp-apple-webkit-jsi"
PIP = "pip install --disable-pip-version-check"

# Shortcuts condition codes.
CONTAINS = 99
HAS_ANY_VALUE = 100
HAS_NO_VALUE = 101
DOES_NOT_CONTAIN = 999

_uuid_namespace = uuid.UUID("6f1c2d9e-3a57-4b8e-9c41-2d7a5e0b8f13")
_uuid_counter = 0


def new_uuid():
    """Deterministic UUIDs so rebuilding gives the same plist."""
    global _uuid_counter
    _uuid_counter += 1
    return str(uuid.uuid5(_uuid_namespace, str(_uuid_counter))).upper()


# ---- values -----------------------------------------------------------------

class Output:
    """The output of an earlier action, usable as a token."""

    def __init__(self, uuid_, name):
        self.uuid, self.name = uuid_, name

    def token(self):
        return {"OutputName": self.name, "OutputUUID": self.uuid, "Type": "ActionOutput"}


class Var:
    def __init__(self, name):
        self.name = name

    def token(self):
        return {"Type": "Variable", "VariableName": self.name}


class _ShortcutInput:
    def token(self):
        return {"Type": "ExtensionInput"}


SHORTCUT_INPUT = _ShortcutInput()


def attachment(value):
    return {"Value": value.token(), "WFSerializationType": "WFTextTokenAttachment"}


def text(*parts):
    """A text field mixing literal strings and variables."""
    if all(isinstance(p, str) for p in parts):
        return "".join(parts)
    string, ranges = "", {}
    for part in parts:
        if isinstance(part, str):
            string += part
        else:
            position = len(string.encode("utf-16-le")) // 2
            ranges[f"{{{position}, 1}}"] = part.token()
            string += "￼"
    return {
        "Value": {"attachmentsByRange": ranges, "string": string},
        "WFSerializationType": "WFTextTokenString",
    }


# ---- actions ----------------------------------------------------------------

class Builder:
    def __init__(self):
        self.actions = []

    def add(self, identifier, params, output_name=None):
        params = dict(params)
        out = None
        if output_name:
            params["UUID"] = new_uuid()
            out = Output(params["UUID"], output_name)
        self.actions.append({"WFWorkflowActionIdentifier": identifier, "WFWorkflowActionParameters": params})
        return out

    # Built-in actions

    def comment(self, body):
        self.add("is.workflow.actions.comment", {"WFCommentActionText": body})

    def text(self, *parts):
        return self.add("is.workflow.actions.gettext", {"WFTextActionText": text(*parts)}, "Text")

    def set_name(self, value, name):
        return self.add("is.workflow.actions.setitemname", {
            "WFInput": attachment(value),
            "WFName": name,
            "WFDontIncludeFileExtension": False,
        }, "Renamed Item")

    def set_variable(self, name, value):
        self.add("is.workflow.actions.setvariable", {"WFVariableName": name, "WFInput": attachment(value)})

    def get_urls(self, value):
        return self.add("is.workflow.actions.detect.link", {"WFInput": text(value)}, "URLs")

    def first_item(self, value):
        return self.add("is.workflow.actions.getitemfromlist", {
            "WFInput": attachment(value),
            "WFItemSpecifier": "First Item",
        }, "Item from List")

    def ask_url(self, prompt):
        return self.add("is.workflow.actions.ask", {
            "WFAskActionPrompt": prompt,
            "WFInputType": "URL",
        }, "Provided Input")

    def ask_text(self, prompt, default=""):
        return self.add("is.workflow.actions.ask", {
            "WFAskActionPrompt": prompt,
            "WFInputType": "Text",
            "WFAskActionDefaultAnswer": default,
        }, "Provided Input")

    def split_lines(self, value):
        return self.add("is.workflow.actions.text.split", {
            "text": text(value),
            "WFTextSeparator": "New Lines",
        }, "Split Text")

    def choose_from_list(self, value, prompt):
        return self.add("is.workflow.actions.choosefromlist", {
            "WFInput": attachment(value),
            "WFChooseFromListActionPrompt": prompt,
            "WFChooseFromListActionSelectMultiple": False,
        }, "Chosen Item")

    def alert(self, title, *message):
        self.add("is.workflow.actions.alert", {
            "WFAlertActionTitle": title,
            "WFAlertActionMessage": text(*message),
            "WFAlertActionCancelButtonShown": False,
        })

    def quick_look(self, value):
        self.add("is.workflow.actions.previewdocument", {"WFInput": attachment(value)})

    def stop(self):
        self.add("is.workflow.actions.exit", {})

    # Control flow

    def if_(self, value, condition, string=None):
        group = new_uuid()
        params = {
            "GroupingIdentifier": group,
            "WFControlFlowMode": 0,
            "WFCondition": condition,
            "WFInput": {"Type": "Variable", "Variable": attachment(value)},
        }
        if string is not None:
            params["WFConditionalActionString"] = string
        self.add("is.workflow.actions.conditional", params)
        return group

    def otherwise(self, group):
        self.add("is.workflow.actions.conditional", {"GroupingIdentifier": group, "WFControlFlowMode": 1})

    def end_if(self, group):
        self.add("is.workflow.actions.conditional", {"GroupingIdentifier": group, "WFControlFlowMode": 2})

    def menu(self, prompt, items):
        group = new_uuid()
        self.add("is.workflow.actions.choosefrommenu", {
            "GroupingIdentifier": group,
            "WFControlFlowMode": 0,
            "WFMenuPrompt": prompt if isinstance(prompt, (str, dict)) else text(prompt),
            "WFMenuItems": items,
        })
        return group

    def case(self, group, title):
        self.add("is.workflow.actions.choosefrommenu", {
            "GroupingIdentifier": group,
            "WFControlFlowMode": 1,
            "WFMenuItemTitle": title,
        })

    def end_menu(self, group):
        self.add("is.workflow.actions.choosefrommenu", {"GroupingIdentifier": group, "WFControlFlowMode": 2})

    def match_text(self, value, pattern):
        return self.add("is.workflow.actions.text.match", {
            "text": text(value),
            "WFMatchTextPattern": pattern,
            "WFMatchTextCaseSensitive": False,
        }, "Matches")

    def wait_to_return(self):
        self.add("is.workflow.actions.waittoreturn", {})

    # a-Shell actions

    def put_file(self, value):
        self.add(f"{ASHELL_BUNDLE}.PutFileIntent", {
            "file": attachment(value),
            "overwrite": True,
            "ShowWhenRun": False,
        })

    def get_file(self, *path):
        return self.add(f"{ASHELL_BUNDLE}.GetFileIntent", {
            "fileName": text(*path),
            "errorIfNotFound": True,
            # Return the file's data, not a file URL: on iOS 27.2 a Get File that
            # returns a file URL never completes. The data is held in memory,
            # so very large videos may fail.
            "copyFile": True,
            "ShowWhenRun": False,
        }, "File")

    def background(self, *command):
        """Execute Command without opening a-Shell. Only simple commands such as
        cat, ls, rm and mkdir work this way; Python needs `terminal`."""
        return self.add(f"{ASHELL_BUNDLE}.ExecuteCommandIntent", {
            "command": text(*command),
            "openWindow": "close",
            "keepGoing": True,
            "ShowWhenRun": False,
        }, "Result")

    def terminal(self, *command):
        """Run commands in the a-Shell window, then come back to Shortcuts.

        a-Shell runs every line in order, even after a failed one, so the final
        `clear` and `open shortcuts://` always run: the next visit starts with an
        empty terminal and the user lands back in Shortcuts."""
        self.add(f"{ASHELL_BUNDLE}.ExecuteCommandIntent", {
            "command": text("rm -f swdlt-state/result.txt\n", *command, "\nclear\nopen shortcuts://"),
            "openWindow": "open",
            "keepGoing": True,
            "ShowWhenRun": False,
        })
        self.wait_to_return()

    def read_state(self, name):
        """Contents of swdlt-state/<name>, empty if the file doesn't exist yet."""
        path = f"swdlt-state/{name}"
        return self.background(f"mkdir -p swdlt-state\ntouch {path}\ncat {path}")


# ---- the shortcut -----------------------------------------------------------

def build_actions():
    b = Builder()

    b.comment(
        f"{SHORTCUT_NAME} {SHORTCUT_VERSION}\n"
        "Share a video link to this shortcut to download it with yt-dlp in a-Shell mini.\n"
        "Run it on its own for the yt-dlp menu (update, roll back, uninstall)."
    )

    # The helper script is written on every run so it always matches this shortcut.
    script = b.text(HELPER.read_text())
    b.put_file(b.set_name(script, "swdlt.py"))

    version = b.read_state("version.txt")
    has_version = b.match_text(version, r"\d")
    installed = b.if_(has_version, HAS_ANY_VALUE)
    b.set_variable("installed", version)
    b.otherwise(installed)
    b.set_variable("installed", b.text("not installed"))
    b.end_if(installed)

    shared = b.if_(SHORTCUT_INPUT, HAS_ANY_VALUE)
    first_url = b.first_item(b.get_urls(SHORTCUT_INPUT))
    b.set_variable("url", first_url)
    b.otherwise(shared)

    main_items = [
        "Download a link…",
        "Version info",
        "Update yt-dlp",
        "Roll back yt-dlp",
        "Uninstall yt-dlp",
        "Delete downloaded videos",
    ]
    main = b.menu(text("yt-dlp: ", Var("installed")), main_items)

    b.case(main, "Download a link…")
    b.set_variable("url", b.ask_url("Video link"))

    b.case(main, "Version info")
    history = b.read_state("history.txt")
    b.alert(
        SHORTCUT_NAME,
        "yt-dlp: ", Var("installed"),
        f"\nShortcut: {SHORTCUT_VERSION}\n\nInstalled so far (oldest first):\n", history,
    )
    b.stop()

    b.case(main, "Update yt-dlp")
    b.terminal(f"{PIP} -U {PACKAGES}\npython3 swdlt.py record")
    b.alert("Update yt-dlp", b.read_state("result.txt"))
    b.stop()

    b.case(main, "Roll back yt-dlp")
    earlier = b.read_state("rollback.txt")
    has_earlier = b.match_text(earlier, r"\d")
    nothing = b.if_(has_earlier, HAS_NO_VALUE)
    b.alert("Roll back yt-dlp", "No earlier yt-dlp version has been installed by this shortcut.")
    b.stop()
    b.end_if(nothing)
    chosen = b.choose_from_list(b.split_lines(earlier), "Roll back yt-dlp to")
    b.terminal(f"{PIP} yt-dlp==", chosen, "\npython3 swdlt.py record")
    b.alert("Roll back yt-dlp", b.read_state("result.txt"))
    b.stop()

    b.case(main, "Uninstall yt-dlp")
    confirm = b.menu("Uninstall yt-dlp and its plugins? Version history is kept for Roll back.", ["Uninstall", "Cancel"])
    b.case(confirm, "Uninstall")
    b.terminal(f"pip uninstall -y {PACKAGES}\npython3 swdlt.py record")
    b.alert("Uninstall yt-dlp", b.read_state("result.txt"))
    b.case(confirm, "Cancel")
    b.end_menu(confirm)
    b.stop()

    b.case(main, "Delete downloaded videos")
    b.background("rm -rf swdlt-downloads")
    b.alert(SHORTCUT_NAME, "Downloaded videos deleted.")
    b.stop()

    b.end_menu(main)
    b.end_if(shared)

    url = Var("url")
    no_url = b.if_(url, HAS_NO_VALUE)
    b.alert(SHORTCUT_NAME, "No link found in what was shared.")
    b.stop()
    b.end_if(no_url)

    is_youtube = b.match_text(url, r"youtube\.com|youtu\.be")
    youtube = b.if_(is_youtube, HAS_ANY_VALUE)
    part = b.menu("Download", ["Whole video", "Part of it…"])
    b.case(part, "Whole video")
    b.case(part, "Part of it…")
    b.set_variable("range", b.ask_text(
        "Time range (start-end), e.g. 1:30-2:45. Leave the end empty to keep the rest: 1:30-",
        "0:00-",
    ))
    b.end_menu(part)
    b.end_if(youtube)

    # First run: install yt-dlp in the same a-Shell visit as the download.
    missing = b.if_(has_version, HAS_NO_VALUE)
    b.set_variable("install", b.text(f"{PIP} {PACKAGES}\npython3 swdlt.py record\n"))
    b.end_if(missing)

    b.terminal(Var("install"), 'python3 swdlt.py download "', url, '" "', Var("range"), '"')
    result = b.read_state("result.txt")
    failed = b.if_(result, DOES_NOT_CONTAIN, f"{DOWNLOAD_DIR}/")
    b.alert("Download failed", result)
    b.stop()
    b.end_if(failed)

    b.quick_look(b.get_file(result))
    # Quick Look waits until the preview is closed; anything worth keeping has
    # been saved from its share button by then.
    b.background(f"rm -rf {DOWNLOAD_DIR}")
    return b.actions


def build_plist():
    return {
        "WFWorkflowActions": build_actions(),
        "WFWorkflowClientVersion": "3612.0.1.2",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowHasShortcutInputVariables": True,
        "WFWorkflowIcon": {"WFWorkflowIconGlyphNumber": 61458, "WFWorkflowIconStartColor": 4282601983},
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": [
            "WFURLContentItem",
            "WFSafariWebPageContentItem",
            "WFStringContentItem",
        ],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": ["ActionExtension"],
        "WFQuickActionSurfaces": [],
    }


def main():
    UNSIGNED.parent.mkdir(exist_ok=True)
    SIGNED.parent.mkdir(exist_ok=True)
    with open(UNSIGNED, "wb") as f:
        plistlib.dump(build_plist(), f, fmt=plistlib.FMT_BINARY)
    print(f"wrote {UNSIGNED.relative_to(ROOT)}")
    result = subprocess.run(
        ["shortcuts", "sign", "--mode", "anyone", "--input", str(UNSIGNED), "--output", str(SIGNED)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        sys.exit(f"shortcuts sign failed:\n{result.stdout}{result.stderr}")
    print(f"signed {SIGNED.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
