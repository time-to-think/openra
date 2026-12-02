"""Run the built engine and two synthetic models against the official RA assets."""

import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen
from zipfile import ZipFile

from .test_weights import set_tensor, submission


DOWNLOADS = Path("mods/ra-content/installer/downloads.yaml")
MAX_PACKAGE_BYTES = 32 * 1024 * 1024


def fetch(url, limit):
    if urlsplit(url).scheme != "https":
        raise ValueError(f"Expected an HTTPS download: {url}")
    with urlopen(url, timeout=15) as response:
        if urlsplit(response.url).scheme != "https":
            raise ValueError(f"Insecure redirect for {url}")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Download exceeds the size limit: {url}")
    return data


def install_assets(support):
    package = DOWNLOADS.read_text(encoding="utf-8").split("\n\n", 1)[0]
    digest = re.search(r"(?m)^\tSHA1: ([0-9a-f]{40})$", package)[1]
    mirrors = re.search(r"(?m)^\tMirrorList: (https://\S+)$", package)[1]
    errors = []
    for url in fetch(mirrors, 16 * 1024).decode("utf-8").splitlines():
        url = url.strip()
        if not url:
            continue
        try:
            data = fetch(url, MAX_PACKAGE_BYTES)
            if hashlib.sha1(data).hexdigest() != digest:
                raise ValueError("SHA1 does not match the OpenRA quick-install manifest")
        except (OSError, ValueError) as exc:
            errors.append(f"{url}: {exc}")
            continue
        break
    else:
        raise RuntimeError("No verified Red Alert quick-install package was available\n" + "\n".join(errors))

    entries = re.findall(r"(?m)^\t\t\^SupportDir\|(Content/ra/v2/[^:]+): (\S+)$", package)
    if not entries:
        raise ValueError("No Red Alert quick-install files in the engine manifest")
    with ZipFile(io.BytesIO(data)) as archive:
        for target, member in entries:
            path = support / target
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, path.open("wb") as destination:
                shutil.copyfileobj(source, destination)
    return support / "Content" / "ra"


def smoke(directory):
    content = install_assets(directory)
    models = {}
    for name, postcontact, bias in (("A", False, 1.0), ("B", True, -1.0)):
        model = submission(postcontact)
        set_tensor(model, "macro.actor.bias", [bias] + [0] * 9)
        path = directory / f"{name}.oramdl"
        data = json.dumps(model).encode("utf-8")
        path.write_bytes(data)
        models[name] = (path.name, hashlib.sha256(data).hexdigest(), model["architecture"])

    map_name = "economy-league-basin-fog"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "model_arena", str(directory / "A.oramdl"), str(directory / "B.oramdl"),
         "--headless", "--seed", "9", "--swap-sides", "--map", map_name, "--content", str(content)],
        check=True, stdout=subprocess.PIPE, encoding="utf-8",
    )
    print(result.stdout, end="")
    legs = [json.loads(line) for line in result.stdout.splitlines()]
    if len(legs) != 2:
        raise ValueError("Expected two complete arena matches")
    for number, (leg, seats) in enumerate(zip(legs, ("AB", "BA")), start=1):
        if (leg["leg"] != number or leg["seed"] != 9 or leg["mapName"] != map_name
                or not 16 < leg["worldTicks"] <= 9600 or leg["endReason"] not in ("timeout", "gameover")
                or type(leg["syncHash"]) is not int):
            raise ValueError(f"Invalid arena result for leg {number}: {leg}")
        players = {player["slot"]: player for player in leg["players"]}
        for i, name in enumerate(seats):
            player = players[f"Multi{i}"]
            if (player["submission"] != name or player["botType"] != "external"
                    or player["result"] not in ("win", "loss", "draw")
                    or (player["filename"], player["sha256"], player["architecture"]) != models[name]):
                raise ValueError(f"Invalid arena player in leg {number}: {player}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="openra-arena-smoke-") as directory:
        smoke(Path(directory))
