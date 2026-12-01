"""Create an Ask Daybook shortcut template. Signing is opt-in and requires macOS."""
import argparse
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4


def workflow():
    def action(name, **parameters):
        return {"WFWorkflowActionIdentifier": "is.workflow.actions." + name,
                "WFWorkflowActionParameters": parameters}

    def token(text, attachments=None):
        value = {"string": text}
        if attachments:
            value["attachmentsByRange"] = attachments
        return {"WFSerializationType": "WFTextTokenString", "Value": value}

    def item(key, value):
        return {"WFItemType": 0, "WFKey": token(key), "WFValue": value}

    def output(uid, name):
        return {"Type": "ActionOutput", "OutputUUID": uid, "OutputName": name}

    def variable(uid, name):
        return {"WFSerializationType": "WFTextTokenAttachment", "Value": output(uid, name)}

    speech, response, spoken = [str(uuid4()).upper() for _ in range(3)]
    dictated = token("\ufffc", {"{0, 1}": output(speech, "Dictated Text")})
    body = {"WFSerializationType": "WFDictionaryFieldValue", "Value": {
        "WFDictionaryFieldValueItems": [item("text", dictated), item("session_id", token("main"))]}}
    return {
        "WFWorkflowTypes": ["WatchKit"], "WFWorkflowHasShortcutInputVariables": False,
        "WFWorkflowInputContentItemClasses": [], "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 463140863, "WFWorkflowIconGlyphNumber": 59511},
        "WFWorkflowActions": [
            action("dictatetext", UUID=speech),
            action("downloadurl", UUID=response, WFURL="https://daybook.invalid/api/agent/voice",
                   WFHTTPMethod="POST", WFHTTPBodyType="JSON", WFJSONValues=body),
            action("getvalueforkey", UUID=spoken, WFGetDictionaryValueType="Value", WFDictionaryKey="spoken",
                   WFInput=variable(response, "Contents of URL")),
            action("speaktext", WFText=variable(spoken, "Dictionary Value")),
        ]
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sign", action="store_true", help="Use Apple's shortcuts sign command on this Mac.")
    parser.add_argument("--output", type=Path, help="Destination for the new .shortcut file.")
    args = parser.parse_args()
    output = args.output or Path("Ask Daybook.shortcut" if args.sign else "Ask Daybook unsigned.shortcut")
    if output.exists():
        parser.error("Destination already exists. Choose a new --output path.")
    unsigned = plistlib.dumps(workflow(), fmt=plistlib.FMT_BINARY)
    if args.sign:
        if platform.system() != "Darwin" or not shutil.which("shortcuts"):
            parser.error("Signing requires the Shortcuts command on macOS.")
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "template.shortcut"
            src.write_bytes(unsigned)
            subprocess.run(["shortcuts", "sign", "--mode", "anyone", "--input", str(src),
                            "--output", str(output.resolve())], check=True)
    else:
        with output.open("xb") as f:
            f.write(unsigned)
    print(output.resolve())


if __name__ == "__main__":
    main()
