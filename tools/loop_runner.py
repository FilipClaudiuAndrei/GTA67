import os
import tempfile
import subprocess
import sys
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo / "tools"))
import tournament

build = tournament.build_go_bot
def build_windows(bot_dir, output):
    return build(bot_dir, temp / (output.name + ".exe"))

class HiddenProcess(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        if os.name == "nt":
            kwargs.pop("start_new_session", None)
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        super().__init__(*args, **kwargs)

if os.name == "nt":
    tournament.build_go_bot = build_windows
tournament.subprocess.Popen = HiddenProcess
os.environ["JAVA_TOOL_OPTIONS"] = "-Xmx384m -XX:ActiveProcessorCount=2 -Dlogging.level.root=WARN"
with tempfile.TemporaryDirectory() as temp_dir:
    temp = Path(temp_dir)
    raise SystemExit(tournament.main())
