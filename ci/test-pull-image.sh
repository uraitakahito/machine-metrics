#!/usr/bin/env bash
# ci/pull-image.sh の試験。偽の docker を PATH の頭に置き、写しへ替わる道を見る（網にも本物の docker にも触らない）。
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/bin"
# 偽の docker: `docker pull <ref>` の ref が $FAIL_PREFIXES（空白で区切る）のどれかで始まれば落ち、ほかは取れる。打たれた ref を calls に書く。
cat >"$work/bin/docker" <<'FAKE'
#!/usr/bin/env bash
ref=${*: -1}
echo "$ref" >>"$WORK/calls"
for p in $FAIL_PREFIXES; do
  case "$ref" in "$p"*) echo "toomanyrequests: Data limit exceeded" >&2; exit 1 ;; esac
done
exit 0
FAKE
chmod +x "$work/bin/docker"
export PATH="$work/bin:$PATH" WORK="$work" PULL_IMAGE_WAIT=0
d=sha256:$(printf 'a%.0s' $(seq 1 64))
refs="a.example/x@$d,b.example/x@$d,c.example/x@$d"
fail=0
check() { # 名・落とす頭・期待の終了コード・期待の出力・期待の打った回数
  : >"$work/calls"
  local code=0 out
  out=$(FAIL_PREFIXES=$2 "$here/pull-image.sh" "$refs" 2>/dev/null) || code=$?
  local n
  n=$(grep -c '' "$work/calls")
  if [ "$code" = "$3" ] && [ "$out" = "$4" ] && [ "$n" = "$5" ]; then
    echo "ok: $1"
  else
    echo "NG: $1（終了 ${code}・出力 ${out}・回数 ${n}）"
    fail=1
  fi
}
check "初めの registry から取る" "" 0 "a.example/x@$d" 1
check "初めが断り続けたら次の写しから取る" "a." 0 "b.example/x@$d" 4
check "2 つ断れば最後の写しから取る" "a. b." 0 "c.example/x@$d" 7
check "みな断れば落ちる" "a. b. c." 1 "" 9
[ "$fail" = 0 ] && echo "pull-image.sh の試験: 通った"
exit "$fail"
