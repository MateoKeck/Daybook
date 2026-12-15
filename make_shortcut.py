"""Create an Ask Daybook shortcut template. Signing is opt-in and requires macOS."""
import argparse
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4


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


def workflow(*, kitchen=False):
    speech, response, spoken = [str(uuid4()).upper() for _ in range(3)]
    dictated = token("\ufffc", {"{0, 1}": output(speech, "Dictated Text")})
    request_text = token("What is the weather and the news?") if kitchen else dictated
    body = {"WFSerializationType": "WFDictionaryFieldValue", "Value": {
        "WFDictionaryFieldValueItems": [item("text", request_text), item("session_id", token("main"))]}}
    return {
        "WFWorkflowTypes": ["WatchKit"], "WFWorkflowHasShortcutInputVariables": False,
        "WFWorkflowInputContentItemClasses": [], "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 463140863, "WFWorkflowIconGlyphNumber": 59511},
        "WFWorkflowActions": [
            *([] if kitchen else [action("dictatetext", UUID=speech)]),
            action("downloadurl", UUID=response, WFURL="https://daybook.invalid/api/agent/voice",
                   WFHTTPMethod="POST", WFHTTPBodyType="JSON", WFJSONValues=body),
            action("getvalueforkey", UUID=spoken, WFGetDictionaryValueType="Value", WFDictionaryKey="spoken",
                   WFInput=variable(response, "Contents of URL")),
            action("speaktext", WFText=variable(spoken, "Dictionary Value")),
        ]
    }


def share_workflow():
    """A single Share Sheet entry, with explicit text/file conversion."""
    def uid():
        return str(uuid4()).upper()

    def attached(source):
        return token("\ufffc", {"{0, 1}": source})

    def branch(kind, source, instruction_id, endpoint_id):
        response, lookup = uid(), uid()
        fields = [item("instruction", attached(output(instruction_id, "Provided Input"))),
                  item(kind, attached(source))]
        values = {"WFSerializationType":"WFDictionaryFieldValue", "Value":{"WFDictionaryFieldValueItems":fields}}
        return [action("downloadurl", UUID=response, WFURL=attached(output(endpoint_id,"URL")),
                       WFHTTPMethod="POST", WFHTTPBodyType="JSON", WFJSONValues=values),
                action("getvalueforkey", UUID=lookup, WFDictionaryKey="spoken", WFGetDictionaryValueType="Value",
                       WFInput=variable(response,"Contents of URL")),
                action("showresult", Text=attached(output(lookup,"Dictionary Value")))]

    group, instruction, encoded, text, endpoint = uid(), uid(), uid(), uid(), uid()
    source = {"WFSerializationType":"WFTextTokenAttachment", "Value":{"Type":"ExtensionInput"}}
    names = ["Text or link", "Screenshot or PDF"]
    menu = "choosefrommenu"
    actions = [action("url", UUID=endpoint, WFURLActionURL="https://daybook.invalid/api/agent/share"),
               action("ask", UUID=instruction, WFAskActionPrompt="What should Jarvis do with this?", WFInputType="Text"),
               action(menu, GroupingIdentifier=group, WFControlFlowMode=0, WFMenuPrompt="What are you sharing?", WFMenuItems=names),
               action(menu, GroupingIdentifier=group, WFControlFlowMode=1, WFMenuItemTitle=names[0]),
               action("gettext", UUID=text, WFTextActionText=attached({"Type":"ExtensionInput"}))]
    actions += branch("text",output(text,"Text"),instruction,endpoint)
    actions += [action(menu, GroupingIdentifier=group, WFControlFlowMode=1, WFMenuItemTitle=names[1]),
                action("base64encode", UUID=encoded, WFInput=source, WFEncodeMode="Encode", WFBase64LineBreakMode="None")]
    actions += branch("file_base64",output(encoded,"Base64 Encoded"),instruction,endpoint)
    actions.append(action(menu, GroupingIdentifier=group, WFControlFlowMode=2))
    return {"WFWorkflowTypes":["ActionExtension"], "WFWorkflowHasShortcutInputVariables":True,
            "WFWorkflowInputContentItemClasses":["WFStringContentItem","WFURLContentItem","WFSafariWebPageContentItem",
                                                "WFImageContentItem","WFPDFContentItem"],
            "WFWorkflowOutputContentItemClasses":[], "WFWorkflowActions":actions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    style = parser.add_mutually_exclusive_group()
    style.add_argument("--kitchen", action="store_true", help="Generate a single-phrase weather and news shortcut without dictation.")
    style.add_argument("--share", action="store_true", help="Generate the Share to Jarvis Share Sheet shortcut.")
    parser.add_argument("--sign", action="store_true", help="Use Apple's shortcuts sign command on this Mac.")
    parser.add_argument("--output", type=Path, help="Destination for the new .shortcut file.")
    args = parser.parse_args()
    name = "Share to Jarvis" if args.share else "Kitchen Brief" if args.kitchen else "Ask Daybook"
    output = args.output or Path(name + (".shortcut" if args.sign else " unsigned.shortcut"))
    if output.exists():
        parser.error("Destination already exists. Choose a new --output path.")
    unsigned = plistlib.dumps(share_workflow() if args.share else workflow(kitchen=args.kitchen), fmt=plistlib.FMT_BINARY)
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
