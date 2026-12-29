"""Install a checksummed Apple Silicon build under the ignored project cache."""
from . import RUNTIME
from advanced.setup import filehash
import sys,subprocess,tarfile
BUILD='b13726'
HASH='51f936d10509efdfce0ceb6f438037e240de186cd1c598c8df38e20519866bef'
URL=f'https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/llama-{BUILD}-bin-macos-arm64.tar.gz'
BIN=RUNTIME/('llama-'+BUILD)
def install():
    f=RUNTIME/'macos-arm64.tar.gz'
    RUNTIME.mkdir(exist_ok=True,parents=True)
    if not f.is_file() or filehash(f)!=HASH:
        subprocess.run(['curl','-fLsS','--proto','=https','--proto-redir','=https','--connect-timeout','20','--retry','4','--max-time','1200','-o',str(f),URL],check=True)
    if filehash(f)!=HASH:raise ValueError('llama.cpp 安装包哈希不匹配')
    with tarfile.open(f) as t:
        for m in t:
            if not (RUNTIME/m.name).resolve().is_relative_to(RUNTIME):raise ValueError('压缩包路径越界')
    BIN.mkdir(exist_ok=True)
    subprocess.run(['tar','-xzf',str(f),'-C',str(BIN),'--strip-components','1'],check=True)
    print('Installed llama.cpp', BUILD)
if __name__=='__main__':install()
