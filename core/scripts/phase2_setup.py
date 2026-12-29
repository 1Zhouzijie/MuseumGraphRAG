"""Install only the two local runtime wheels and verified E5 weights under .runtime/."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/".runtime"
REV="761b726dd34fb83930e26aab4e9ac3899aa1fa78"
MODEL="Xenova/multilingual-e5-small"
FILES={"onnx/model_quantized.onnx":"f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
       "tokenizer.json":"0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"}
PATH=CACHE/"e5"

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(2**20),b""):h.update(chunk)
    return h.hexdigest()

def verify(download=False):
    for name,value in FILES.items():
        path=PATH/Path(name).name
        if path.exists() and digest(path)==value:continue
        if not download:raise ValueError("缺少权重或指纹不符，请运行 python3 manage.py assets")
        PATH.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=PATH) as temp:
            dest=Path(temp)/path.name
            url=f"https://huggingface.co/{MODEL}/resolve/{REV}/{name}"
            print("下载并核对",name,flush=True)
            subprocess.run(["curl","--proto","=https","--proto-redir","=https","--fail","--location",
                            "--silent","--show-error","--retry","3","--max-time","300",url,"-o",str(dest)],check=True)
            if digest(dest)!=value:raise ValueError("下载文件与仓库指纹不一致")
            dest.replace(path)

