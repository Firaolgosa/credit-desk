"""Start the desk: python run.py   (settings come from .env; run one copy at a time)"""
import asyncio, logging, os, pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent
os.chdir(ROOT)
for line in open(".env") if os.path.exists(".env") else []:
    if "=" in line and not line.startswith("#"):
        k, v = line.strip().split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"'))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
missing = [k for k in ("SIMHOURS_RELAY_URL", "SIMHOURS_RELAY_KEY", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL") if not os.environ.get(k)]
if missing:
    sys.exit("empty in .env: " + ", ".join(missing))
if sys.platform == "darwin" and shutil.which("caffeinate"):
    subprocess.Popen(["caffeinate", "-ims", "-w", str(os.getpid())])   # an asleep Mac answers nothing

from desk.operator import Desk
from desk.relay import Relay


async def main():
    desk = Desk(ROOT)
    desk.resume()
    await Relay(desk, os.environ["SIMHOURS_RELAY_URL"], os.environ["SIMHOURS_RELAY_KEY"]).run_forever()

asyncio.run(main())
