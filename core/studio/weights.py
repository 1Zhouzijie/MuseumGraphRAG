"""Pinned Qwen3-VL weights, verified before inference."""
from . import RUNTIME
from advanced.setup import filehash
import sys, subprocess, concurrent.futures
REPO='Qwen/Qwen3-VL-4B-Instruct-GGUF'
REV='1cd86afb9a95c410a6038ab3b40d8b578c892266'
WEIGHTS={
 'Qwen3VL-4B-Instruct-Q4_K_M.gguf':(2497281664,'66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a'),
 'mmproj-Qwen3VL-4B-Instruct-F16.gguf':(836180256,'256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331')
}
def check(name,download=False):
    f=RUNTIME/name
    size,sha=WEIGHTS[name]
    if not f.exists() and download:
        f.parent.mkdir(exist_ok=True,parents=True)
        dst=f.with_suffix('.partial')
        if not dst.exists() or dst.stat().st_size<size:
            subprocess.run(['curl','-fsSL','--proto','=https','--proto-redir','=https','-C','-','--retry','4','--retry-delay','5','--connect-timeout','20','--speed-time','90','--speed-limit','100','--max-time','3600','-o',str(dst),f'https://huggingface.co/{REPO}/resolve/{REV}/{name}'],check=True)
        if dst.stat().st_size!=size or filehash(dst)!=sha:raise ValueError('视觉模型文件校验失败 '+name)
        dst.replace(f)
    if not f.is_file() or f.stat().st_size!=size or filehash(f)!=sha:raise ValueError('视觉模型未就绪 '+name)
    return f
if __name__=='__main__':
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        for path in pool.map(lambda n: check(n,'--download' in sys.argv),WEIGHTS):
            print('已核验',path.name,flush=True)
