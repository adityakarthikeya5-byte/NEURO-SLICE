/* Single-ECU replay of an exported budget schedule.
 * Model mode uses an integer microsecond clock. Live mode uses one OS worker
 * thread and charges measured synthetic execution to each partition.
 */
#define _POSIX_C_SOURCE 200809L

#include "../controller/qnx_budget_replay.h"

#include <errno.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <pthread.h>
#include <time.h>
#endif

#define MODEL_LIMIT_US UINT64_C(30000000)
#define LIVE_CHUNK_US UINT64_C(50)
#define NEVER UINT64_MAX

struct job {
    uint64_t id, release, demand, deadline;
    uint64_t remaining, first, finish, charged;
    unsigned partition;
    bool terminal;
};

struct usage {
    uint64_t start, end, cap[BUDGET_CLASSES], used[BUDGET_CLASSES];
    bool extension;
};

struct replay {
    struct job *jobs;
    size_t count;
    struct budget_window *schedule;
    size_t windows;
    struct usage *log;
    size_t logged, log_capacity;
    bool live, fixed;
    bool clock_error;
    int status;
#ifdef _WIN32
    uint64_t counter_hz;
#endif
};

static uint64_t minimum(uint64_t a, uint64_t b)
{
    return a < b ? a : b;
}

static int load_schedule(FILE *fp, struct replay *r)
{
    struct budget_window window;
    uint64_t start = 0;
    int result;
    if (budget_read_header(fp) != 0) {
        return -1;
    }
    while ((result = budget_read_window(fp, &window)) == 1) {
        struct budget_window *next;
        if (window.start_us != start || window.duration_us < 100 ||
            start + window.duration_us > MODEL_LIMIT_US) {
            return -1;
        }
        next = realloc(r->schedule, (r->windows + 1) * sizeof *next);
        if (next == NULL) {
            return -1;
        }
        r->schedule = next;
        r->schedule[r->windows++] = window;
        start += window.duration_us;
    }
    return result == 0 && r->windows > 0 ? 0 : -1;
}

static int load_workload(FILE *fp, struct replay *r)
{
    char line[256];
    if (fgets(line, sizeof line, fp) == NULL) {
        return -1;
    }
    line[strcspn(line, "\r\n")] = '\0';
    if (strcmp(line, "packet_id,release_us,partition,work_us,deadline_us") != 0) {
        return -1;
    }
    while (fgets(line, sizeof line, fp) != NULL) {
        unsigned long long id, release, work, deadline;
        unsigned partition;
        char extra;
        struct job *next;
        if (sscanf(line, "%llu,%llu,%u,%llu,%llu %c", &id, &release, &partition,
                   &work, &deadline, &extra) != 5 || id == 0 || work == 0 ||
            partition >= BUDGET_CLASSES || deadline <= release || deadline > MODEL_LIMIT_US ||
            work > MODEL_LIMIT_US || (r->count && (release < r->jobs[r->count - 1].release ||
            id <= r->jobs[r->count - 1].id))) {
            return -1;
        }
        next = realloc(r->jobs, (r->count + 1) * sizeof *next);
        if (next == NULL) {
            return -1;
        }
        r->jobs = next;
        r->jobs[r->count++] = (struct job){id, release, work, deadline, work,
                                         NEVER, NEVER, 0, partition, false};
    }
    return !ferror(fp) && r->count ? 0 : -1;
}

static uint64_t wall_ns(struct replay *r)
{
#ifdef _WIN32
    LARGE_INTEGER ticks;
    if (!QueryPerformanceCounter(&ticks)) {
        r->clock_error = true;
        return 0;
    }
    return (uint64_t)ticks.QuadPart / r->counter_hz * UINT64_C(1000000000) +
           (uint64_t)ticks.QuadPart % r->counter_hz * UINT64_C(1000000000) / r->counter_hz;
#else
    struct timespec actual;
    if (clock_gettime(CLOCK_MONOTONIC, &actual) != 0) {
        r->clock_error = true;
        return 0;
    }
    return (uint64_t)actual.tv_sec * UINT64_C(1000000000) + (uint64_t)actual.tv_nsec;
#endif
}

static uint64_t thread_ns(struct replay *r)
{
#ifdef _WIN32
    FILETIME created, exited, kernel, user;
    ULARGE_INTEGER k, u;
    if (!GetThreadTimes(GetCurrentThread(), &created, &exited, &kernel, &user)) {
        r->clock_error = true;
        return 0;
    }
    k.LowPart = kernel.dwLowDateTime; k.HighPart = kernel.dwHighDateTime;
    u.LowPart = user.dwLowDateTime; u.HighPart = user.dwHighDateTime;
    return (k.QuadPart + u.QuadPart) * 100;
#else
    struct timespec actual;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &actual) != 0) {
        r->clock_error = true;
        return 0;
    }
    return (uint64_t)actual.tv_sec * UINT64_C(1000000000) + (uint64_t)actual.tv_nsec;
#endif
}

static void idle_until(uint64_t usec)
{
#ifdef _WIN32
    Sleep((DWORD)((usec + 999) / 1000));
#else
    struct timespec delay = {(time_t)(usec / 1000000), (long)((usec % 1000000) * 1000)};
    while (nanosleep(&delay, &delay) != 0 && errno == EINTR) {
    }
#endif
}

static uint64_t run_chunk(struct replay *r, uint64_t requested_us)
{
    const uint64_t start = thread_ns(r);
    uint64_t current = start;
    const uint64_t wall_start = wall_ns(r);
    unsigned scans = 0;
    volatile uint32_t work = 17191;
    while (!r->clock_error && current - start < requested_us * 1000) {
        unsigned i;
        for (i = 0; i < 32; ++i) {
            work = work * UINT32_C(1664525) + UINT32_C(1013904223);
        }
        current = thread_ns(r);
        if (++scans % 128 == 0 && wall_ns(r) - wall_start > UINT64_C(1000000000)) {
            r->clock_error = true;
        }
    }
    return (current - start + 999) / 1000;
}

static struct usage *append_window(struct replay *r)
{
    struct usage *entry;
    size_t index = r->logged;
    size_t source = index < r->windows ? index : r->windows - 1;
    const struct budget_window *window = &r->schedule[source];
    static const unsigned long fixed[] = {200, 500, 100, 200};
    unsigned i;
    if (r->logged == r->log_capacity) {
        size_t capacity = r->log_capacity ? 2 * r->log_capacity : 128;
        struct usage *next = realloc(r->log, capacity * sizeof *next);
        if (next == NULL) {
            return NULL;
        }
        r->log = next;
        r->log_capacity = capacity;
    }
    entry = &r->log[index];
    *entry = (struct usage){0};
    entry->start = index == 0 ? 0 : r->log[index - 1].end;
    entry->end = entry->start + window->duration_us;
    entry->extension = index >= r->windows;
    for (i = 0; i < BUDGET_CLASSES; ++i) {
        entry->cap[i] = window->duration_us * (r->fixed ? fixed[i] : window->permille[i]) / 1000;
    }
    ++r->logged;
    return entry;
}

static int dispatch(struct replay *r)
{
    size_t terminal = 0;
    uint64_t now = 0;
    const uint64_t origin = r->live ? wall_ns(r) : 0;
    struct usage *window = append_window(r);
    if (window == NULL) {
        return -1;
    }
    while (terminal < r->count && !r->clock_error) {
        struct job *chosen = NULL;
        uint64_t next, available, interval, charged;
        size_t i;
        if (r->live) {
            now = (wall_ns(r) - origin) / 1000;
        }
        if (r->clock_error || now > MODEL_LIMIT_US + 1000000) {
            return -1;
        }
        while (now >= window->end) {
            window = append_window(r);
            if (window == NULL) {
                return -1;
            }
        }
        next = window->end;
        for (i = 0; i < r->count; ++i) {
            struct job *job = &r->jobs[i];
            if (job->terminal) {
                continue;
            }
            if (job->deadline <= now) {
                job->terminal = true;
                ++terminal;
            } else if (job->release > now) {
                next = minimum(next, job->release);
            } else {
                next = minimum(next, job->deadline);
                if (window->used[job->partition] < window->cap[job->partition] &&
                    (chosen == NULL || job->deadline < chosen->deadline ||
                     (job->deadline == chosen->deadline && job->id < chosen->id))) {
                    chosen = job;
                }
            }
        }
        if (terminal == r->count) {
            break;
        }
        if (chosen == NULL) {
            if (r->live) {
                idle_until(next - now);
            } else {
                now = next;
            }
            continue;
        }
        available = window->cap[chosen->partition] - window->used[chosen->partition];
        interval = minimum(minimum(next - now, available), chosen->remaining);
        if (chosen->first == NEVER) {
            chosen->first = now;
        }
        charged = r->live ? run_chunk(r, minimum(interval, LIVE_CHUNK_US)) : interval;
        if (r->clock_error) {
            return -1;
        }
        window->used[chosen->partition] += charged;
        chosen->charged += charged;
        chosen->remaining -= minimum(chosen->remaining, charged);
        now = r->live ? (wall_ns(r) - origin) / 1000 : now + charged;
        if (chosen->remaining == 0) {
            chosen->finish = now;
            chosen->terminal = true;
            ++terminal;
        }
    }
    return r->clock_error ? -1 : 0;
}

#ifdef _WIN32
static DWORD WINAPI worker(LPVOID value)
{
    struct replay *r = value;
    r->status = dispatch(r);
    return 0;
}

static int start_worker(struct replay *r)
{
    LARGE_INTEGER frequency;
    HANDLE thread;
    DWORD waited;
    if (!QueryPerformanceFrequency(&frequency)) {
        return -1;
    }
    r->counter_hz = (uint64_t)frequency.QuadPart;
    thread = CreateThread(NULL, 0, worker, r, 0, NULL);
    if (thread == NULL) {
        return -1;
    }
    waited = WaitForSingleObject(thread, INFINITE);
    CloseHandle(thread);
    return waited == WAIT_OBJECT_0 ? r->status : -1;
}
#else
static void *worker(void *value)
{
    struct replay *r = value;
    r->status = dispatch(r);
    return NULL;
}

static int start_worker(struct replay *r)
{
    pthread_t thread;
    if (pthread_create(&thread, NULL, worker, r) != 0) {
        return -1;
    }
    return pthread_join(thread, NULL) == 0 ? r->status : -1;
}
#endif

static void optional_time(FILE *fp, uint64_t value)
{
    if (value != NEVER) {
        fprintf(fp, "%" PRIu64, value);
    }
}

static int save_results(const struct replay *r, const char *prefix)
{
    char name[1024];
    FILE *fp;
    size_t index;
    if (snprintf(name, sizeof name, "%s_jobs.csv", prefix) >= (int)sizeof name) {
        return -1;
    }
    fp = fopen(name, "w");
    if (fp == NULL) {
        return -1;
    }
    fputs("packet_id,partition,release_us,deadline_us,work_us,first_start_us,finish_us,cpu_charged_us,latency_us,outcome\n", fp);
    for (index = 0; index < r->count; ++index) {
        const struct job *j = &r->jobs[index];
        const char *outcome = j->finish == NEVER ? "expired" :
                              j->finish <= j->deadline ? "on_time" : "late";
        fprintf(fp, "%" PRIu64 ",%u,%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",",
                j->id, j->partition, j->release, j->deadline, j->demand);
        optional_time(fp, j->first);
        fputc(',', fp);
        optional_time(fp, j->finish);
        fprintf(fp, ",%" PRIu64 ",", j->charged);
        optional_time(fp, j->finish == NEVER ? NEVER : j->finish - j->release);
        fprintf(fp, ",%s\n", outcome);
    }
    if (fclose(fp) != 0 || snprintf(name, sizeof name, "%s_windows.csv", prefix) >= (int)sizeof name) {
        return -1;
    }
    fp = fopen(name, "w");
    if (fp == NULL) {
        return -1;
    }
    fputs("start_us,end_us,extension,partition,budget_us,charged_us,overrun_us\n", fp);
    for (index = 0; index < r->logged; ++index) {
        unsigned partition;
        const struct usage *w = &r->log[index];
        for (partition = 0; partition < BUDGET_CLASSES; ++partition) {
            uint64_t cap = w->cap[partition], used = w->used[partition];
            fprintf(fp, "%" PRIu64 ",%" PRIu64 ",%d,%u,%" PRIu64 ",%" PRIu64 ",%" PRIu64 "\n",
                    w->start, w->end, w->extension, partition, cap, used, used > cap ? used - cap : 0);
        }
    }
    return fclose(fp) == 0 ? 0 : -1;
}

static void print_summary(const struct replay *r)
{
    size_t failures = 0, alerts = 0, alert_failures = 0, overruns = 0;
    size_t i;
    for (i = 0; i < r->count; ++i) {
        const struct job *job = &r->jobs[i];
        bool failed = job->finish == NEVER || job->finish > job->deadline;
        failures += failed;
        if (job->partition == BUDGET_SAFETY) {
            ++alerts;
            alert_failures += failed;
        }
    }
    for (i = 0; i < r->logged; ++i) {
        unsigned partition;
        for (partition = 0; partition < BUDGET_CLASSES; ++partition) {
            overruns += r->log[i].used[partition] > r->log[i].cap[partition];
        }
    }
    printf("ECU deadline failures: %zu/%zu\n"
           "Safety deadline failures: %zu/%zu\n"
           "Partition budget overruns: %zu\n",
           failures, r->count, alert_failures, alerts, overruns);
}

int main(int argc, char **argv)
{
    struct replay replay = {0};
    FILE *work, *schedule;
    int status = EXIT_FAILURE;
    if (argc != 6 || (strcmp(argv[1], "model") && strcmp(argv[1], "live")) ||
        (strcmp(argv[2], "adaptive") && strcmp(argv[2], "fixed"))) {
        fprintf(stderr, "usage: %s model|live adaptive|fixed WORKLOAD.csv BUDGETS.csv OUTPUT_PREFIX\n", argv[0]);
        return EXIT_FAILURE;
    }
    replay.live = strcmp(argv[1], "live") == 0;
    replay.fixed = strcmp(argv[2], "fixed") == 0;
    work = fopen(argv[3], "r");
    schedule = fopen(argv[4], "r");
    if (work == NULL || schedule == NULL || load_workload(work, &replay) != 0 ||
        load_schedule(schedule, &replay) != 0) {
        fprintf(stderr, "Could not read a valid workload or schedule\n");
    } else if ((replay.live ? start_worker(&replay) : dispatch(&replay)) != 0) {
        fprintf(stderr, "Dispatcher or worker clock failed\n");
    } else if (save_results(&replay, argv[5]) != 0) {
        fprintf(stderr, "Could not save results\n");
    } else {
        fprintf(stderr, "Completed %s / %s audit with %zu jobs and %zu windows\n",
                argv[1], argv[2], replay.count, replay.logged);
        print_summary(&replay);
        status = EXIT_SUCCESS;
    }
    if (work != NULL) {
        fclose(work);
    }
    if (schedule != NULL) {
        fclose(schedule);
    }
    free(replay.jobs);
    free(replay.schedule);
    free(replay.log);
    return status;
}
