QCC ?= qcc
CFLAGS ?= -std=c99 -O2 -Wall -Wextra -Werror
SOURCES = qnx/ecu_replay.c controller/qnx_budget_replay.c
HEADER = controller/qnx_budget_replay.h

.PHONY: all x86_64 aarch64le
all: x86_64 aarch64le
x86_64: qnx/bin/ecu_replay-x86_64
aarch64le: qnx/bin/ecu_replay-aarch64le

qnx/bin/ecu_replay-x86_64: $(SOURCES) $(HEADER) Makefile
	 mkdir -p qnx/bin
	$(QCC) -Vgcc_ntox86_64 $(CFLAGS) $(SOURCES) -o $@

qnx/bin/ecu_replay-aarch64le: $(SOURCES) $(HEADER) Makefile
	 mkdir -p qnx/bin
	$(QCC) -Vgcc_ntoaarch64le $(CFLAGS) $(SOURCES) -o $@
