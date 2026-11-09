#line 1 "tests/out/micro_plain.c"
/* Micro-benchmark of CVE-2021-3435 (Zephyr l2cap.c le_ecred_conn_req, recreated-cves-20).
 * The request-parsing loop is copied from l2cap.c:1646-1673; callees are small models.
 * Sinks: dcid[i++] (two writes) and &chan[i]. Bug: no check that i < ECRED_MAX (5). */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define ECRED_MAX 5
#define LE_SUCCESS 0x0000

struct net_buf { uint8_t *data; uint16_t len; };
struct bt_l2cap_chan { int dummy; };
struct bt_l2cap_le_chan { struct bt_l2cap_chan chan; struct { uint16_t cid; } rx; };

static struct bt_l2cap_le_chan pool[ECRED_MAX + 8];

/* Model of net_buf_simple_pull_le16 (lib/net_buf/buf_simple.c): consumes 2 bytes. */
static uint16_t net_buf_pull_le16(struct net_buf *buf)
{
#ifndef REPLAY
	__CPROVER_assert(buf->len >= 2, "pull_le16 precondition");
#endif
	uint16_t v = (uint16_t)(buf->data[0] | (buf->data[1] << 8));
	buf->data += 2;
	buf->len -= 2;
	return v;
}

#ifdef REPLAY
static int nondet_int(void) { return 0; }   /* replay: always accept */
#else
int nondet_int(void);
#endif

/* Model of l2cap_chan_accept: nondeterministic result; on success hands back a channel. */
static uint16_t l2cap_chan_accept(uint16_t scid, struct bt_l2cap_chan **chan)
{
	int ok = nondet_int();
	if (ok == 0) {
		static int next;
		*chan = &pool[next++ % (ECRED_MAX + 8)].chan;
		return LE_SUCCESS;
	}
	return 0x0009; /* invalid SCID */
}

#define BT_L2CAP_LE_CHAN(c) ((struct bt_l2cap_le_chan *)(c))

uint16_t ecred_loop(struct net_buf *buf)
{
	struct bt_l2cap_chan *chan[ECRED_MAX];
	struct bt_l2cap_le_chan *ch = NULL;
	uint16_t result = LE_SUCCESS;
	uint16_t scid, dcid[ECRED_MAX];
	int i = 0;

	memset(dcid, 0, sizeof(dcid));

	{ __CPROVER_assert(0 <= i && i <= 5 && __CPROVER_r_ok(buf->data, buf->len), "loop invariant holds on entry (0)"); { __typeof__(i) __inv_h0; i = __inv_h0; } { __typeof__(scid) __inv_h1; scid = __inv_h1; } { __typeof__(ch) __inv_h2; ch = __inv_h2; } { __typeof__(result) __inv_h3; result = __inv_h3; } { __typeof__(buf->len) __inv_h4; buf->len = __inv_h4; } { __typeof__(buf->data) __inv_h5; buf->data = __inv_h5; } __CPROVER_havoc_object(dcid); __CPROVER_havoc_object(chan); __CPROVER_assume(0 <= i && i <= 5 && __CPROVER_r_ok(buf->data, buf->len)); if (buf->len >= sizeof(scid))
	{
		uint16_t rc;
		scid = net_buf_pull_le16(buf);

		rc = l2cap_chan_accept(scid, &chan[i]);
		if (rc != LE_SUCCESS) {
			result = rc;
		}
		switch (rc) {
		case LE_SUCCESS:
			ch = BT_L2CAP_LE_CHAN(chan[i]);
			dcid[i++] = ch->rx.cid;          /* sink 1 (l2cap.c:1658) */
			goto __inv_cont_0;
		default:
			dcid[i++] = 0x0000;              /* sink 2 (l2cap.c:1669) */
			goto __inv_cont_0;
		}
	 __inv_cont_0: ; __CPROVER_assert(0 <= i && i <= 5 && __CPROVER_r_ok(buf->data, buf->len), "loop invariant preserved (0)"); __CPROVER_assume(0); } __inv_brk_0: ; }
	return result ^ dcid[0];
}

#ifndef REPLAY
void harness(void)
{
	uint16_t len;
	__CPROVER_assume(len <= MAXLEN);
	struct net_buf b;
	b.data = malloc(len);
	__CPROVER_assume(b.data != NULL);
	b.len = len;
	ecred_loop(&b);
}
#else
/* Concrete replay: REPLAY_LEN bytes = REPLAY_LEN/2 SCIDs, all accepted. Run under ASan. */
int main(void)
{
	static uint8_t bytes[REPLAY_LEN];
	struct net_buf b = { bytes, REPLAY_LEN };
	return ecred_loop(&b) == 0xffff;
}
#endif

