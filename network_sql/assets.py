"""Download pinned, checksum-verified optional assets only on explicit request."""
import argparse
from hashlib import sha256
from pathlib import Path
import tempfile
from urllib.request import urlopen

DATA = Path("data")
MODEL = "https://huggingface.co/minishlab/potion-base-8M/resolve/bf8b056651a2c21b8d2565580b8569da283cab23/"
ASSETS = {
    "embeddings/config.json": (MODEL + "config.json", "2a6ac0e9aaa356a68a5688070db78fc3a464fefe85d2f06a1905ce3718687553"),
    "embeddings/tokenizer.json": (MODEL + "tokenizer.json", "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50"),
    "embeddings/model.safetensors": (MODEL + "model.safetensors", "f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2"),
    "spider/schema.json": ("https://raw.githubusercontent.com/taoyds/spider/b7b5b8c890cd30e35427348bb9eb8c6d1350ca7c/evaluation_examples/examples/tables.json",
                           "61bb20aa401f03164e2d7f3b16509b7b5f79cc9c943ca7bd159046df1159e2ed"),
    "spider/validation.parquet": ("https://huggingface.co/datasets/xlangai/spider/resolve/0c350918f3f29ec754f1181c65cdce76cd6c133c/spider/validation-00000-of-00001.parquet",
                                  "c3e2a46303899a2d4afe3f6a3a62e59f8d589f241b3cbfb52356479b1f054888"),
}


def fetch(group):
    for name, (url, digest) in ASSETS.items():
        if not name.startswith(group + "/"):
            continue
        dest = DATA / name
        if dest.is_file() and sha256(dest.read_bytes()).hexdigest() == digest:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            intermediate = Path(tmp) / "asset"
            with urlopen(url, timeout=60) as response:
                content = response.read(40_000_000)
            if sha256(content).hexdigest() != digest:
                raise ValueError(f"Unexpected checksum for {name}. The file was not installed.")
            intermediate.write_bytes(content)
            intermediate.replace(dest)
    print(f"Verified {group} in {DATA / group}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("groups", nargs="+", choices=("embeddings", "spider"))
    for group in parser.parse_args().groups:
        fetch(group)
