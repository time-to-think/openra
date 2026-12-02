"""Run the built engine and two synthetic models against the official RA assets."""

import argparse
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


def write_legacy(path, postcontact, bias):
    model = submission(postcontact)
    set_tensor(model, "macro.actor.bias", [bias] + [0] * 9)
    path.write_text(json.dumps(model), encoding="utf-8")
    return model["architecture"]


def write_onnx(path):
    from onnx import TensorProto, helper

    def tensor(name, dimensions, values):
        return helper.make_tensor(name, TensorProto.FLOAT, dimensions, values)

    def info(name, width):
        return helper.make_tensor_value_info(name, TensorProto.FLOAT, [1, width])

    architecture = "ra-g8-v1"
    inputs, outputs, parameters, nodes = [], [], [], []
    for head, width, actions in (
        ("macro", 31, 10), ("tactics", 72, 3), ("factory", 69, 2), ("terrain", 69, 3), ("fog", 70, 3),
    ):
        obs, logits = f"{head}_obs", f"{head}_logits"
        inputs.append(info(obs, width))
        outputs.append(info(logits, actions))
        features = obs
        if head == "macro":
            outputs.append(info("macro_embedding", 64))
            parameters.append(tensor("embedding_weights", [width, 64], [0.125] + [0.0] * (width * 64 - 1)))
            nodes.extend((
                helper.make_node("MatMul", [obs, "embedding_weights"], ["embedding_linear"]),
                helper.make_node("Relu", ["embedding_linear"], ["macro_embedding"]),
            ))
            features, width = "macro_embedding", 64
        weights, bias, scores = f"{head}_weights", f"{head}_bias", f"{head}_scores"
        parameters.extend((
            tensor(weights, [width, actions], [0.25] + [0.0] * (width * actions - 1)),
            tensor(bias, [1, actions], [1.0] + [0.0] * (actions - 1)),
        ))
        nodes.extend((
            helper.make_node("MatMul", [features, weights], [scores]),
            helper.make_node("Add", [scores, bias], [logits]),
        ))
    graph = helper.make_graph(nodes, "arena-smoke", inputs, outputs, parameters)
    model = helper.make_model(graph, ir_version=8, opset_imports=[helper.make_opsetid("", 17)])
    helper.set_model_props(model, {"openra.format_version": "1", "openra.architecture": architecture})
    path.write_bytes(model.SerializeToString())
    return architecture


def smoke(directory, use_onnx):
    content = install_assets(directory)
    first = directory / ("A.onnx" if use_onnx else "A.oramdl")
    second = directory / "B.oramdl"
    first_arch = write_onnx(first) if use_onnx else write_legacy(first, False, 1.0)
    second_arch = write_legacy(second, True, -1.0)
    models = {
        name: (path.name, hashlib.sha256(path.read_bytes()).hexdigest(), architecture)
        for name, path, architecture in (("A", first, first_arch), ("B", second, second_arch))
    }

    map_name = "economy-league-basin-fog"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "model_arena", str(first), str(second),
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--onnx", action="store_true", help="use a synthetic ONNX graph in the first seat")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="openra-arena-smoke-") as directory:
        smoke(Path(directory), args.onnx)
