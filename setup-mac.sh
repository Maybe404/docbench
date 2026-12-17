#!/bin/bash
set -euo pipefail
url=https://github.com/Maybe404/docbench.git
dest="$HOME/code/github.com/Maybe404/docbench"
archive="${1:-$HOME/Downloads/DocBench-1.0-full.zip}"
case "$archive" in /*) ;; *) archive="$PWD/$archive";; esac
if [ -d "$dest/.git" ] || [ -f "$dest/.git" ]; then
  cd "$dest"
  case "$(git remote get-url origin)" in
    https://github.com/Maybe404/docbench|https://github.com/Maybe404/docbench.git|git@github.com:Maybe404/docbench.git) ;;
    *) echo '目标目录 origin 与 Maybe404/docbench 不一致，已停止。'; exit 1;;
  esac
  if [ "$(git branch --show-current)" != main ] || [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo '请先保存本地修改并切到 main。'; exit 1
  fi
  git pull --ff-only origin main
else
  mkdir -p "$(dirname "$dest")"
  git clone --branch main "$url" "$dest"
  cd "$dest"
fi
if [ ! -f "$archive" ]; then echo "请下载完整包至 $archive 后重试，或用第一个参数指定 ZIP。"; exit 1; fi
python3 tools/import_release.py "$archive"
echo "已安装到 $dest/datasets 。启动工作台请运行 cd \"$dest\" && sh start.sh"
