"""Online CSV import, restricted to an empty graph in the bound Compose container."""
import os
import subprocess
from deploy.settings import container, HOST, PORT, IMAGE
from .verify_persistent import GRAPH

def graph_counts(query):
    counts = []
    for cypher in ("MATCH (n) RETURN count(n)", "MATCH ()-[r]->() RETURN count(r)"):
        rows = query(cypher)
        if len(rows) != 1 or len(rows[0]) != 1 or type(rows[0][0]) is not int:
            raise ValueError("TuGraph 全图计数格式异常")
        counts.append(rows[0][0])
    return tuple(counts)


def import_files(directory, password, graph=GRAPH):
    instance = container()
    # Pass the secret through stdin. Neither Docker's command metadata nor the
    # host's process arguments contain it. The importer receives its normal -p flag.
    command = [
        "docker", "run", "--rm", "-i", "--pull=never", "--platform", "linux/amd64",
        "--network", "container:" + instance,
        "--mount", f"type=bind,source={directory},target=/input,readonly",
        "--workdir", "/input", "--entrypoint", "/bin/bash", IMAGE,
        "-c", """IFS= read -r -d '' password || exit 1
exec lgraph_import "$@" -p "$password" """, "import-catalogue",
        "--online", "true", "-r", "http://127.0.0.1:7070", "-g", graph,
        "-u", "admin", "-c", "files.json", "--continue_on_error", "false",
    ]
    safe_env = {k:v for k,v in os.environ.items() if k not in ("TUGRAPH_PASSWORD","DEEPSEEK_API_KEY","MUSEUM_INITIAL_PASSWORD")}
    result = subprocess.run(command, env=safe_env, input=password.encode("utf-8") + b"\0",
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError(f"lgraph_import 退出码 {result.returncode}，请核查命名图当前状态")


