#ifndef NEURO_SLICE_BUDGET_REPLAY_H
#define NEURO_SLICE_BUDGET_REPLAY_H

#include <stdio.h>

enum budget_class {
    BUDGET_SAFETY, BUDGET_PERCEPTION, BUDGET_COOPERATIVE, BUDGET_MAPPING, BUDGET_CLASSES
};

struct budget_window {
    unsigned long start_us;
    unsigned long duration_us;
    unsigned long permille[BUDGET_CLASSES];
};

/* Open via fopen and verify the header once. Read returns 1, 0 at EOF, or -1. */
int budget_read_header(FILE *stream);
int budget_read_window(FILE *stream, struct budget_window *window);
void budget_reset(const struct budget_window *window, unsigned long remaining[BUDGET_CLASSES]);
unsigned long budget_grant(unsigned long *remaining_us, unsigned long requested_chunk_us);

#endif
