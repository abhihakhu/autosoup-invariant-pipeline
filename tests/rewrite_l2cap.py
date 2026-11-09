"""Rewrite le_ecred_conn_req's request loop (l2cap.c:1646) for the full-size CBMC test."""
import sys
sys.path.insert(0, "src")
from invariant_refiner.loop_rewriter import rewrite_loop, annotate_contract, make_copy

mode, path, out = sys.argv[1:4]
inv = "0 <= i && i <= BT_L2CAP_ECRED_CHAN_MAX_PER_REQ && __CPROVER_r_ok(buf->data, buf->len)"
assigns = ["i", "scid", "ch", "result", "buf->len", "buf->data",
           "__CPROVER_object_whole(dcid)", "__CPROVER_object_whole(chan)"]
fn = rewrite_loop if mode == "rewrite" else annotate_contract
open(out, "w").write(make_copy(fn(open(path).read(), 1646, inv, assigns), path))
