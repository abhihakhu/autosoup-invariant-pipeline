#!/bin/bash
# buildgoto.sh <harness.c> <out.goto> [extra goto-cc flags]  -- mirrors AutoSOUP's Makefile.include pipeline
S=${AUTOSOUP_EXP:?set AUTOSOUP_EXP to the experiment workspace (see study/README.md)}
G=$S/exp/zephyr/gen; Z=$S/os/zephyr; h=$1; o=$2; shift 2
d=$(mktemp -d)
goto-cc -m32 -DCBMC -D_POSIX_C_SOURCE=200809L -imacros $G/zephyr/autoconf.h -I$Z -I$G -I$Z/include -I$Z/include/zephyr \
  -I$Z/subsys/bluetooth -I$Z/subsys/bluetooth/host -I$Z/lib/libc/minimal/include "$@" \
  --function harness -o $d/0.goto "$h" $S/exp/zephyr/l2cap/general-stubs.c || exit 1
goto-instrument --add-library $d/0.goto $d/2.goto >/dev/null &&
goto-instrument --drop-unused-functions $d/2.goto $d/3.goto >/dev/null &&
goto-instrument --slice-global-inits $d/3.goto $d/4.goto >/dev/null &&
goto-instrument --drop-unused-functions $d/4.goto "$o" >/dev/null && echo "built $o"
rm -rf $d
