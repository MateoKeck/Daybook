"""Manage Daybook as a per-user background service on a Mac."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys

LABEL = "org.daybook.personal-assistant"
LAUNCHCTL = "/bin/launchctl"


def config_path():
    return Path.home()/".config"/"daybook"/"service.json"


def settings(path):
    try:
        fd = os.open(path,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd,"rb") as stream:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode & 0o077:
            raise ValueError("The settings file must be yours and private. Use chmod 600 on service.json.")
        raw=stream.read(65537)
    if len(raw)>65536:
        raise ValueError("Keep service.json under 64 KiB.")
    data=json.loads(raw)
    if not isinstance(data,dict) or not all(re.fullmatch(r"DAYBOOK_[A-Z0-9_]+",k) and isinstance(v,str) and "\0" not in v for k,v in data.items()):
        raise ValueError("Use a JSON object of DAYBOOK_ settings with text values.")
    return data


def plist():
    script=Path(__file__).resolve()
    return plistlib.dumps({"Label":LABEL,"ProgramArguments":[sys.executable,str(script),"run"],
                          "WorkingDirectory":str(script.parent),"RunAtLoad":True,"KeepAlive":True,
                          "ThrottleInterval":15,"ProcessType":"Background"})


def launch(args, *, check=True, silent=False):
    return subprocess.run([LAUNCHCTL,*args],check=check,
                          stdout=subprocess.DEVNULL if silent else None,stderr=subprocess.DEVNULL if silent else None)


def manage(command):
    domain=f"gui/{os.getuid()}"
    service=domain+"/"+LABEL
    path=Path.home()/"Library"/"LaunchAgents"/(LABEL+".plist")
    if command=="status":
        result = launch(["print",service],check=False,silent=True)
        print("Daybook is registered for this login. Open http://localhost:8765 to check the server."
              if result.returncode==0 else "Daybook is not registered for this login.")
        return result.returncode
    if command=="run":
        env=os.environ.copy()
        env.update(settings(config_path()))
        os.execve(sys.executable,[sys.executable,str(Path(__file__).resolve().with_name("server.py"))],env)
    if command=="install":
        settings(config_path())
        content=plist()
        path.parent.mkdir(parents=True,exist_ok=True)
        try:
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        except FileExistsError:
            if path.is_symlink() or not path.is_file() or path.read_bytes()!=content:
                raise ValueError("An existing launch agent differs. Check its location before installing.")
        else:
            with os.fdopen(fd,"wb") as out:
                out.write(content)
        if launch(["print",service],check=False,silent=True).returncode==0:
            launch(["kickstart","-k",service])
        else:
            launch(["bootstrap",domain,str(path)])
        print("Daybook is registered for this Mac login. Check the server with python3 mac_startup.py status.")
        return 0
    if command=="uninstall":
        if not path.is_file() or path.is_symlink() or path.read_bytes()!=plist():
            raise ValueError("A matching Daybook service file was not found.")
        if launch(["print",service],check=False,silent=True).returncode==0:
            launch(["bootout",service])
        path.unlink()
        print("Removed the Daybook login service. Your workspace and settings are still on this Mac.")
        return 0
    raise ValueError("Unknown service command.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["install","status","uninstall","run"])
    args=parser.parse_args()
    if sys.platform!="darwin":
        parser.error("Run this command in your logged-in Mac account.")
    try:
        return manage(args.command)
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        parser.exit(1,f"Daybook service: {exc}\n")


if __name__=="__main__":
    raise SystemExit(main())
