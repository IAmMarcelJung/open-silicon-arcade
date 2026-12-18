# SPDX-License-Identifier: Apache-2.0
# ref_images.sh: helpers of the byte-identity gates (platform/*/tools/ref_*.sh source this file). Each gate builds
# its reference images and compares their sha256 with the pinned value.
#   REF_LOG=<prefix>         build log of image <name>: <prefix>_<name>.log
#   ref_clean() { ...; }     run before every ref_img build (default: nothing)
#   ref_img <name> <sha256[:8]> <output file> <make args...>    build, then ref_sha
#   ref_sha <name> <sha256[:8]> <file>                          "<name> <sha> OK" or MISMATCH
#   ref_end <pass text> <fail text>                             summary line; exit 1 on any mismatch
#   REF_KEEP=<dir>           keep a copy of every checked image as <dir>/<name>.bin (old vs new image diffs)
REF_SHA_LEN=8
REF_LOG=/tmp/ref_images
REF_FAIL=0
ref_clean() { :; }

ref_sha() {
    local n=$1 ref=$2 f=$3
    [ -f "$f" ] || { echo "$n MISSING ($f)"; REF_FAIL=1; return; }
    local got=$(sha256sum "$f" | cut -c1-$REF_SHA_LEN)
    [ -n "${REF_KEEP:-}" ] && mkdir -p "$REF_KEEP" && cp "$f" "$REF_KEEP/$n.bin"
    [ "$got" = "$ref" ] && echo "$n $got OK" || { echo "$n $got MISMATCH (ref $ref)"; REF_FAIL=1; }
}

ref_img() {
    local n=$1 ref=$2 out=$3 log=${REF_LOG}_$1.log; shift 3
    ref_clean
    if ! make "$@" > $log 2>&1; then
        echo "$n BUILD FAILED ($log)"; REF_FAIL=1; return
    fi
    ref_sha $n $ref "$out"
}

ref_end() {
    [ $REF_FAIL = 0 ] && echo "$1" || echo "$2"
    exit $REF_FAIL
}
