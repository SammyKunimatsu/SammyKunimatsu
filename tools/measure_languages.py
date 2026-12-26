#!/usr/bin/env python3
"""Mede o peso de cada linguagem no codigo escrito por voce e grava tools/languages.json.

    python tools/measure_languages.py && python tools/build.py langs

Soma o tamanho dos arquivos de codigo de todos os seus repositorios (publicos e privados,
sem forks), pulando dependencias, compilados e arquivos gerados. Precisa do `gh` logado na
sua conta: o token do GitHub Actions nao enxerga os privados, por isso roda na sua maquina.
O JSON guarda so os totais por linguagem, sem nome de repositorio nenhum.
"""
import collections
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path, PurePosixPath

LOGIN = "SammyKunimatsu"
TOP = 5  # linguagens com barra propria; o resto vira "Outras"
OUT = Path(__file__).resolve().parent / "languages.json"

EXT = {
    ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".cs": "C#", ".py": "Python", ".lua": "Lua", ".luau": "Lua", ".java": "Java",
    ".dart": "Dart", ".kt": "Kotlin", ".hlsl": "shaders", ".shader": "shaders", ".compute": "shaders",
    ".cginc": "shaders", ".cpp": "C++", ".cc": "C++", ".h": "C++", ".hpp": "C++", ".rs": "Rust", ".sql": "SQL",
}
SKIP = re.compile(
    r"(^|/)(node_modules|dist|build|out|release|vendor|third[_-]?party|\.next|coverage|generated|__pycache__"
    r"|Plugins|TextMesh Pro|Samples|\.claude|\.agents|skills)(/|$)|\.min\.|\.d\.ts$|lock\.", re.I)


def gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")


def measure(repo):
    res = gh("api", f"repos/{LOGIN}/{repo}/git/trees/HEAD?recursive=1")
    sizes = collections.Counter()
    if res.returncode:  # repositorio vazio
        return sizes
    for e in json.loads(res.stdout)["tree"]:
        lang = EXT.get(PurePosixPath(e["path"]).suffix.lower())
        if e["type"] == "blob" and lang and not SKIP.search(e["path"]):
            sizes[lang] += e["size"]
    return sizes


def main():
    listing = gh("repo", "list", LOGIN, "--source", "--limit", "200", "--json", "name")
    repos = [r["name"] for r in json.loads(listing.stdout) if r["name"] != LOGIN]
    total = collections.Counter()
    with ThreadPoolExecutor(8) as pool:
        for sizes in pool.map(measure, repos):
            total.update(sizes)
    everything = sum(total.values())
    top = [(name, round(100 * size / everything)) for name, size in total.most_common(TOP)]
    rest = [name for name, _ in total.most_common()[TOP:TOP + 5]]
    rows = [list(r) for r in top] + [["Outras", 100 - sum(p for _, p in top)]]
    OUT.write_text(json.dumps({"medido_em": date.today().strftime("%Y-%m"), "linguagens": rows, "outras": rest},
                              ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(repos)} repositorios, {everything / 1024:.0f} KB de codigo")
    print(OUT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
