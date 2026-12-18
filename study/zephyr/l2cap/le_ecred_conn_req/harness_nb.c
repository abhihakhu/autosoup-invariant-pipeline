#include "subsys/bluetooth/host/l2cap.c"
#include "lib/net_buf/buf_simple.c"
#include <stdlib.h>

/* Type-directed input model (AutoSOUP Stage 1 style): valid allocated objects
 * with unconstrained contents for pointer arguments, nondet primitives. */
void harness(void)
{
    size_t l2cap_len;
    __CPROVER_assume(l2cap_len >= sizeof(struct bt_l2cap));
    struct bt_l2cap *l2cap = malloc(l2cap_len);
    __CPROVER_assume(l2cap != NULL);

    uint8_t ident;

    size_t buf_len;
    __CPROVER_assume(buf_len >= sizeof(struct net_buf));
    struct net_buf *buf = malloc(buf_len);
    __CPROVER_assume(buf != NULL);

    size_t data_len;
    uint8_t *data = malloc(data_len);
    __CPROVER_assume(data != NULL);
    buf->data = data;
    __CPROVER_assume(buf->len <= data_len);

    le_ecred_conn_req(l2cap, ident, buf);
}
