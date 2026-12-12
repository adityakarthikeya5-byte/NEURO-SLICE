/* Concurrent vehicle ECUs with emergency-first dispatch at bounded work chunks. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef HANDLE thread_t;
#else
#include <pthread.h>
#include <time.h>
typedef pthread_t thread_t;
#endif

enum { WORKERS = 4, CYCLES = 30, PERIOD_US = 10000, SLICE_US = 100 };
enum { ALERT_EVERY = 5, ALERT_WORK_US = 350, ALERT_DEADLINE_US = 3000 };
enum { MAX_JOBS = CYCLES + CYCLES / ALERT_EVERY };
#define NEVER UINT64_MAX

struct scenario {
    const char *name;
    unsigned background_us;
};

static const struct scenario scenarios[] = {
    {"light", 3500}, {"medium", 6500}, {"heavy", 9500}, {"overload", 12500}
};

enum outcome { WAITING, ON_TIME, LATE, EXPIRED };

struct job {
    unsigned id;
    bool emergency;
    uint64_t release, deadline, work, remaining, first, finish;
    enum outcome outcome;
};

struct dispatch {
    unsigned job, interrupted;
    uint64_t start, end, requested, charged, remaining;
};

struct launch_gate {
    bool ready, cancel;
    uint64_t epoch_ns;
#ifdef _WIN32
    HANDLE event;
#else
    pthread_mutex_t mutex;
    pthread_cond_t cond;
#endif
};

struct worker {
    unsigned id;
    bool live;
    const struct scenario *scenario;
    struct launch_gate *gate;
    struct job jobs[MAX_JOBS];
    size_t job_count;
    struct dispatch *trace;
    size_t trace_count, trace_capacity;
    bool error;
};

#ifdef _WIN32
static uint64_t counter_hz;
#endif

static uint64_t min64(uint64_t a, uint64_t b)
{
    return a < b ? a : b;
}

static bool monotonic_ns(uint64_t *result)
{
#ifdef _WIN32
    LARGE_INTEGER counter;
    if (!QueryPerformanceCounter(&counter)) {
        return false;
    }
    uint64_t ticks = (uint64_t)counter.QuadPart;
    *result = ticks / counter_hz * UINT64_C(1000000000) +
              ticks % counter_hz * UINT64_C(1000000000) / counter_hz;
#else
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t) != 0) {
        return false;
    }
    *result = (uint64_t)t.tv_sec * UINT64_C(1000000000) + (uint64_t)t.tv_nsec;
#endif
    return true;
}

static bool thread_cpu_ns(uint64_t *result)
{
#ifdef _WIN32
    FILETIME created, exited, kernel, user;
    ULARGE_INTEGER k, u;
    if (!GetThreadTimes(GetCurrentThread(), &created, &exited, &kernel, &user)) {
        return false;
    }
    k.LowPart = kernel.dwLowDateTime;
    k.HighPart = kernel.dwHighDateTime;
    u.LowPart = user.dwLowDateTime;
    u.HighPart = user.dwHighDateTime;
    *result = (k.QuadPart + u.QuadPart) * 100;
#else
    struct timespec t;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) != 0) {
        return false;
    }
    *result = (uint64_t)t.tv_sec * UINT64_C(1000000000) + (uint64_t)t.tv_nsec;
#endif
    return true;
}

static void idle_us(uint64_t duration)
{
#ifdef _WIN32
    Sleep((DWORD)((duration + 999) / 1000));
#else
    struct timespec t = {(time_t)(duration / 1000000), (long)((duration % 1000000) * 1000)};
    while (nanosleep(&t, &t) != 0 && errno == EINTR) {
    }
#endif
}

static bool burn(uint64_t request, uint64_t *charge_us)
{
    uint64_t start, cpu, wall_start, wall;
    volatile uint32_t value = 1;
    if (!thread_cpu_ns(&start) || !monotonic_ns(&wall_start)) {
        return false;
    }
    do {
        unsigned i;
        for (i = 0; i < 32; ++i) {
            value = value * UINT32_C(1664525) + UINT32_C(1013904223);
        }
        if (!thread_cpu_ns(&cpu) || !monotonic_ns(&wall) ||
            wall - wall_start > UINT64_C(1000000000)) {
            return false;
        }
    } while (cpu - start < request * 1000);
    *charge_us = (cpu - start + 999) / 1000;
    return true;
}

static bool gate_init(struct launch_gate *gate)
{
#ifdef _WIN32
    gate->event = CreateEvent(NULL, TRUE, FALSE, NULL);
    return gate->event != NULL;
#else
    if (pthread_mutex_init(&gate->mutex, NULL) != 0) {
        return false;
    }
    if (pthread_cond_init(&gate->cond, NULL) != 0) {
        pthread_mutex_destroy(&gate->mutex);
        return false;
    }
    return true;
#endif
}

static void gate_release(struct launch_gate *gate, bool cancel, uint64_t epoch)
{
#ifndef _WIN32
    pthread_mutex_lock(&gate->mutex);
#endif
    gate->cancel = cancel;
    gate->epoch_ns = epoch;
    gate->ready = true;
#ifdef _WIN32
    SetEvent(gate->event);
#else
    pthread_cond_broadcast(&gate->cond);
    pthread_mutex_unlock(&gate->mutex);
#endif
}

static bool gate_wait(struct launch_gate *gate, uint64_t *epoch)
{
#ifdef _WIN32
    if (WaitForSingleObject(gate->event, INFINITE) != WAIT_OBJECT_0) {
        return false;
    }
#else
    pthread_mutex_lock(&gate->mutex);
    while (!gate->ready) {
        pthread_cond_wait(&gate->cond, &gate->mutex);
    }
#endif
    bool ok = !gate->cancel;
    *epoch = gate->epoch_ns;
#ifndef _WIN32
    pthread_mutex_unlock(&gate->mutex);
#endif
    return ok;
}

static void gate_close(struct launch_gate *gate)
{
#ifdef _WIN32
    CloseHandle(gate->event);
#else
    pthread_cond_destroy(&gate->cond);
    pthread_mutex_destroy(&gate->mutex);
#endif
}

static void add_job(struct worker *w, bool emergency, uint64_t release,
                    uint64_t deadline, uint64_t work)
{
    unsigned id = (unsigned)w->job_count + 1;
    w->jobs[w->job_count++] = (struct job){id, emergency, release, deadline, work,
                                          work, NEVER, NEVER, WAITING};
}

static void build_workload(struct worker *w)
{
    unsigned cycle;
    for (cycle = 0; cycle < CYCLES; ++cycle) {
        uint64_t base = (uint64_t)cycle * PERIOD_US + w->id * 150;
        add_job(w, false, base, base + 20000, w->scenario->background_us);
        if (cycle % ALERT_EVERY == 0) {
            uint64_t release = base + 1350;
            add_job(w, true, release, release + ALERT_DEADLINE_US, ALERT_WORK_US);
        }
    }
}

static bool before(const struct job *candidate, const struct job *best)
{
    if (best == NULL || candidate->emergency != best->emergency) {
        return best == NULL || candidate->emergency;
    }
    return candidate->deadline < best->deadline ||
           (candidate->deadline == best->deadline && candidate->id < best->id);
}

static bool append(struct worker *w, struct dispatch entry)
{
    if (w->trace_count == w->trace_capacity) {
        size_t capacity = w->trace_capacity ? w->trace_capacity * 2 : 512;
        struct dispatch *next = realloc(w->trace, capacity * sizeof *next);
        if (next == NULL) {
            return false;
        }
        w->trace = next;
        w->trace_capacity = capacity;
    }
    w->trace[w->trace_count++] = entry;
    return true;
}

static bool replay(struct worker *w)
{
    struct job *previous = NULL;
    uint64_t epoch, now = 0;
    size_t finished = 0;
    if (!gate_wait(w->gate, &epoch)) {
        return false;
    }
    if (w->live) {
        uint64_t clock;
        if (!monotonic_ns(&clock)) {
            return false;
        }
        if (clock < epoch) {
            idle_us((epoch - clock + 999) / 1000);
        }
    }

    while (finished < w->job_count) {
        struct job *chosen = NULL;
        uint64_t next_release = NEVER;
        uint64_t clock, requested, charge, end;
        unsigned interrupted = 0;
        size_t i;
        if (w->live) {
            if (!monotonic_ns(&clock)) {
                return false;
            }
            now = clock >= epoch ? (clock - epoch) / 1000 : 0;
        }
        for (i = 0; i < w->job_count; ++i) {
            struct job *j = &w->jobs[i];
            if (j->outcome != WAITING) {
                continue;
            }
            if (j->deadline <= now) {
                j->outcome = EXPIRED;
                ++finished;
            } else if (j->release > now) {
                next_release = min64(next_release, j->release);
            } else if (before(j, chosen)) {
                chosen = j;
            }
        }
        if (chosen == NULL) {
            previous = NULL;
            if (next_release == NEVER) {
                return finished == w->job_count;
            }
            if (w->live) {
                idle_us(next_release - now);
            } else {
                now = next_release;
            }
            continue;
        }
        if (chosen->emergency && previous != NULL && !previous->emergency &&
            previous->outcome == WAITING) {
            interrupted = previous->id;
        }
        if (chosen->first == NEVER) {
            chosen->first = now;
        }
        requested = min64(SLICE_US, chosen->remaining);
        charge = requested;
        if (w->live) {
            if (!burn(requested, &charge) || !monotonic_ns(&clock)) {
                return false;
            }
            end = clock >= epoch ? (clock - epoch) / 1000 : now;
        } else {
            end = now + charge;
        }
        chosen->remaining -= min64(chosen->remaining, charge);
        if (!append(w, (struct dispatch){chosen->id, interrupted, now, end, requested,
                                         charge, chosen->remaining})) {
            return false;
        }
        if (chosen->remaining == 0) {
            chosen->finish = end;
            chosen->outcome = end <= chosen->deadline ? ON_TIME : LATE;
            ++finished;
        }
        previous = chosen;
        now = end;
    }
    return true;
}

#ifdef _WIN32
static DWORD WINAPI worker_main(LPVOID arg)
#else
static void *worker_main(void *arg)
#endif
{
    struct worker *w = arg;
    w->error = !replay(w);
    return 0;
}

static bool start(thread_t *thread, struct worker *worker)
{
#ifdef _WIN32
    *thread = CreateThread(NULL, 0, worker_main, worker, 0, NULL);
    return *thread != NULL;
#else
    return pthread_create(thread, NULL, worker_main, worker) == 0;
#endif
}

static bool join(thread_t thread)
{
#ifdef _WIN32
    DWORD status = WaitForSingleObject(thread, INFINITE);
    CloseHandle(thread);
    return status == WAIT_OBJECT_0;
#else
    return pthread_join(thread, NULL) == 0;
#endif
}

static void optional(FILE *file, uint64_t value)
{
    if (value != NEVER) {
        fprintf(file, "%" PRIu64, value);
    }
}

static bool write_result(const struct worker *workers, const struct scenario *scenario,
                         FILE *jobs, FILE *trace, FILE *summary)
{
    unsigned i;
    size_t total = 0, safety_count = 0, safety_failures = 0, failures = 0, interrupts = 0;
    static const char *const names[] = {"waiting", "on_time", "late", "expired"};

    for (i = 0; i < WORKERS; ++i) {
        const struct worker *w = &workers[i];
        size_t n;
        for (n = 0; n < w->job_count; ++n) {
            const struct job *j = &w->jobs[n];
            bool failed = j->outcome != ON_TIME;
            ++total;
            safety_count += j->emergency;
            safety_failures += j->emergency && failed;
            failures += failed;
            fprintf(jobs, "%s,%u,%u,%u,%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",",
                    scenario->name, i, j->id, (unsigned)j->emergency,
                    j->release, j->deadline, j->work);
            optional(jobs, j->first);
            fputc(',', jobs);
            optional(jobs, j->finish);
            fprintf(jobs, ",%" PRIu64 ",%s\n", j->remaining, names[j->outcome]);
        }
        for (n = 0; n < w->trace_count; ++n) {
            const struct dispatch *d = &w->trace[n];
            interrupts += d->interrupted != 0;
            fprintf(trace, "%s,%u,%u,%" PRIu64 ",%" PRIu64 ",%" PRIu64
                    ",%" PRIu64 ",%" PRIu64 ",%u\n",
                    scenario->name, i, d->job, d->start, d->end, d->requested,
                    d->charged, d->remaining, d->interrupted);
        }
    }
    printf("%s (%u%% nominal background per ECU) | workers=%d | misses=%zu/%zu | "
           "safety=%zu/%zu | emergency interruptions=%zu\n",
           scenario->name, scenario->background_us / 100, WORKERS, failures, total,
           safety_failures, safety_count, interrupts);
    return fprintf(summary, "%s,%u,%d,%zu,%zu,%zu,%zu,%zu\n",
                   scenario->name, scenario->background_us / 100, WORKERS, total,
                   failures, safety_count, safety_failures, interrupts) > 0;
}

static bool run_scenario(const struct scenario *scenario, bool live,
                         FILE *jobs, FILE *trace, FILE *summary)
{
    struct launch_gate gate = {0};
    struct worker workers[WORKERS] = {0};
    thread_t threads[WORKERS];
    unsigned launched = 0, i;
    uint64_t epoch = 0;
    bool ok;
    if (!gate_init(&gate)) {
        return false;
    }
    for (i = 0; i < WORKERS; ++i) {
        workers[i].id = i;
        workers[i].live = live;
        workers[i].gate = &gate;
        workers[i].scenario = scenario;
        build_workload(&workers[i]);
        if (!start(&threads[i], &workers[i])) {
            break;
        }
        ++launched;
    }
    ok = launched == WORKERS && (!live || monotonic_ns(&epoch));
    gate_release(&gate, !ok, epoch + UINT64_C(3000000));
    for (i = 0; i < launched; ++i) {
        if (!join(threads[i]) || workers[i].error) {
            ok = false;
        }
    }
    gate_close(&gate);
    if (ok) {
        ok = write_result(workers, scenario, jobs, trace, summary);
    }
    for (i = 0; i < WORKERS; ++i) {
        free(workers[i].trace);
    }
    return ok;
}

static FILE *open_csv(const char *prefix, const char *suffix, const char *header)
{
    char path[1024];
    int length = snprintf(path, sizeof path, "%s_%s.csv", prefix, suffix);
    if (length < 0 || length >= (int)sizeof path) {
        return NULL;
    }
    FILE *f = fopen(path, "w");
    if (f != NULL && fputs(header, f) == EOF) {
        fclose(f);
        return NULL;
    }
    return f;
}

int main(int argc, char **argv)
{
    size_t i, selected = 0;
    bool all, live, ok;
    FILE *jobs, *trace, *summary;
#ifdef _WIN32
    LARGE_INTEGER frequency;
    if (!QueryPerformanceFrequency(&frequency)) {
        return EXIT_FAILURE;
    }
    counter_hz = (uint64_t)frequency.QuadPart;
#endif
    if (argc != 4 || (strcmp(argv[1], "model") && strcmp(argv[1], "live"))) {
        fprintf(stderr, "usage: ecu_stress model|live all|light|medium|heavy|overload OUTPUT_PREFIX\n");
        return EXIT_FAILURE;
    }
    live = strcmp(argv[1], "live") == 0;
    all = strcmp(argv[2], "all") == 0;
    for (i = 0; i < sizeof scenarios / sizeof scenarios[0]; ++i) {
        selected += all || strcmp(argv[2], scenarios[i].name) == 0;
    }
    if (!selected) {
        fputs("Unknown stress load. Choose all, light, medium, heavy, or overload.\n", stderr);
        return EXIT_FAILURE;
    }
    jobs = open_csv(argv[3], "jobs", "load,worker,job,emergency,release_us,deadline_us,work_us,first_us,finish_us,remaining_us,outcome\n");
    trace = open_csv(argv[3], "dispatch", "load,worker,job,start_us,end_us,requested_us,charged_us,remaining_us,interrupted_job\n");
    summary = open_csv(argv[3], "summary", "load,nominal_background_percent,workers,jobs,deadline_failures,emergency_jobs,emergency_failures,interruptions\n");
    ok = jobs != NULL && trace != NULL && summary != NULL;
    for (i = 0; ok && i < sizeof scenarios / sizeof scenarios[0]; ++i) {
        if (all || strcmp(argv[2], scenarios[i].name) == 0) {
            ok = run_scenario(&scenarios[i], live, jobs, trace, summary);
        }
    }
    if (jobs != NULL && fclose(jobs) != 0) { ok = false; }
    if (trace != NULL && fclose(trace) != 0) { ok = false; }
    if (summary != NULL && fclose(summary) != 0) { ok = false; }
    if (!ok) {
        fputs("Stress run failed. Check output path, worker startup, and target clocks.\n", stderr);
    }
    return ok ? EXIT_SUCCESS : EXIT_FAILURE;
}
