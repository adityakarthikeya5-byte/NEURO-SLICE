/* Bounded QNX kernel priority test, separate from the recorded ECU replay. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <semaphore.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/utsname.h>
#include <time.h>

struct timing {
    sem_t armed;
    sem_t alert;
    int priority_high;
    int bg_priority, em_priority;
    int bg_error, em_error;
    uint64_t bg_start, release, em_start, em_finish, bg_resume, bg_finish;
};

static uint64_t stamp(clockid_t clock)
{
    struct timespec time;
    if (clock_gettime(clock, &time) != 0) {
        return 0;
    }
    return (uint64_t)time.tv_sec * UINT64_C(1000000000) + (uint64_t)time.tv_nsec;
}

static int consume(uint64_t work_ns)
{
    uint64_t start = stamp(CLOCK_THREAD_CPUTIME_ID);
    uint64_t limit = stamp(CLOCK_MONOTONIC);
    volatile uint32_t x = 1;
    if (!start || !limit) {
        return EIO;
    }
    for (;;) {
        int i;
        for (i = 0; i < 64; ++i) {
            x = x * UINT32_C(1664525) + UINT32_C(1013904223);
        }
        uint64_t current = stamp(CLOCK_THREAD_CPUTIME_ID);
        uint64_t wall = stamp(CLOCK_MONOTONIC);
        if (!current || !wall || wall - limit > UINT64_C(1000000000)) {
            return ETIMEDOUT;
        }
        if (current - start >= work_ns) {
            return 0;
        }
    }
}

static int prepare(int priority, int *observed)
{
    unsigned mask = 1;
    struct sched_param params = {0};
    int policy, status;
    if (ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)mask) != 0) {
        return errno;
    }
    mask = 0;
    if (ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET, &mask) != 0) {
        return errno;
    }
    if (mask != 1) {
        return EINVAL;
    }
    params.sched_priority = priority;
    status = pthread_setschedparam(pthread_self(), SCHED_FIFO, &params);
    if (status != 0) {
        return status;
    }
    status = pthread_getschedparam(pthread_self(), &policy, &params);
    if (status != 0) {
        return status;
    }
    *observed = params.sched_priority;
    return policy == SCHED_FIFO && *observed == priority ? 0 : EINVAL;
}

static int wait_signal(sem_t *sem)
{
    int status;
    do {
        status = sem_wait(sem);
    } while (status == -1 && errno == EINTR);
    return status == 0 ? 0 : errno;
}

static void *emergency(void *arg)
{
    struct timing *t = arg;
    t->em_error = prepare(t->priority_high, &t->em_priority);
    sem_post(&t->armed);
    if (!t->em_error) {
        t->em_error = wait_signal(&t->alert);
    }
    if (!t->em_error) {
        t->em_start = stamp(CLOCK_MONOTONIC);
        t->em_error = consume(UINT64_C(1000000));
        t->em_finish = stamp(CLOCK_MONOTONIC);
    }
    return NULL;
}

static void *background(void *arg)
{
    struct timing *t = arg;
    t->bg_error = prepare(10, &t->bg_priority);
    if (!t->bg_error) {
        t->bg_error = wait_signal(&t->armed);
    }
    if (!t->bg_error) {
        t->bg_start = stamp(CLOCK_MONOTONIC);
        t->bg_error = consume(UINT64_C(3000000));
    }
    t->release = stamp(CLOCK_MONOTONIC);
    sem_post(&t->alert);
    t->bg_resume = stamp(CLOCK_MONOTONIC);
    if (!t->bg_error) {
        t->bg_error = consume(UINT64_C(6000000));
    }
    t->bg_finish = stamp(CLOCK_MONOTONIC);
    return NULL;
}

static bool trial(FILE *output, const char *name, int priority)
{
    struct timing t = {0};
    pthread_t high, low;
    int error;
    bool order;
    t.priority_high = priority;
    if (sem_init(&t.armed, 0, 0) != 0) {
        perror("sem_init");
        return false;
    }
    if (sem_init(&t.alert, 0, 0) != 0) {
        perror("sem_init");
        sem_destroy(&t.armed);
        return false;
    }
    error = pthread_create(&high, NULL, emergency, &t);
    if (!error) {
        error = pthread_create(&low, NULL, background, &t);
        if (error) {
            sem_post(&t.alert);
        } else {
            pthread_join(low, NULL);
        }
        pthread_join(high, NULL);
    }
    sem_destroy(&t.armed);
    sem_destroy(&t.alert);
    if (error || t.bg_error || t.em_error) {
        fprintf(stderr,"Thread or scheduling setup failed: create=%d background=%d emergency=%d\n",
                error, t.bg_error, t.em_error);
        return false;
    }
    order = priority == 10
        ? t.bg_start <= t.release && t.release <= t.bg_resume &&
          t.bg_resume <= t.bg_finish && t.bg_finish <= t.em_start && t.em_start <= t.em_finish
        : t.bg_start <= t.release && t.release <= t.em_start &&
          t.em_start <= t.em_finish && t.em_finish <= t.bg_resume && t.bg_resume <= t.bg_finish;
    fprintf(output,"%s,SCHED_FIFO,0,%d,%d,%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64
            ",%" PRIu64 ",%" PRIu64 ",%d\n",name,t.bg_priority,t.em_priority,
            t.bg_start,t.release,t.em_start,t.em_finish,t.bg_resume,t.bg_finish,order);
    printf("%s: SCHED_FIFO CPU 0 priorities %d/%d; emergency response %.1f us; expected ordering %s\n",
           name,t.bg_priority,t.em_priority,(double)(t.em_start-t.release)/1000.0,order?"verified":"failed");
    return order;
}

int main(int argc, char **argv)
{
    struct utsname host;
    FILE *output;
    bool equal, preferred;
    if (argc != 2 || uname(&host) != 0) {
        fprintf(stderr, "usage: native_priority OUTPUT.csv\n");
        return EXIT_FAILURE;
    }
    printf("Target: %s %s %s %s %s\n", host.sysname,host.nodename,host.release,host.version,host.machine);
    output = fopen(argv[1], "w");
    if (output == NULL) {
        perror(argv[1]);
        return EXIT_FAILURE;
    }
    fputs("scenario,policy,cpu,background_priority,emergency_priority,background_start_ns,alert_release_ns,emergency_start_ns,emergency_finish_ns,background_resume_ns,background_finish_ns,expected_order_verified\n", output);
    equal = trial(output, "equal_priority", 10);
    preferred = trial(output, "emergency_priority", 20);
    return fclose(output) == 0 && equal && preferred ? EXIT_SUCCESS : EXIT_FAILURE;
}

