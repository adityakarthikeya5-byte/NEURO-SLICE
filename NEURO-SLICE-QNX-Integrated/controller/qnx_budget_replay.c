#include "qnx_budget_replay.h"

#include <ctype.h>
#include <stdlib.h>
#include <string.h>

int budget_read_header(FILE *stream)
{
    char line[160];
    if (fgets(line, sizeof line, stream) == NULL) {
        return -1;
    }
    line[strcspn(line, "\r\n")] = '\0';
    return strcmp(line, "window_start_us,window_us,safety,perception,cooperative,mapping") == 0 ? 0 : -1;
}

int budget_read_window(FILE *stream, struct budget_window *window)
{
    char line[160];
    unsigned long total = 0;
    int i, end = -1;
    if (fgets(line, sizeof line, stream) == NULL) {
        return feof(stream) ? 0 : -1;
    }
    if (sscanf(line, "%lu,%lu,%lu,%lu,%lu,%lu%n", &window->start_us, &window->duration_us,
               &window->permille[0], &window->permille[1], &window->permille[2],
               &window->permille[3], &end) != 6 || end < 0) {
        return -1;
    }
    while (isspace((unsigned char)line[end])) {
        ++end;
    }
    if (line[end] != '\0' || window->start_us > 1000000000UL ||
        window->duration_us == 0 || window->duration_us > 1000000UL) {
        return -1;
    }
    for (i = 0; i < BUDGET_CLASSES; ++i) {
        if (window->permille[i] > 1000) {
            return -1;
        }
        total += window->permille[i];
    }
    return total == 1000 ? 1 : -1;
}

void budget_reset(const struct budget_window *window, unsigned long remaining[BUDGET_CLASSES])
{
    int i;
    for (i = 0; i < BUDGET_CLASSES; ++i) {
        remaining[i] = window->duration_us * window->permille[i] / 1000;
    }
}

unsigned long budget_grant(unsigned long *remaining_us, unsigned long requested_chunk_us)
{
    unsigned long granted = requested_chunk_us < *remaining_us ? requested_chunk_us : *remaining_us;
    *remaining_us -= granted;
    return granted;
}

#ifdef NEURO_SLICE_REPLAY_DEMO
int main(int argc, char **argv)
{
    FILE *stream;
    struct budget_window window;
    unsigned long expected = 0;
    unsigned long remaining[BUDGET_CLASSES];
    unsigned long granted[BUDGET_CLASSES];
    int status, i;
    if (argc != 2) {
        fprintf(stderr, "usage: %s controller/qnx_budget_schedule.csv\n", argv[0]);
        return EXIT_FAILURE;
    }
    stream = fopen(argv[1], "r");
    if (stream == NULL) {
        perror(argv[1]);
        return EXIT_FAILURE;
    }
    if (budget_read_header(stream) != 0) {
        fprintf(stderr, "invalid schedule header\n");
        fclose(stream);
        return EXIT_FAILURE;
    }
    puts("window_start_us,safety_grant_us,perception_grant_us,cooperative_grant_us,mapping_grant_us");
    while ((status = budget_read_window(stream, &window)) == 1) {
        if (window.start_us != expected) {
            status = -1;
            break;
        }
        budget_reset(&window, remaining);
        for (i = 0; i < BUDGET_CLASSES; ++i) {
            granted[i] = budget_grant(&remaining[i], window.duration_us);
        }
        printf("%lu,%lu,%lu,%lu,%lu\n", window.start_us, granted[0], granted[1], granted[2], granted[3]);
        expected += window.duration_us;
    }
    fclose(stream);
    if (status < 0 || expected == 0) {
        fprintf(stderr, "invalid or empty budget schedule\n");
        return EXIT_FAILURE;
    }
    return EXIT_SUCCESS;
}
#endif
