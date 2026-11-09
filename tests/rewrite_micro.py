"""Rewrite/annotate the CVE-2021-3435 micro loop and print the result (used by test_rewriter.sh)."""
import sys
sys.path.insert(0, "src")
from invariant_refiner.loop_rewriter import rewrite_loop, annotate_contract, make_copy

mode, path, line = sys.argv[1], sys.argv[2], int(sys.argv[3])
src = open(path).read()
inv = "0 <= i && i <= 5 && __CPROVER_r_ok(buf->data, buf->len)"
assigns = ["i", "scid", "ch", "result", "buf->len", "buf->data",
           "__CPROVER_object_whole(dcid)", "__CPROVER_object_whole(chan)"]
fn = rewrite_loop if mode == "rewrite" else annotate_contract
print(make_copy(fn(src, line, inv, assigns), path))
